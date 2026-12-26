# SATIM Payment Anomaly Intelligence — Decision Log

> Maintained from hour 1 with separate git commits for genuine timestamps (D4 / Spec §6.2).
> Every major technical and product choice records Options, Decision, Evidence, and What would change our mind.

---

## DL-001 Stack & modular monolith (2026-11-27 00:14)

### Options
1. **Microservices (ingest / model / API / assistant) + Kafka streaming** — independent scaling and realistic streaming semantics, but heavy networking, orchestration, and debugging overhead.
2. **Jupyter notebooks + Streamlit prototype** — fastest initial mockup, but weak UX/navigation (10% of jury score) and risks failing the integrated-platform requirement.
3. **Compute-on-request web backend (Flask / Django / Node)** — always fresh on query, but slow API latency, ML language mismatch (Node), or weaker typed contract generation (Flask/Django), plus risk of divergence between UI metrics and exported CSV predictions.
4. **Modular monolith in Python 3.11 + FastAPI (Pydantic v2) with deterministic batch precompute, plus React 18 + TypeScript + Vite SPA** — single Python package (`satim.pipeline`, `satim.api`, `satim.assistant`), batch precompute feeding both the API and `outputs/y_pred_anomalies.csv`, auto-generated OpenAPI driving TypeScript types, and URL-persisted dashboard filters.

### Decision
Adopt Option 4: a **modular monolith with deterministic batch precompute** (ADR-001), **Python 3.11 + FastAPI + Pydantic v2** for the backend (ADR-002), and a **React 18 + TypeScript + Vite SPA** for the operator dashboard (ADR-009). All operational thresholds, criticality matrices, triage weights, and vocabulary rules live in `config/*.yaml` (ADR-013) so business deliverables B1–B4 directly parameterize runtime behavior.

### Evidence
- The official dataset is compact and static (35 training merchants across 54 days, 20 test days, 711 unified prediction template rows), so batch precompute finishes in under 5 minutes and guarantees one source of truth between the dashboard and `outputs/y_pred_anomalies.csv`.
- The IT reproducibility audit (10% + 25% detection weight) re-runs the pipeline offline from the README and verifies a byte-identical SHA-256 hash (`NFR-1`); deterministic batch execution with pinned dependencies and `seed=42` directly satisfies this gate.
- Dashboard UX, 10-second operator clarity, and drill-down navigation represent 10% of the jury score, which favors a dedicated React + TypeScript SPA with URL-persisted filters (`FR-D5`, `FR-N1`) over Streamlit.
- FastAPI + Pydantic v2 generates an OpenAPI schema automatically, eliminating frontend/backend schema drift via `openapi-typescript`.

### What would change our mind
- Organisers requiring live real-time streaming ingestion of newly arriving transaction files during judging (would shift the architecture toward incremental micro-batching or Kafka streaming, documented in the post-hackathon scale path).
- Team capacity dropping to ≤ 2 engineers (would justify reducing SPA scope or falling back to a simpler UI shell).

---

## DL-002 DuckDB analytical store + SQLite operator state (2026-11-27 00:14)

### Options
1. **PostgreSQL server for both analytics and operator actions** — strong SQL and concurrency, but requires running and migrating an extra database server process for every developer and during clean-clone reproducibility audits.
2. **SQLite only** — zero-ops single file, but slower on columnar analytical aggregations over transactions and daily/hourly rollups.
3. **Parquet files only (no database)** — fast batch I/O, but lacks indexed ad-hoc parameterized SQL querying for interactive multi-filter API endpoints.
4. **Single DuckDB file for both analytics and operator writes** — embedded columnar SQL, but DuckDB's single-writer lock conflicts with concurrent read-only API connections and mixes mutable operator actions with immutable analytical outputs.
5. **Embedded DuckDB analytical store (`data/processed/satim.duckdb`) + stdlib SQLite operator state (`data/processed/app_state.sqlite`)** — pipeline writes all analytical tables to a temporary DuckDB file and swaps atomically via `os.replace()`; FastAPI opens DuckDB `read_only=True` per request and persists operator actions (`ack`, `note`, `resolve`) in SQLite.

### Decision
Adopt Option 5 (ADR-003): **DuckDB (`satim.duckdb`)** as the immutable analytical store updated via atomic file swap, paired with **SQLite (`app_state.sqlite`)** for operator actions.

### Evidence
- At ~1.9k merchant-days and tens of thousands of transactions, DuckDB executes aggregate SQL queries directly over pandas DataFrames in under 50 ms with zero server setup (`NFR-2`, `NFR-5`).
- Opening DuckDB with `read_only=True` per request while the batch pipeline writes to `satim.duckdb.tmp` and atomically swaps via `os.replace()` guarantees zero-downtime pipeline re-runs and prevents partial-failure corruption (`NFR-6`, `NFR-10`).
- Isolating operator actions (`ack`, `note`, `resolve`) in `app_state.sqlite` guarantees that operator workflow interactions never mutate raw transaction tables or model anomaly scores (`FR-X1`) and survive pipeline re-runs intact.

### What would change our mind
- A requirement for concurrent multi-user writes into analytical tables or production SATIM scale (thousands of merchants and millions of transactions per day), in which case the repository layer swaps DuckDB for ClickHouse or PostgreSQL+TimescaleDB without changing API contracts or feature schemas.

---

## DL-003 Valid record & duplicates/negatives policy (2026-11-27 00:43)

### Options
1. **Drop every row with any missing field (`amount`, `payment_channel`, or `merchant_category`) and keep negative amounts as reversals** — simple filter, but discards `~2.7%` of valid merchant volume (667 blank categories + 266 blank channels) and distorts DZD sums with corrupted negative values.
2. **Flag non-positive amounts (`non_positive_amount: flag`) to fold into cancellation/refund rates** — appropriate only if negative rows represent paired card reversals lacking a dedicated status code.
3. **Drop missing/non-positive `amount` (`non_positive_amount: drop`), deterministically impute missing `merchant_category` via per-merchant majority (`category_conflict: majority`), map missing `payment_channel` to `"other"` (`flagged`), and deduplicate on the 6 transaction keys `[merchant_id, masked_pan, transaction_date, amount, payment_channel, transaction_status]` keeping the first occurrence** — maximizes clean signal retention while quarantining provably invalid records into `data_quality_issues`.

### Decision
Adopt Option 3 and codify all maps, windows (`train: 2026-09-01..2026-10-24`, `test: 2026-10-25..2026-11-13`), `duplicate_keys`, `non_positive_amount: drop`, and `category_conflict: majority` in `config/cleaning.yaml`. Group `Accepted -> approved`, `Declined -> rejected`, and `{Cancelled, Refunded} -> cancelled`.

### Evidence
- **Non-positive amounts are errors, not reversals:** Across 24,582 train and 8,790 test rows, there are 66 missing amounts (44 train, 22 test), 43 zero amounts (32 train, 11 test), and 43 negative amounts (35 train, 8 test; `-51,047.52` to `-1,529.54` DZD). **0 out of 43** negative rows match any positive row on `(merchant_id, masked_pan, |amount|)`, whereas legitimate refunds use `transaction_status = Refunded` with strictly positive amounts (469/470 train, 164/164 test) and 82/86 non-positive rows have status `Accepted`.
- **Zero category conflicts across all 36 merchants:** All 36 merchants map 1-to-1 to a single canonical category across their non-empty rows, so per-merchant majority lookup recovers all 667 blank `merchant_category` cells (475 train, 192 test) without ambiguity.
- **6-key deduplication catches blank-category clones:** Deduplicating on the 6 transaction keys removes 159 train duplicates (153 exact 7-column copies + 6 identical transaction copies missing only `merchant_category`) and 58 test duplicates, while retaining legitimate 4-key collisions (only 2 train pairs and 1 test pair).

### What would change our mind
- If a future data batch introduces negative-amount settlement adjustments without `Refunded` status that pair deterministically with prior `Accepted` transactions, we would switch `config/cleaning.yaml -> non_positive_amount` from `drop` to `flag` and separate gross vs net DZD indicators.

---

## DL-004 Unit of analysis: merchant-day with hourly sub-features (2026-11-27 00:43)

### Options
1. **Transaction-level scoring aggregated post-hoc to days** — cannot directly score silent merchant-days with zero transactions and misaligns with operational volume/outage patterns.
2. **Merchant-hour scoring (`36 × 74 × 24 ≈ 63.9k` rows)** — captures intraday interruptions directly, but `y_train_labels.csv` (`1,890` rows) and `y_pred_template.csv` (`711` rows) are strictly daily, creating severe label-assignment noise and sparse hourly counts (~`0.5` tx/hour for typical merchants averaging `12.9` tx/day).
3. **Pure merchant-day aggregates from observed transactions only (no complete grid, no hourly features)** — matches label grain, but drops zero-activity outage days from feature tables and misses partial-day terminal/channel interruptions (`S4`).
4. **Complete `merchant × day` grid (from each merchant's `first_seen` day unioned with `y_pred_template.csv`) as the primary scoring unit, enriched with intraday hourly sub-features (`active_hours`, `max_gap_hours`, `first_hour`, `last_hour`, `merchant_hourly` table)** — ADR-004.

### Decision
Adopt Option 4 (ADR-004): score every **merchant-day** on a complete `merchant × day` grid (including zero-transaction days) while computing intraday sub-features from `merchant_hourly` rollups.

### Evidence
- Both ground-truth `y_train_labels.csv` (`35 × 54 = 1,890` `(merchant_id, date)` rows) and required submission `y_pred_template.csv` (`35 × 20 + 11 = 711` `(merchant_id, date)` rows, where `MER-6060` starts `2026-11-03`) are defined at `(merchant_id, date)` granularity.
- **Silent outage days exist in both splits:** 7 labeled train merchant-days (all 6 `INTERRUPTION` days on `MER-3964` plus `2026-10-19` on `MER-9151`) and **11 test template merchant-days** (`MER-7175` 5 d, `MER-2729` 3 d, `MER-6434` 2 d, `MER-3470` 1 d) have **zero transactions** in raw CSVs; without a complete `merchant × day` grid, those 11 submission rows would be missing or unscored.
- Retaining `merchant_hourly` (`max_gap_hours`, `active_hours`, hourly heatmaps) preserves intraday outage visibility for `S4` detection and operator drill-down (`FR-M2`, `FR-M4`) without destabilizing daily supervised calibration.

### What would change our mind
- If Client Question #4 specifies that short intraday gaps never qualify as anomalous days unless full-day volume drops, we will raise `detection.yaml -> signals.s4_interruption.min_gap_ref_hours` rather than changing the merchant-day grain; if SATIM later deploys live streaming alerts, `merchant_hourly` becomes an online intraday pre-alert feed alongside daily scoring.

---

## DL-005 Operational-only vocabulary enforcement (2026-11-27 01:15)

### Options
1. **Prompt-level instruction and manual copy review only** — zero code overhead, but brittle: a single raw `anomaly_type` string in `y_train_labels.csv`, an operator note, or a local LLM reply could emit prohibited misconduct terminology and trigger immediate disqualification (`NFR-4`, `FR-E4`).
2. **Exact lowercase substring matching (`term in text.lower()`)** — misses accented French characters (such as `é`) unless Unicode-normalised, or causes false positives on legitimate operational words sharing short prefixes unless bounded lexically.
3. **Centralised YAML policy (`config/wording.yaml`) + Unicode `NFKD` accent-stripped, case-insensitive, lexical-boundary guard (`satim.wording`: `find_forbidden`, `assert_clean`, `scrub_label`) enforced across pipeline labels, explanations, operator notes, API snapshots, assistant post-checks, and frontend bundle scans.**

### Decision
Adopt Option 3: maintain the single canonical list of 15 disallowed EN/FR misconduct terms, `label_scrub` regex rules, and `preferred` operational vocabulary in `config/wording.yaml` (traceable to deliverable `B4`), enforced programmatically via `satim.wording` and mirrored by a frontend build scan (`wording.test.ts`).

### Evidence
- Normalising via `unicodedata.normalize("NFKD", text)` and stripping combining marks (`Mn`) catches uppercase, mixed-case, and accented French forms identically while `(?<![A-Za-z0-9])...(?![A-Za-z0-9])` boundaries catch snake_case raw labels (Review Focus #2) without false-flagging normal operational words like `volume`.
- Centralising the vocabulary list in `config/wording.yaml` ensures business standard `B4` directly governs backend explanations, `/model/report` label scrubbing, operator note validation, assistant guardrails, and CI tests from one source of truth.

### What would change our mind
- If Arabic-script Darija queries or outputs are added beyond Latin transliteration in the `E2` assistant, we will extend `config/wording.yaml` with Unicode script-aware token patterns alongside `NFKD` Latin normalisation.

---

## DL-006 Definition of "normal reference" (2026-11-27 02:11)

### Options
1. **Simple 7-day or 28-day rolling mean and standard deviation** — fast, but non-robust: a single multi-day outage or surge contaminates both mean and variance, absorbs ongoing incidents into "normal", and ignores Algeria's Friday–Saturday retail peak (`+16%` network volume).
2. **Global split-wide per-merchant median/IQR** — uses future days inside the window (violating causal look-ahead rules) and fails completely on newly onboarded test merchants (`MER-6060`).
3. **Parametric seasonal regression / Prophet per merchant** — heavy runtime and brittle convergence on short series (`11`–`54` days) or low-volume merchants.
4. **Two-pass strictly past-only 28-day trailing median & scaled MAD (`MAD × 1.4826`), adjusted by trailing weekday factor (`clip(dow_median / overall_median, 0.3, 3.0)`), excluding pass-1 outlier days (`|z_tx_count| > 4.0` or `|z_reject_rate| > 4.0`), with `< 7` days category-peer fallback and cross-sectional `network_ratio_tx` / `peer_ratio_tx` (ADR-007).**

### Decision
Adopt Option 4 (ADR-007) across all seven `BASE_METRICS` (`tx_count`, `amount_sum`, `avg_ticket`, `reject_rate`, `cancel_rate`, `unique_cards`, `active_hours`), parameterised in `config/detection.yaml -> baseline`.

### Evidence
- **Zero look-ahead & outage immunity:** Strictly prior windows (`shift(1)`, `j < i`) pass `test_no_look_ahead` to machine precision, while pass-2 outlier exclusion (`exclude_abs_z_above: 4.0`) prevents multi-day interruptions (such as `MER-3964`'s 6-day zero-activity episode) from depressing the subsequent baseline.
- **Weekday & holiday separation:** Adjusting by each merchant's trailing weekday ratio absorbs normal Friday/Saturday retail peaks (`492`–`502` vs `420`–`438.5` tx/day), while `network_ratio_tx` isolates calendar-wide shifts — on Sunday `2026-11-01` (Revolution Day), the network median `ratio_tx_count` drops to **`0.6471`**, allowing detectors to distinguish merchants moving with the holiday network (`network_ratio_tx ≈ 1.0`) from genuine single-merchant outages.
- **Cold-start coverage:** Newly onboarded `MER-6060` (`Healthcare & Pharmacy`, starting `2026-11-03`) cleanly uses scaled category-peer baselines (`baseline_source = "peer"`) across its first 7 days (`2026-11-03`–`2026-11-09`) and transitions to `"own"` on `2026-11-10`, producing zero `NaN` or `Inf` values across all 2,601 merchant-days.

### What would change our mind
- If EDA on a longer multi-month history revealed strong pay-day / end-of-month spikes (`days 1–5` or `25–30`), we would add a bounded day-of-month multiplicative factor alongside the trailing weekday factor.

---

## DL-007 Hybrid Semi-Supervised Detector vs Rejected Alternatives (2026-11-27 03:47)

### Options
1. **Pure-supervised LightGBM (`supervised_lgbm`)** — 16 merchant-relative features, `class_weight: balanced`, no SMOTE, threshold calibrated on 5-fold merchant-grouped out-of-fold scores.
2. **Unsupervised Isolation Forest only (`unsupervised_iforest_only`)** — `s8_multivariate` fitted on label-normal training days only, decision threshold calibrated on train.
3. **Hybrid semi-supervised engine (`hybrid_engine`)** — interpretable signals S1–S7 and S9 blended with `s8_multivariate` (`0.55 × top signal + 0.30 × S8 + 0.15 × second signal`), plus count-support gates, a full-silence floor, same-day decline breadth corroboration, a warm-up confidence factor, causal t-1 persistence, and a holiday co-movement guard. The single decision threshold is calibrated with `calibrate_threshold(..., min_episode_precision=0.60)`.

### Decision
Adopt Option 3 as the production detector (`satim.pipeline.detector`). Every weight and gate lives in `config/detection.yaml -> hybrid`. Options 1 and 2 stay in the codebase as reported comparison baselines (`DetectionResult.comparison`).

### Evidence
Official training split (`1,890` merchant-days, `31` positive days, `7` true episodes):

| Model | Threshold | Episode precision | Episode recall | Episode F1 | Day F1 | PR-AUC | Predicted episodes |
|---|---|---|---|---|---|---|---|
| `hybrid_engine` (selected) | 0.82 | **0.8571** | **0.7143** | **0.7792** | **0.6383** | **0.6338** | 7 |
| `unsupervised_iforest_only` | 0.95 | 0.5000 | 0.1429 | 0.2222 | 0.2222 | 0.2807 | 2 |
| `supervised_lgbm` | 0.94 | 0.3750 | 0.4286 | 0.4000 | 0.1538 | 0.1548 | 8 |

- **Supervised alone fails the hard gate:** `supervised_lgbm` reaches only `0.375` episode precision, below the `0.40` disqualification gate. Three of the five training `anomaly_type` patterns each appear on just one merchant, so merchant-grouped folds cannot learn them.
- **Isolation Forest alone is too narrow:** it isolates the multi-signal surge well (`MER-4705`, mean S8 `0.974`), but scores single-dimension incidents low (`MER-1741` amount spike: mean S8 `0.129`). Recall is only `1/7` episodes.
- **Hybrid noise controls are causal:** count-support gates on short Poisson gaps and tiny reject/cancel counts, plus t-1 persistence, use only same-day or prior-day data. Test scoring takes its t-1 continuity from the training tail, never from future days.
- **Unseen test behaviour (`711` template rows):** `20` predicted days (`2.81%`) in `9` episodes. Revolution Day `2026-11-01`: `0/35` flagged, so the network-wide dip is not raised as a mass incident. `2026-11-05`: `3/36` flagged (`SPIKE_DECLINED`). Cold-start `MER-6060`: `0/11` flagged. Every one of the `11` zero-transaction template rows gets a finite score.
- **Labels are operational only:** `anomaly_type` comes from a fixed map (`DROP_VOLUME`, `ATYPICAL_SURGE`, `SPIKE_DECLINED`, `INTERRUPTION`, `SPIKE_AMOUNT`, `SPIKE_CANCELLED`, `CHANNEL_SHIFT`, `MULTIVARIATE_SHIFT`, `COLD_START_DEVIATION`, `NORMAL`), and each label passes `assert_clean`.

### Caveats
- The hybrid and Isolation Forest metrics are **in-sample** (threshold calibrated on the same training days), and the hybrid gate parameters were set after inspecting training episodes. The `supervised_lgbm` metrics are **out-of-fold**, so the comparison favours the hybrid. A merchant-grouped out-of-fold estimate for the hybrid is still pending.
- The `DROP_VOLUME` episodes on low-volume merchants (`MER-9151`, `MER-8410`) remain the weakest pattern. Several of those days score below threshold.

### What would change our mind
- If a merchant-grouped out-of-fold run of the hybrid fell below `0.60` episode precision, we would loosen or remove the train-tuned gates before accepting it.
- If SATIM supplied a larger labelled history with each anomaly type spread across several merchants, a supervised or stacked model could generalise across merchants and would be re-evaluated against the hybrid.
- If Client Question #4 confirms that partial-day gaps on low-volume merchants are operationally relevant, we would lower `low_vol_gap_tx_center` and accept more alerts.

---

## DL-008 Deterministic Zero-LLM "Ask SATIM" Grounded Assistant (2026-11-27 08:36)

### Options
1. **External hosted LLM API (OpenAI / Gemini / Anthropic) with RAG or text-to-SQL** — flexible phrasing, but violates banking secrecy and offline reproducibility (sends SATIM merchant data outside the local perimeter), adds API key failure modes during jury testing, and risks hallucinated numbers or prohibited wording.
2. **Local Ollama LLM (`qwen2.5:7b-instruct`) as the primary responder** — stays offline, but requires a multi-gigabyte model download, introduces non-deterministic latency on CPU-only laptops, and still requires strict numeric post-verification.
3. **Deterministic zero-LLM grounded engine (`satim.api.ask_engine` behind `POST /api/ask`) with EN / FR / Darija operational intent routing, live `ArtifactRepository` reads, structured citations, and `assert_clean` + `contains_pan` input/output enforcement.**

### Decision
Adopt Option 3 as the production assistant backend for SATIM Pulse: a 100% deterministic, zero-external-call Q&A engine (`POST /api/ask`) that routes English, French, and Darija operational questions (`risque`, `marchand`, `prevision`, `modele`, `incident`, `panne`, `chute`, `wach`, `chkon`, `khatar`, `tawa9o3`) directly to verified repository queries (`merchant_detail`, `at_risk_merchants`, `triage_incidents`, `model_comparison`, `playbooks`, `network_overview`, and grounded `fallback`).

### Evidence
- **Zero hallucination & banking secrecy:** Every single number, merchant health score, forecast range, and model benchmark figure is formatted directly from `ArtifactRepository` artifacts with zero external network calls and sub-10 ms response latency.
- **Hard compliance guardrails:** Both input questions and serialized JSON answers are validated with `satim.wording.assert_clean` and `satim.pipeline.privacy.contains_pan`; disallowed wording or PAN-like digit strings (`\b\d{13,19}\b`) return `422 application/problem+json` without echoing the blocked text (`test_ask.py`: 6/6 tests passing).
- **Verified against official artifacts:** Smoke tests on `data/processed/` return exact grounded answers for `MER-2729` (`44.0/100`, 4 flagged days, `SPIKE_DECLINED`), cold-start `MER-6060` (`100.0/100`, `peer_blend` forecast), at-risk portfolio (`5` at-risk, `4` watch), and `hybrid_engine` selection (`85.7%` episode precision, `77.9%` episode F1).

### What would change our mind
- If SATIM later deploys an on-premise GPU cluster with an audited local model for free-form multi-turn report drafting, the deterministic `ask_engine` would serve as the mandatory tool-execution and numeric-verification layer beneath that on-premise LLM.

---

## DL-009 SATIM Pulse Operational Dashboard, SQLite Triage Persistence & Print PDF Briefs (2026-11-27 08:36)

### Options
1. **Static HTML report + notebook plots** — zero frontend build complexity, but fails interactive operator triage, live status persistence, threshold what-if simulation, and cross-view merchant drill-down.
2. **Full SPA backed by mutable analytical database tables** — interactive, but risks corrupting immutable pipeline outputs when operators acknowledge or annotate incidents, and couples UI edits to batch re-runs.
3. **React 18 + TypeScript + Tailwind CSS + Recharts SPA (`SATIM Pulse`) layered over read-only pipeline artifacts and an isolated SQLite operator state store (`operator_state.db`), with cross-view merchant deep-linking, slide-over Ask SATIM drawer, and CSS `@media print` PDF briefs.**

### Decision
Adopt Option 3: build a clean 5-tab operational console (**Overview**, **Triage Queue**, **Merchants**, **Simulator & Models**, **Playbooks & Audit**) plus two global operational tools (**Ask SATIM** drawer and **Executive Brief** printable modal) and a 1-click **Print Merchant Brief** button on every merchant detail page.

### Evidence
- **10-second operator clarity:** Overview highlights active merchants, 30d DZD volume, open P1 incidents, and a dashed Recharts `ReferenceLine` marking Algerian Revolution Day (`2026-11-01 · 0 False Alarms`). Triage Queue supports multi-filtering, slide-over status updates (`PATCH /api/triage/{id}`), persistent SQLite audit trails, and 1-click deep-linking straight into any merchant's 7-day forecast band chart.
- **Zero-dependency PDF exports:** Pure CSS `@media print` rules (scoped via `body.printing-executive-brief`) strip sidebar/header chrome and export crisp single-column Executive Operations Briefs and 1-page Merchant Health Briefs directly from the browser without heavy server-side Chromium dependencies.
- **Automated frontend quality & wording hygiene:** 8 Vitest suites (`22/22` tests passing), strict `tsc --noEmit` + Vite production build (`0` errors), and automated wording/PAN scans across `frontend/src` and `frontend/dist` (`0` violations).

### What would change our mind
- If SATIM requires scheduled server-side PDF emails dispatched overnight without a browser session, we would add a lightweight WeasyPrint or headless-Playwright batch renderer reusing the exact same JSON endpoints.
