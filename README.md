# SATIM Pulse — Payment Anomaly Intelligence Platform

> **TECHNOCRAFT 2026 (ENSIA × SATIM)** — End-to-end deterministic operational monitoring, anomaly detection, 7-day activity forecasting, and merchant triage platform for SATIM's interbank payment network.

---

## 1. Architecture Overview (5 Layers)

```text
data/raw/*.csv  (Official SATIM train/test transactions, labels, and 711-row template)
       │
       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 1: Deterministic Data Pipeline (backend/satim/pipeline/)             │
│  • Ingest & HMAC-SHA256 PAN tokenization (masked_pan dropped at boundary)  │
│  • Cleaning & DQ accounting (config/cleaning.yaml)                         │
│  • Algerian calendar (Fri–Sat weekend + Nov 1 public holiday)              │
│  • Complete merchant × day grid (including zero-activity outage days)      │
└────────────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 2: Hybrid AI Engine, Forecasts & Rollups                             │
│  • Strictly causal 28-day robust baselines + peer cold-start fallback      │
│  • 9 operational signals (S1–S9) + Isolation Forest + LightGBM benchmark   │
│  • Hybrid detector (τ = 0.82) → outputs/y_pred_anomalies.csv (711 rows)    │
│  • Grounded explanations, P1/P2/P3 triage queue, 7d forecast bands, health │
└────────────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 3: Read-Only Artifact Repository + SQLite Operator State Store       │
│  • Parquet/JSON precomputed outputs (data/processed/)                      │
│  • Isolated SQLite operator workflow & immutable audit log                 │
└────────────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 4: FastAPI Backend (127.0.0.1:8000)                                  │
│  • REST endpoints + RFC 7807 errors + X-Request-ID + CSV exports           │
│  • Read-only threshold simulator & deterministic EN/FR/Darija /api/ask     │
└────────────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 5: SATIM Pulse React + TypeScript + Tailwind SPA (127.0.0.1:5173)    │
│  • Overview (with Nov 1 holiday marker), Triage Queue + Action Drawer,     │
│    Merchants + 7d Forecast Bands, Threshold Simulator & Model Benchmark,   │
│    Playbooks & Audit Log, Ask SATIM Drawer, and 1-Click PDF Briefs         │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Quickstart (Run Locally in Under 2 Minutes)

### Prerequisites
- **Python 3.11+** (`pip install -r backend/requirements.txt -r backend/requirements-dev.txt`)
- **Node.js 20+** (`cd frontend && npm install`)
- Official CSV files placed under `data/raw/` (`X_train_transactions.csv`, `y_train_labels.csv`, `X_test_transactions.csv`, `y_pred_template.csv`).

### Step 1 — Reproduce `outputs/y_pred_anomalies.csv` Deterministically

```bash
# Option A: via Makefile (initializes .env secret if empty, runs pipeline, verifies 711 rows & SHA-256)
make reproduce

# Option B: direct Python command
cd backend && python -m satim.pipeline.run
```

Re-running produces a byte-identical `outputs/y_pred_anomalies.csv` (`711` rows aligned to `y_pred_template.csv`, `%.6f` floats, `\n` line endings).

### Step 2 — Start the FastAPI Backend & React Frontend

```bash
# Terminal 1 — FastAPI API on http://127.0.0.1:8000
make api
# (or: cd backend && uvicorn satim.api.main:app --host 127.0.0.1 --port 8000)

# Terminal 2 — SATIM Pulse UI on http://127.0.0.1:5173 (proxies /api -> :8000)
make web
# (or: cd frontend && npm run dev)
```

> Or run both together in one command with `make dev`, or via containers with `docker compose up --build`.

### Step 3 — Run Full Tests & Linting

```bash
# Backend unit & API integration tests (95 tests)
cd backend && pytest -v

# Frontend Vitest suite (22 tests) & production TypeScript/Vite build
cd frontend && npm test -- --run && npm run build

# Combined backend Ruff + frontend TypeScript lint gate
make lint
```

---

## 3. Verified Results & Official Pipeline Metrics

Selected production model: **`hybrid_engine`** at locked decision threshold **`τ = 0.82`** (`seed = 42`, deterministic single-threaded execution).

| Metric | `hybrid_engine` (Selected) | `unsupervised_iforest_only` | `supervised_lgbm` |
|---|---:|---:|---:|
| Decision Threshold (`τ`) | **0.82** | 0.95 | 0.94 |
| Episode Precision (Gate ≥ 0.60) | **0.857** | 0.500 | 0.375 |
| Episode Recall | **0.714** | 0.143 | 0.429 |
| Episode F1 | **0.779** | 0.222 | 0.400 |
| Day Precision | **0.938** | — | — |
| Day F1 | **0.638** | 0.222 | 0.154 |
| PR-AUC | **0.634** | 0.281 | 0.155 |
| False Alarm Rate | **0.05%** | — | — |

### Official Test Window & Compliance Highlights (`2026-10-25` → `2026-11-13`)
- **Submission integrity:** `711 / 711` exact template rows in `outputs/y_pred_anomalies.csv`, zero `NaN`s, all scores bounded in `[0.0, 1.0]`.
- **Test detections:** `20` flagged merchant-days (`2.81%`) grouped into `9` operational episodes (`10` `INTERRUPTION`, `5` `SPIKE_DECLINED`, `2` `ATYPICAL_SURGE`, `2` `SPIKE_CANCELLED`, `1` `SPIKE_AMOUNT`).
- **Algerian holiday normalization:** **`0 / 35` false alarms on `2026-11-01` (Revolution Day)** via network co-movement dampening, while flagging **`3 / 36`** true decline spikes on `2026-11-05`.
- **Cold-start resilience:** Newly onboarded merchant **`MER-6060`** (`0 / 11` false alarms) automatically uses scaled category **`peer_blend`** baselines and 7-day forecasts (`2026-11-14` → `2026-11-20`, `252` total forecast rows across `36` merchants).
- **Portfolio health:** `36` merchants (`27` healthy, `4` watch, `5` at-risk: `MER-3964`, `MER-7175`, `MER-4705`, `MER-7916`, `MER-2729`), `33,003` clean transactions (`425,716,945 DZD`).
- **Hard compliance verified:** `pan_clean: true` (zero `masked_pan` or PAN-like digit strings outside `privacy.py`), `wording_clean: true` (zero prohibited non-operational vocabulary across backend, frontend, docs, and CSV exports).

---

## 4. API & Dashboard Highlights

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Live service health, merchant/triage counts, `wording_clean`, `pan_clean` |
| `GET /api/overview` | Network KPIs, daily time-series (including Nov 1), category & anomaly breakdowns |
| `GET /api/merchants` & `GET /api/merchants/{id}` | Filtered merchant directory, daily/hourly telemetry, anomalies, and 7-day forecast bands |
| `GET /api/triage` & `PATCH /api/triage/{id}` | Prioritized P1/P2/P3 incident queue with persistent SQLite status updates & notes |
| `GET /api/audit-log` | Immutable SQLite operator action trail |
| `GET /api/model-comparison` & `GET /api/simulator/threshold` | 3-way detector benchmark and read-only threshold tradeoff simulator (`0.05`–`0.99`) |
| `GET /api/playbooks` | SATIM operational playbooks (`config/playbooks.yaml`) with SLA targets & checklists |
| `GET /api/exports/triage` & `GET /api/exports/ypred` | Downloadable CSV exports validated against PAN & wording guards |
| `POST /api/ask` | Deterministic zero-LLM grounded assistant supporting EN / FR / Darija operational queries |

---

## 5. Documentation & Governance

- **[DECISION_LOG.md](DECISION_LOG.md)** (mirrored at **[docs/decision-log.md](docs/decision-log.md)**): 9 timestamped architectural & modeling decisions (`DL-001` through `DL-009`).
- **[docs/eda.md](docs/eda.md)**: Exploratory data analysis, data quality accounting, Algerian weekend/holiday patterns, and cold-start analysis.
- **[config/](config/)**: All business thresholds, cleaning rules, playbooks, holidays (`config/holidays_dz_2026.csv`), and wording policy (`config/wording.yaml`) externalized in YAML/CSV.
