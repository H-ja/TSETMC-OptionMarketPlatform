from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import tempfile
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_MANIFEST_LOCK = threading.Lock()


@dataclass
class RawArtifactMeta:
    ins_code: str
    trade_date: str
    endpoint: str
    relative_path: str
    byte_size: int
    sha256: str
    record_count: int
    fetched_at_utc: str


def _validate_partition_parts(ins_code: str, trade_date: str) -> tuple[str, str]:
    code = str(ins_code).strip()
    day = str(trade_date).strip()
    if not re.fullmatch(r"\d{1,24}", code):
        raise ValueError("ins_code must contain 1-24 digits")
    if not re.fullmatch(r"\d{8}", day):
        raise ValueError("trade_date must use YYYYMMDD")
    datetime.strptime(day, "%Y%m%d")
    return code, day


def raw_tick_file_path(raw_dir: Path, ins_code: str, trade_date: str) -> Path:
    code, day = _validate_partition_parts(ins_code, trade_date)
    return Path(raw_dir) / code / f"{day}.json.gz"


def has_valid_raw_gz(raw_dir: Path, ins_code: str, trade_date: str) -> bool:
    target = raw_tick_file_path(raw_dir, ins_code, trade_date)
    if not target.is_file():
        return False
    try:
        if target.stat().st_size <= 0:
            return False
        payload = load_raw_gz(target)
    except Exception:
        return False

    if isinstance(payload, dict):
        if "tradeHistory" in payload and isinstance(payload["tradeHistory"], list):
            return len(payload["tradeHistory"]) > 0
        return len(payload) > 0
    if isinstance(payload, list):
        return len(payload) > 0
    return False


def get_file_fingerprint(file_path: Path) -> dict[str, Any]:
    p = Path(file_path)
    st = p.stat()
    digest = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return {
        "mtime_ns": st.st_mtime_ns,
        "byte_size": st.st_size,
        "sha256": digest.hexdigest(),
    }


def save_raw_gz(
    ins_code: str,
    trade_date: str,
    payload: dict[str, Any],
    raw_dir: Path,
    endpoint: str = "GetTradeHistory",
    append_manifest: bool = True,
) -> RawArtifactMeta:
    code = str(ins_code).strip()
    if not re.fullmatch(r"\d{1,24}", code):
        raise ValueError("ins_code must contain 1-24 digits")
    day = str(trade_date).strip()
    if endpoint == "GetTradeHistory":
        code, day = _validate_partition_parts(code, day)
    elif not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", endpoint) or not re.fullmatch(r"\d{8}|all", day):
        raise ValueError("Invalid raw artifact endpoint or date")

    inst_dir = Path(raw_dir) / code
    inst_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{day}.json.gz" if endpoint == "GetTradeHistory" else f"{endpoint}_{day}.json.gz"
    target_path = inst_dir / filename
    fd, tmp_name = tempfile.mkstemp(prefix=f".{filename}.", suffix=".tmp", dir=inst_dir)
    os.close(fd)
    tmp_path = Path(tmp_name)

    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    try:
        with gzip.open(tmp_path, mode="wb", compresslevel=6) as gz_file:
            gz_file.write(raw_bytes)
        # Verify the compressed artifact before making it visible to readers.
        with gzip.open(tmp_path, mode="rb") as gz_file:
            verified_bytes = gz_file.read()
        if verified_bytes != raw_bytes:
            raise IOError("Raw gzip artifact failed read-back verification")
        with tmp_path.open("rb") as file_handle:
            os.fsync(file_handle.fileno())
        os.replace(tmp_path, target_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    byte_size = target_path.stat().st_size
    file_digest = hashlib.sha256()
    with target_path.open("rb") as saved_file:
        for chunk in iter(lambda: saved_file.read(65536), b""):
            file_digest.update(chunk)
    sha256 = file_digest.hexdigest()
    if isinstance(payload.get("tradeHistory"), list):
        record_count = len(payload["tradeHistory"])
    elif isinstance(payload.get("closingPriceDaily"), list):
        record_count = len(payload["closingPriceDaily"])
    else:
        record_count = 0

    meta = RawArtifactMeta(
        ins_code=str(ins_code),
        trade_date=str(trade_date),
        endpoint=endpoint,
        relative_path=target_path.relative_to(raw_dir).as_posix(),
        byte_size=byte_size,
        sha256=sha256,
        record_count=record_count,
        fetched_at_utc=datetime.now(timezone.utc).isoformat(),
    )

    if append_manifest:
        manifest_path = Path(raw_dir) / "manifest.jsonl"
        line = json.dumps(asdict(meta), ensure_ascii=False) + "\n"
        with _MANIFEST_LOCK:
            with manifest_path.open("a", encoding="utf-8") as mf:
                mf.write(line)

    return meta


def merge_and_save_daily_history(
    ins_code: str,
    new_payload: dict[str, Any],
    raw_dir: Path,
    append_manifest: bool = True,
    min_trade_date: str = "",
) -> tuple[list[dict[str, Any]], RawArtifactMeta]:
    existing_path = Path(raw_dir) / str(ins_code) / "daily_history_all.json.gz"
    by_date: dict[str, dict[str, Any]] = {}

    if existing_path.is_file() and existing_path.stat().st_size > 0:
        # Never replace a corrupt history with a truncated history. Preserve the
        # original and let the caller surface/retry the data-integrity failure.
        existing_payload = load_raw_gz(existing_path)
        if not isinstance(existing_payload, dict) or not isinstance(existing_payload.get("closingPriceDaily"), list):
            raise ValueError(f"Invalid daily-history schema in {existing_path}")
        for row in existing_payload["closingPriceDaily"]:
            if not isinstance(row, dict):
                raise ValueError(f"Malformed daily-history row in {existing_path}")
            d_even = str(row.get("dEven") or "").strip()
            if re.fullmatch(r"\d{8}", d_even):
                datetime.strptime(d_even, "%Y%m%d")
                if min_trade_date and d_even < min_trade_date:
                    continue
                by_date[d_even] = row

    if not isinstance(new_payload, dict) or not isinstance(new_payload.get("closingPriceDaily"), list):
        raise ValueError("TSETMC daily-history response is missing closingPriceDaily list")
    for row in new_payload["closingPriceDaily"]:
        if not isinstance(row, dict):
            continue
        d_even = str(row.get("dEven") or "").strip()
        if re.fullmatch(r"\d{8}", d_even):
            datetime.strptime(d_even, "%Y%m%d")
            if min_trade_date and d_even < min_trade_date:
                continue
            by_date[d_even] = row

    merged_rows = [by_date[k] for k in sorted(by_date.keys())]
    merged_payload = {"closingPriceDaily": merged_rows}
    meta = save_raw_gz(
        ins_code=ins_code,
        trade_date="all",
        payload=merged_payload,
        raw_dir=raw_dir,
        endpoint="daily_history",
        append_manifest=append_manifest,
    )
    return merged_rows, meta


def load_raw_gz(file_path: Path) -> dict[str, Any]:
    with gzip.open(file_path, mode="rt", encoding="utf-8") as gz_file:
        payload = json.load(gz_file)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in raw artifact {file_path}")
    return payload
