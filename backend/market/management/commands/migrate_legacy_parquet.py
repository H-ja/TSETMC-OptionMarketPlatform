from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from etl.parquet_store import HAS_PYARROW, _is_legacy_gzip_jsonl, _read_partition_file, pa, pq


class Command(BaseCommand):
    help = "Explicitly migrate legacy gzip-JSONL files named .parquet to genuine Parquet."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Perform migration (default is dry-run).")
        parser.add_argument("--root", type=Path, default=None, help="Parquet root; defaults to PARQUET_DATA_DIR.")
        parser.add_argument("--report", type=Path, default=None, help="Write JSON report to this path.")

    def handle(self, *args, **options):
        if not HAS_PYARROW:
            raise CommandError("PyArrow is required for migration; install backend requirements first.")

        root = Path(options["root"] or settings.PARQUET_DATA_DIR).resolve()
        report_path = options["report"]
        apply_changes = bool(options["apply"])
        report = {"root": str(root), "mode": "apply" if apply_changes else "dry-run", "legacy_files": 0,
                  "converted_files": 0, "failed_files": 0, "skipped_files": 0, "records_before": 0,
                  "records_after": 0, "items": []}

        if not root.exists():
            raise CommandError(f"Parquet root does not exist: {root}")

        for source in sorted(root.rglob("*.parquet")):
            if not _is_legacy_gzip_jsonl(source):
                report["skipped_files"] += 1
                continue

            report["legacy_files"] += 1
            item = {"source": str(source.relative_to(root)), "status": "pending"}
            try:
                frame = _read_partition_file(source)
                rows_before = len(frame)
                report["records_before"] += rows_before
                if not apply_changes:
                    item.update(status="would_convert", records=rows_before)
                    report["items"].append(item)
                    continue

                fd, temp_name = tempfile.mkstemp(prefix=f".{source.name}.", suffix=".parquet.tmp", dir=source.parent)
                os.close(fd)
                temp_path = Path(temp_name)
                backup_path = source.with_name(source.name + ".legacy.gz")
                try:
                    table = pa.Table.from_pandas(frame, preserve_index=False)
                    pq.write_table(table, temp_path, compression="snappy")
                    written = pq.ParquetFile(temp_path).read()
                    roundtrip = written.to_pandas()
                    rows_after = written.num_rows
                    if rows_after != rows_before or written.column_names != list(frame.columns):
                        raise RuntimeError("record-count or column-name verification failed")
                    from pandas.testing import assert_frame_equal
                    assert_frame_equal(frame.reset_index(drop=True), roundtrip.reset_index(drop=True),
                                       check_dtype=False, check_exact=True)
                    with temp_path.open("rb") as stream:
                        if stream.read(4) != b"PAR1":
                            raise RuntimeError("temporary output missing PAR1 header")
                        stream.seek(-4, os.SEEK_END)
                        if stream.read(4) != b"PAR1":
                            raise RuntimeError("temporary output missing PAR1 footer")

                    if backup_path.exists():
                        raise RuntimeError(f"backup already exists; refusing to overwrite: {backup_path.name}")
                    os.replace(source, backup_path)
                    try:
                        os.replace(temp_path, source)
                    except Exception:
                        os.replace(backup_path, source)
                        raise
                    report["converted_files"] += 1
                    report["records_after"] += rows_after
                    item.update(status="converted", records_before=rows_before, records_after=rows_after,
                                backup=str(backup_path.relative_to(root)))
                finally:
                    temp_path.unlink(missing_ok=True)
            except Exception as exc:
                report["failed_files"] += 1
                item.update(status="failed", error=str(exc))
            report["items"].append(item)

        if report_path:
            report_path = Path(report_path)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
