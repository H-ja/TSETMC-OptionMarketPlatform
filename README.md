# TSETMC Options Analytics Terminal & Tick-Data Platform

<p align="center">
  <img src="frontend/public/fav-icon.png" alt="TSETMC Options Terminal Icon" width="76" />
</p>

<p align="center">
  <strong>End-to-End Quantitative Data Lake, Lazy ETL Engine, and Persian RTL Financial Terminal for the Tehran Stock Exchange Equity Options Market (TSETMC).</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/Django-5.1%20%2B%20DRF-092E20?style=flat-square&logo=django&logoColor=white" alt="Django 5.1" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/DuckDB-Parquet%20Lake-FFF000?style=flat-square&logo=duckdb&logoColor=black" alt="DuckDB" />
  <img src="https://img.shields.io/badge/React-18%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 18" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Compose" />
</p>

---

## Project Overview

**TSETMC Options Analytics Terminal** is a full-stack quantitative market intelligence platform engineered specifically for the **Iranian Equity Options Market (اختیار معامله بورس تهران)**.

It bridges raw TSETMC intraday tick feeds and institutional analytics inside a cohesive, dark-first **Obsidian Institutional** RTL terminal:

- **Resumable TSETMC Data Pipeline:** Discovers underlying stocks and active/expired Call (`ض`) & Put (`ط`) contracts from **1402 (2023) to present**, archives raw API payloads as atomic `.json.gz` files with SHA-256 manifests, cleans canceled/duplicate prints, aligns ticks backward `as-of` with underlying equity spot prices (zero look-ahead bias), and builds Snappy-compressed Parquet partitions (`ticks/`, `continuous/`, `candles/`).
- **Sub-Second DuckDB Query Engine + Lazy ETL:** Serves `1m`, `5m`, `15m`, and `1h` OHLCV candles and intraday tick logs directly from Parquet via read-only DuckDB connections. If a user opens a contract that only has raw `.json.gz` files on disk, **Lazy ETL** (`backend/market/lazy_etl.py`) compiles its Parquet partitions on demand.
- **Quantitative Options Engine:** Built-in **Black-Scholes** pricing, **Greeks** ($\Delta, \Gamma, \Theta, \nu, \rho$), numerical **Implied Volatility (IV)** solver, historical volatility curves, and a **16-Preset Multi-Leg Strategy Payoff Simulator**.
- **Obsidian Institutional RTL UI:** Built with React, Tailwind CSS, Sahel typography (`1.85` line height), a collapsible RTL navigation rail, TradingView `lightweight-charts`, liquidity depth watchlists, session-based authentication (username + password), and an animated **About Us** financial modal.

---

## Key Capabilities

| Module | What It Delivers |
| :--- | :--- |
| **Workspace (`/workspace`)** | Slim market ticker ribbon, 40-contract watchlist with proportional liquidity depth bars, `1m`–`1h` candlestick + underlying spot overlay chart, and live contract specs. |
| **Market Overview (`/overview`)** | Market-wide Call/Put open interest, volume & value rollups, Put/Call ratios, and top movers. |
| **Options Hub (`/options/*`)** | Filterable watchlist screener, classic T-shaped Call/Put **Option Chain** grouped by underlying & maturity, and live intraday tick/orderbook inspection. |
| **Calculators (`/calculators`)** | Interactive Black-Scholes fair value, Greek sensitivities ($\Delta, \Gamma, \Theta, \nu$), and numerical Implied Volatility solver linked to real contracts. |
| **Strategy Builder (`/strategies`)** | **16 ready-made options strategies** (Bull/Bear Spreads, Straddle, Strangle, Butterfly, Iron Condor, Covered Call, Protective Put, etc.) plus custom multi-leg payoff & theoretical PnL curves. |
| **History & Volatility (`/history`)** | Multi-year daily price history, CSV export, and realized vs. implied volatility analytics. |
| **Market Map & Stocks (`/market-map`, `/stocks`)** | Hierarchical option liquidity treemap and underlying stock registry synced with daily history. |
| **Data Quality Audit (`/data-quality`)** | Transparent tick-vs-daily `zTotTran` completeness verification and crawl task tracking. |
| **Session Auth (`/auth`, `/profile`)** | Instant username + password registration and session-cookie login with an interactive **Trader Access Card**. |

---

## System Architecture

```mermaid
flowchart TB
    subgraph External["Upstream Data Source"]
        TSE["TSETMC CDN & APIs<br/>(GetTradeDate, GetClosingPriceDailyList, GetTradeHistory)"]
    end

    subgraph Worker["Optional Crawler & ETL Worker (--profile worker)"]
        C["Async Polite Crawler<br/>httpx + rate limit + Tehran market guard + circuit breaker"]
        E["ETL Engine<br/>Clean ticks -> Backward As-Of Spot Join -> 1m/5m/15m/1h Candles"]
    end

    subgraph Storage["Shared Persistence Layer"]
        PG[("PostgreSQL 16 (db)<br/>Underlyings, Contracts, CrawlTasks,<br/>QualityReports, SyncState, Users")]
        DL[("Shared ./data Volume<br/>raw/*.json.gz + parquet/{ticks,continuous,candles}<br/>snapshot/ + quality/")]
    end

    subgraph Backend["Django 5.1 + DRF Backend (backend :8000)"]
        API["REST Endpoints (/api/*)<br/>Auth, Market Overview, Watchlist, Chain, Analytics"]
        DUCK["Read-Only DuckDB Engine + Cache<br/>Sub-second Parquet aggregation & NaN-safe JSON"]
        LETL["Lazy ETL Compiler<br/>On-demand raw .json.gz -> Parquet build"]
    end

    subgraph Frontend["Nginx + React 18 RTL Terminal (frontend :3000)"]
        UI["Obsidian Institutional SPA<br/>Sahel RTL • Sidebar Rail • TradingView Charts • About Modal"]
    end

    TSE -->|Resumable Fetch| C
    C -->|Atomic .json.gz| DL
    C -->|Task Checkpoints| PG
    DL --> E
    E -->|Partitioned Snappy Parquet| DL
    E -->|Quality Metrics| PG

    PG <--> API
    DL --> DUCK
    DL -.->|Missing Parquet| LETL
    LETL -->|Write Partitions| DL
    DUCK --> API

    API <-->|Nginx /api/ Reverse Proxy| UI
```

### Architecture Highlights
1. **Profile-Gated Worker (`db` + `backend` + `frontend` by default):** Running `docker compose up` starts only the web terminal, API, and database so local archives serve fast without launching background TSETMC scraping. Start the worker explicitly via `--profile worker` only when online crawling is desired.
2. **No Look-Ahead Bias:** Every option trade tick is joined strictly backward `as-of` against the latest preceding underlying equity print (`etl/asof_join.py`).
3. **Resilient Storage & Querying:** Raw `.json.gz` files act as an immutable source of truth; PostgreSQL holds indexed relational state and checkpoints; DuckDB reads partitioned Parquet column-wise in read-only mode.

---

## Repository Structure

```text
tsetmc_phase1/
├── docker-compose.yml            # Core stack (db, backend, frontend) + optional worker profile
├── .env.example                  # Environment variables template (copy to .env)
├── .gitignore                    # Excludes .env, node_modules, raw ticks, parquet & backups
├── backend/
│   ├── Dockerfile
│   ├── entrypoint.sh             # Runs migrations, auto-restore/seed, and starts Gunicorn
│   ├── config/                   # Django settings, test_settings, root URLs
│   └── market/
│       ├── models.py             # UnderlyingAsset, OptionContract, CrawlTask, DataQualityReport
│       ├── auth_views.py         # Session auth (/api/auth/register, login, logout, me)
│       ├── views.py              # Watchlist, chain, candles, ticks, market-map, analytics, health
│       ├── duckdb_service.py     # Read-only DuckDB queries with TTL caching
│       ├── lazy_etl.py           # On-demand raw .json.gz -> Parquet builder
│       ├── analytics.py          # Black-Scholes, IV solver, HV, 16 strategy payoff engine
│       └── tests.py              # Django API, math & Lazy ETL test suite
├── crawler/                      # Async TSETMC discovery, rate limiter, guards & daemon CLI
├── etl/                          # Cleaner, backward as-of join, continuous bars & Parquet writer
├── worker/                       # Dockerfile for the background crawler/ETL profile
├── frontend/
│   ├── Dockerfile                # Multi-stage Node 20 build -> Nginx 1.27 Alpine
│   ├── nginx.conf                # Serves SPA + proxies /api/, /admin/, /static/ to backend
│   ├── public/                   # Strike Skew favicon assets (.svg, .png, .ico, apple-touch)
│   └── src/
│       ├── App.jsx               # Router + Obsidian AppShell + AboutUsModal mount
│       ├── api/client.js         # Typed fetch wrapper with CSRF & error parsing
│       ├── context/              # TerminalContext (replay date, theme, auth, sync polling)
│       ├── components/           # Navbar, SidebarRail, CandlestickChart, PayoffChart, AboutUsModal
│       └── pages/                # Workspace, Overview, OptionsHub, Calculators, Strategies, Auth
├── tests/                        # Core pytest suite for crawler discovery, guards & ETL
└── data/                         # Runtime data volume (snapshot/, fixtures/, quality/, parquet/, raw/)
```

---

## REST API Reference

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/api/health/` | `GET` | Service readiness, contract counts, and available replay dates |
| `/api/auth/register/`, `/api/auth/login/`, `/api/auth/logout/`, `/api/auth/me/` | `POST` / `GET` / `PATCH` | Session-based username + password registration, authentication & profile updates |
| `/api/market-overview/` | `GET` | Aggregate Call/Put metrics, Put/Call ratios & top active contracts |
| `/api/underlyings/` | `GET` | Underlying equity universe with option activity rollups |
| `/api/options/watchlist/` | `GET` | Filterable & sortable active/expired contract screener |
| `/api/options/chain/` | `GET` | T-shaped Call/Put option chain grouped by underlying and maturity |
| `/api/options/<insCode>/candles/` | `GET` | `1m`, `5m`, `15m`, `1h` OHLCV bars + aligned underlying price overlay |
| `/api/options/<insCode>/ticks/` | `GET` | Chronological cleaned ticks enriched with `as-of` spot & intrinsic/time value |
| `/api/analytics/black-scholes/` | `POST` | Option fair price and Greeks calculation |
| `/api/analytics/implied-volatility/` | `POST` | Implied volatility solver from market premium |
| `/api/analytics/strategy-payoff/` | `POST` | Payoff & theoretical PnL simulation for 16 presets or custom legs |
| `/api/market-map/` | `GET` | Market treemap grouped by underlying asset |
| `/api/data-quality/` | `GET` | Crawl queue status and `zTotTran` completeness audit |

---

## How to Run from Scratch

### Prerequisites
- **Docker Engine 24+** and **Docker Compose v2+** installed and running.
- *(Optional for local non-Docker tooling)* **Python 3.11+** and **Node.js 20+**.

### 1. Clone the Repository
```bash
git clone <your-github-repo-url>
cd tsetmc_phase1
```

### 2. Configure Environment Variables
Copy the example environment file and replace the placeholder secrets:
```bash
cp .env.example .env
```
Open `.env` and set strong, unique values for:
- `DJANGO_SECRET_KEY` — generate one quickly with:
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(64))"
  ```
- `POSTGRES_PASSWORD` — choose a strong database password.

*(Optional)* If you want to initialize an empty database with built-in demo data on first boot, set `AUTO_SEED_FIXTURE=True` in `.env` (or keep `AUTO_RESTORE_SNAPSHOT=True` if placing snapshot data in `data/snapshot/`).

### 3. Build and Start the Platform (Web + API + Database)
```bash
docker compose up -d --build
```
This starts **only** `db`, `backend`, and `frontend`:
- **Financial Terminal UI:** [http://localhost:3000](http://localhost:3000)
- **Django REST API:** [http://localhost:8000/api/](http://localhost:8000/api/)
- **Health Check:** [http://localhost:8000/api/health/](http://localhost:8000/api/health/)
- **Django Admin Panel:** [http://localhost:8000/admin/](http://localhost:8000/admin/)

Wait ~20–30 seconds on the very first startup for PostgreSQL migrations and healthchecks to finish.

### 4. Create an Admin / Superuser Account (Optional)
```bash
docker compose exec backend python manage.py createsuperuser
```
Use these credentials to sign in to Django Admin (`/admin/`) or directly in the UI at `/auth` (staff users can also trigger manual live refresh syncs).

### 5. Start the Online Crawler / ETL Worker (Optional)
The background TSETMC crawler is intentionally isolated behind a Docker Compose profile so local runs never scrape unexpectedly. When deploying to a server or syncing live data from TSETMC:
```bash
# Start the entire stack including the crawler worker
docker compose --profile worker up -d --build

# Or run one-off discovery / crawl / historical backfill commands:
docker compose --profile worker run --rm worker python -m crawler.daemon --mode discover
docker compose --profile worker run --rm worker python -m crawler.daemon --mode crawl
docker compose --profile worker run --rm worker python -m crawler.daemon --mode bootstrap
```

### 6. Verify with Automated Tests
Run the Django backend test suite (SQLite in-memory `test_settings`) and/or the crawler & ETL `pytest` suite:
```bash
# Backend API, Auth, Math & Lazy ETL tests
docker compose exec backend python manage.py test market --settings=config.test_settings -v 2

# Crawler & ETL unit tests (requires worker profile container)
docker compose --profile worker run --rm worker pytest
```

### Stopping the Platform
```bash
docker compose down
```
*(Add `-v` only if you intentionally want to wipe the `postgres_data` database volume.)*
