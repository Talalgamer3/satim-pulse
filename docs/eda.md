# Exploratory Data Analysis & Cleaning Decisions

> Profiled exclusively on the four official files in `data/raw/`. Card identifiers are never printed here; only abstract mask patterns and aggregate counts are reported.

## 1. Official Dataset Summary

| File | Rows | Window | Merchants | Key Integrity & Imperfections | SHA-256 (first 16) |
| :--- | ---: | :--- | ---: | :--- | :--- |
| `X_train_transactions.csv` | 24,582 | `2026-09-01` – `2026-10-24` (54 d) | 35 | 44 missing `amount`, 195 missing `channel`, 475 missing `category`, 32 zero + 35 negative `amount`, 159 `6-key` duplicates | `f2a3864f7f43ef99` |
| `y_train_labels.csv` | 1,890 | `2026-09-01` – `2026-10-24` (54 d) | 35 | 0 missing, 0 duplicates; 31 anomalous merchant-days (`1.64%`) across 7 episodes | `c4f5a81bfe3818a3` |
| `X_test_transactions.csv` | 8,790 | `2026-10-25` – `2026-11-13` (20 d) | 36 | 22 missing `amount`, 71 missing `channel`, 192 missing `category`, 11 zero + 8 negative `amount`, 58 `6-key` duplicates | `eff12565b11eb195` |
| `y_pred_template.csv` | 711 | `2026-10-25` – `2026-11-13` (20 d) | 36 | 0 duplicates; `35 × 20 = 700` base rows + `11` rows for new merchant `MER-6060` (`2026-11-03`–`13`) | `e11a057e85c599eb` |

- **Timestamps & windows:** 100% of train (`24,582`) and test (`8,790`) rows use timezone-naive `%Y-%m-%d %H:%M:%S` (`2026-09-01 00:01:45` to `2026-10-24 23:57:57` in train; `2026-10-25 00:01:22` to `2026-11-13 23:58:09` in test). Zero unparseable or out-of-window dates exist in the current snapshot, and final test day `2026-11-13` spans all 24 hours (`00`–`23`, 460 rows, no partial-day truncation).
- **PAN mask hygiene:** Zero missing values; 5,253 unique tokens in train and 4,434 in test. Every row matches the 19-character grouped mask `DDDD DD** **** DDDD` (zero unmasked 13–19 digit PANs). Ingestion replaces `masked_pan` immediately with keyed HMAC `card_ref`, and `privacy.PAN_PATTERN` must match space-separated masked groups as well as contiguous masks.

## 2. Observed Vocabularies & Distribution Profiles

- **`transaction_status` (0 missing, 4 values):** `Accepted` (22,962 train / 8,113 test; `93.1%`), `Declined` (706 / 314; `3.1%`), `Cancelled` (444 / 199; `1.9%`), `Refunded` (470 / 164; `1.9%`). Grouped into `approved` (`Accepted`), `rejected` (`Declined`), and `cancelled` (`Cancelled`, `Refunded`).
- **`payment_channel` (195 train / 71 test empty `""`):** `E-commerce (CIB / Edahabia)` (`34.3%` → `ECOM`), `TPE / POS Terminal` (`33.5%` → `POS`), `Mobile App` (`17.2%` → `MOBILE`), `Contactless / NFC` (`10.6%` → `NFC`), `Bank Transfer / Virement` (`3.7%` → `TRANSFER`), blank `""` (`0.8%` → `other`, flagged).
- **`merchant_category` (475 train / 192 test empty `""`):** 7 canonical categories across 36 merchants — `Food & Dining` (8 merchants), `Retail & Apparel` (7), `Electronics & Tech` (6), `Groceries & Supermarkets` (5), `Digital Services & Telecom` (4), `Healthcare & Pharmacy` (4, including `MER-6060`), `Travel & Hospitality` (2). **Zero merchants have conflicting non-empty categories**, and all 36 merchants have ≥ 95% non-empty category rows.
- **`amount` quantiles (positive DZD):** Train (`n = 24,471`): min `500.00`, p25 `3,022.60`, median `5,949.01`, p75 `14,717.35`, p95 `52,228.77`, p99 `103,476.29`, max `600,000.00` (mean `13,587.24`). Test (`n = 8,749`): min `463.56`, median `5,861.62`, p95 `55,044.80`, max `604,607.42` (mean `14,561.15`).

## 3. Cleaning Rules & Empirical Justification (`config/cleaning.yaml`)

1. **Missing `amount` (44 train, 22 test) → `dropped` (`missing_amount`):** Value cannot be aggregated or verified without an amount.
2. **Zero & negative `amount` (32 zero + 35 negative in train; 11 zero + 8 negative in test) → `non_positive_amount: drop`:**
   - **0 of 35** negative train rows and **0 of 8** negative test rows pair with any positive/accepted row on `(merchant_id, card, |amount|)`.
   - Legitimate refunds already use `transaction_status = Refunded` with **positive** amounts (469/470 in train, 164/164 in test), whereas 82/86 combined non-positive rows carry `Accepted` (`-51,047.52` to `0.00` DZD), confirming corrupted sign/zero entries rather than reversals.
3. **Missing `merchant_category` (475 train, 192 test) → imputed via `category_conflict: majority` (`fixed`):** Every merchant maps 1-to-1 to a single category across its valid rows, recovering all 667 blank category cells deterministically.
4. **Missing `payment_channel` (195 train, 71 test) → mapped to `"other"` (`unknown_channel`, `flagged`):** Retains valid transaction counts and DZD totals instead of discarding `~0.8%` of merchant volume.
5. **Exact duplicates on 6 transaction keys (`merchant_id, masked_pan, transaction_date, amount, payment_channel, transaction_status`) → keep first, `dropped` (`exact_duplicate`):** Removes **159 duplicates in train** (153 full 7-column copies + 6 copies identical on all 6 transaction fields where one duplicate row omitted `merchant_category`) and **58 duplicates in test**. Near-collisions on 4 keys (`merchant_id, masked_pan, ts, amount` with different channel/category) affect only 2 train pairs and 1 test pair and are retained.

## 4. Labels, Silent Days, Seasonality & Unseen Test Scenarios

- **Training labels & episodes:** 31 positive merchant-days (`1.64%`) form **7 episodes** across 7 merchants (lengths `1, 3, 4, 4, 5, 6, 8` days; median `4.0`, mean `4.43`), concentrated in `2026-10-17`–`2026-10-24`: `DROP_VOLUME` (11 d: `MER-9151` 8 d, `MER-8410` 3 d), `SPIKE_DECLINED` (6 d: `MER-5940` 5 d, `MER-3470` 1 d; mean declined rate `63.9%` vs `2.7%` normal), `INTERRUPTION` (6 d: `MER-3964` with 0 tx/day), `SPIKE_AMOUNT` (4 d: `MER-1741`), and `ATYPICAL_SURGE` (4 d: `MER-4705`, ~`3.1×` count + `24.6%` cancelled rate). Zero forbidden vocabulary appears in `anomaly_type` (dynamic `scrub_label()` remains active).
- **Zero-activity grid requirement:** 7 labeled train merchant-days and **11 `y_pred_template.csv` merchant-days** (`MER-7175` 5 d, `MER-2729` 3 d, `MER-6434` 2 d, `MER-3470` 1 d) have **0 transactions** in raw CSVs — proving that building a complete `merchant × day` grid unioned with template keys is mandatory.
- **New merchant cold-start:** `MER-6060` (`Healthcare & Pharmacy`) onboards on `2026-11-03` (81 rows across 11 days, 3–13 tx/day), requiring `< 7 d` peer-category baseline fallback (`S9`).
- **Algerian weekend (Fri–Sat) seasonality:** Clean network median volume rises to **492.0 tx/day** on Fridays (`6.65M DZD`) and **502.0 tx/day** on Saturdays (`6.77M DZD`) vs **420.0–438.5 tx/day** (`5.84M–6.07M DZD`) on Sun–Thu (`+16%` weekend retail peak).
- **Sunday `2026-11-01` (Revolution Day) & systemic test events:** On `2026-11-01`, clean network activity drops `-37.8%` in count (**265** vs **426.0** median other Sunday; `0.622×`) and `-45.3%` in DZD (`3.22M` vs `5.88M`), with **21/35 merchants** below `0.80×` their Sunday median and `TRANSFER` at 0 tx. Separately, **Thursday `2026-11-05`** shows a sharp multi-merchant `Declined` surge (**71 declined** vs `~12` normal), motivating systemic signal `S8` and incident grouping `E3`.

## Client answers

- **Q1 (Public holiday `2026-11-01` network-wide drop — expected shift vs flaggable anomaly):** _Pending Client Desk confirmation (provisional config: `detection.yaml -> systemic.holiday_policy: suppress`, `s1_drop.holiday_damping: 0.5`)._
- **Q2 (Multi-merchant channel/gateway incident — per-merchant `is_anomaly = 1` propagation):** _Pending Client Desk confirmation (provisional: flag each affected merchant-day exceeding rule/ensemble threshold and group into one `E3` incident)._
- **Q3 (Newly onboarded merchant `MER-6060` ramp-up policy during first `< 7` days):** _Pending Client Desk confirmation (provisional: category peer-scaled baseline with `0.8×` confidence factor; flag only severe peer ratio deviations via `S9`)._
- **Q4 (Partial-day silent window threshold for `S4` activity interruption):** _Pending Client Desk confirmation (provisional: `tx_count == 0` when `base_tx_count >= 5`, or silent gap exceeding `max(3h, p95 trailing gap)`)._
