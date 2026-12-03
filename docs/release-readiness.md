# Release-readiness verification report

Date: 2026-11-26

## Verdict

**READY FOR STAGING, NOT PRODUCTION.** The source tree compiles and the focused offline test subset passes, but the full test suite, Parquet migration, frontend production build, Docker stack, PostgreSQL integration tests, and live TSETMC endpoint verification could not be completed in this execution environment. Do not represent the platform as live-data or production verified until these checks are run in a network-enabled environment with the pinned dependencies and Docker available.

## Baseline / architecture inspected

- Django 5.1.4 + Django REST Framework backend.
- React 18 + Vite frontend.
- Async HTTPX crawler with Tenacity retry policy and PostgreSQL-backed state.
- Pandas ETL, PyArrow Parquet storage, DuckDB analytical reads.
- Docker Compose services: PostgreSQL, backend, worker, frontend.
- API route configuration, settings, worker scheduler, ETL storage/query paths, test suite, and project data files were inspected.

## Changes and corrections in this work session

- Corrected README's legacy-format instructions: startup does not perform a destructive/implicit migration; migration is an explicit command.
- Corrected the as-of/candle test fixture to explicitly configure the intended 2-hour underlying staleness for its 65-minute historical alignment scenario. Production default remains bounded to 5 minutes.
- Corrected candle test expectations for bounded forward-fill and unavailable periods. Missing/stale price intervals are not to be treated as valid candles.
- Confirmed the repository includes 598 `.parquet`-named files and all 598 begin with gzip magic bytes (`1F 8B`), not Parquet magic (`PAR1`). No conversion was run, preserving original data.

## Follow-up source corrections in the release bundle

- Added recognition for TSETMC's `closingPriceDailyHistoryWithInstDetails` wrapper, including nested wrappers.
- Added a low-cost option-candidate filter so ordinary equity rows do not trigger one `GetInstrumentInfo` request each.
- Added support for compact Jalali expiry dates (`YYYYMMDD`) and normalized persisted maturities to `YYYY/MM/DD`. Removed the unsafe fallback that interpreted `dEven` as an option expiry.
- Expanded the frontend bootstrap health response with database counts, replay dates, and sync state.
- Kept manual refresh administrator-only; removed automatic refresh POSTs on every page load, made the UI continue polling while a job is `queued` or `running`, and added a clear 403 message for non-admin users.
- Removed the machine-local `.env` from the distributable archive, added Docker build-context exclusions, and made frontend/backend host binding configurable while retaining localhost-only defaults.

## Test evidence

Executed:

```bash
python -m compileall -q crawler etl backend tests
python -m pytest -q tests/test_discovery_and_guards.py tests/test_etl_and_quality.py -k 'not end_to_end_fixture_etl_and_quality_acceptance'
python -m pytest -q
```

Results:

- Python compilation: passed.
- Baseline focused offline tests: **11 passed** in the earlier verification run.
- Follow-up release regression tests: **13 passed** (`test_discovery_and_guards.py` + `test_release_regressions.py`). The isolated verification runtime did not include `tenacity` or `psycopg`, so those two imports were shimmed for the crawler-specific regression run; the Docker worker installs the pinned real dependencies.
- Full pytest collection: still not verified in this runtime because the complete pinned dependency set (including `tenacity`, `psycopg`, Django, DuckDB, and PyArrow) is not installed.
- The end-to-end fixture ETL test is additionally blocked because PyArrow is not installed; the genuine Parquet writer correctly refuses to write disguised JSON files when PyArrow is absent.

Not run / not verified:

- Frontend build: `frontend/node_modules` is absent and `npm ci --offline` cannot complete because the npm cache does not contain all locked packages.
- Docker Compose build/integration: Docker CLI/daemon is unavailable.
- PostgreSQL-backed API integration and worker restart/concurrency tests.
- Real TSETMC endpoint status/schema: DNS/network access to `cdn.tsetmc.com` is unavailable. The `GetInstrmentsHistoryInDay` candidate endpoint remains **UNVERIFIED** and must not be treated as confirmed.
- Legacy migration: not run. Current inventory: 598 legacy gzip-JSONL files, 0 converted, 0 conversion failures (no migration attempted), 0 genuine Parquet files in that inventory.

## Required staging verification

1. Install exact dependencies from `requirements.txt` in a clean environment.
2. Run `pytest -q` and resolve every failure.
3. Run `npm ci && npm run build` in `frontend/`.
4. Run `docker compose config`, then `docker compose up --build` on a clean Docker host.
5. Verify readiness, all registered API routes, PostgreSQL migrations, background refresh queue pickup, and worker restart behavior.
6. Verify each TSETMC endpoint against live responses and record response status plus JSON schema. Do not substitute the candidate history endpoint without this verification.
7. Back up `data/`, run `migrate_legacy_parquet --dry-run`, then run the explicit migration and verify record counts and Parquet magic before considering source cleanup.
8. Set `DJANGO_DEBUG=False`, unique secret values, strong database password, explicit allowed hosts/CORS origins, and HTTPS/security settings before production exposure.

## Known limitations / release blockers

- Live TSETMC endpoint integration has not been verified.
- Full Python test suite and end-to-end ETL test are blocked by missing runtime dependencies.
- Frontend build and Docker stack were not executable here.
- Legacy data remains in its original gzip-JSONL representation until explicit migration with PyArrow available.
- Production readiness cannot be asserted from these results.


## Historical Tick Data bootstrap

- Fresh database discovery now scans candidate trading dates from Jalali 1402 by default, rather than only the latest 90 days.
- Newly discovered contracts request the all-available daily history (`days=0`) before scheduling daily Tick Data tasks.
- The worker's persisted crawl-task queue is resumable; valid local raw gzip artifacts are skipped on subsequent runs.
- ETL is responsible for writing real Parquet partitions. Legacy `.parquet`-named gzip JSONL files are not genuine Parquet and must be rewritten by ETL before claiming a complete Parquet archive.
- This code change does not bundle actual 1402-to-current Tick Data. A full crawl against TSETMC and a coverage audit are still required before the archive can be distributed offline.


## Existing-database historical bootstrap behavior

The online worker intentionally remains incremental and continues using `last_discovered_date`. For an existing database, run `python -m crawler.daemon --mode bootstrap` to use the independent `historical_discovery_cursor`, scan candidate trading dates from the configured Jalali start year, and resume after interruption. Each successful historical date advances the cursor; failed dates remain in `discovery_failed_dates` and are retried. The bootstrap then requests all-available daily history (`days=0`) for tracked instruments, schedules positive-trade dates, processes pending Tick tasks, and runs ETL. `--restart-full-history` resets only this dedicated cursor/completed flag; it does not delete contracts, tasks, watermarks, or data files. Live TSETMC response completeness and actual 1402-to-present coverage still require a post-crawl audit.
