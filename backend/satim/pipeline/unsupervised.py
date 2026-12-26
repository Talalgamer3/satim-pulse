"""Unsupervised Isolation Forest scorer (`s8_multivariate`) with frozen train calibration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

DEFAULT_UNSUPERVISED_FEATURES: tuple[str, ...] = (
    "z_tx_count",
    "z_amount_sum",
    "z_avg_ticket",
    "z_reject_rate",
    "z_cancel_rate",
    "z_unique_cards",
    "z_active_hours",
    "reject_rate",
    "cancel_rate",
    "max_gap_hours",
    "network_ratio_tx",
)

Z_CLIP_BOUND: float = 15.0
MIN_RAW_IQR: float = 1e-3


@dataclass(frozen=True)
class UnsupervisedBundle:
    """Frozen scaler, IsolationForest model, feature list, and train-split calibration stats."""

    scaler: StandardScaler
    model: IsolationForest
    feature_cols: tuple[str, ...]
    raw_median: float
    raw_iqr: float
    raw_p95: float
    z_clip: float = Z_CLIP_BOUND


def _prepare_feature_matrix(
    df: pd.DataFrame,
    feature_cols: tuple[str, ...],
    z_clip: float = Z_CLIP_BOUND,
) -> np.ndarray:
    missing = [col for col in feature_cols if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required unsupervised feature column(s): {missing}")

    cols: list[np.ndarray] = []
    for col in feature_cols:
        arr = np.nan_to_num(
            df[col].to_numpy(dtype=np.float64),
            nan=0.0,
            posinf=z_clip,
            neginf=-z_clip,
        )
        if col.startswith("z_") or col.endswith("_ratio_tx"):
            arr = np.clip(arr, -z_clip, z_clip)
        cols.append(arr)
    return np.column_stack(cols)


def fit_unsupervised(
    train_df: pd.DataFrame,
    cfg: dict[str, Any],
    normal_mask: pd.Series | None = None,
) -> UnsupervisedBundle:
    """Fit StandardScaler and IsolationForest strictly on training data (zero test leakage)."""
    if train_df.empty:
        raise ValueError("Cannot fit unsupervised model on an empty training DataFrame")

    ucfg = cfg.get("unsupervised", cfg) if isinstance(cfg, dict) else {}
    feature_cols = tuple(str(c) for c in ucfg.get("features", DEFAULT_UNSUPERVISED_FEATURES))

    if normal_mask is not None:
        mask_arr = np.asarray(normal_mask, dtype=bool)
        fit_df = train_df.loc[mask_arr]
        if fit_df.empty:
            fit_df = train_df
    else:
        fit_df = train_df

    x_fit = _prepare_feature_matrix(fit_df, feature_cols)
    scaler = StandardScaler()
    x_fit_scaled = scaler.fit_transform(x_fit)

    max_samples_cfg = ucfg.get("max_samples", "auto")
    max_samples: int | float | str = (
        str(max_samples_cfg)
        if isinstance(max_samples_cfg, str)
        else (int(max_samples_cfg) if isinstance(max_samples_cfg, int) else float(max_samples_cfg))
    )
    contamination_cfg = ucfg.get("contamination", 0.02)
    contamination: float | str = (
        str(contamination_cfg) if isinstance(contamination_cfg, str) else float(contamination_cfg)
    )

    model = IsolationForest(
        n_estimators=int(ucfg.get("n_estimators", 200)),
        max_samples=max_samples,
        contamination=contamination,
        random_state=int(ucfg.get("random_state", 42)),
        n_jobs=1,
    )
    model.fit(x_fit_scaled)

    x_train_scaled = scaler.transform(_prepare_feature_matrix(train_df, feature_cols))
    raw_train = -model.decision_function(x_train_scaled)
    q25, q50, q75, q95 = np.quantile(raw_train, [0.25, 0.50, 0.75, 0.95])
    raw_iqr = max(float(q75 - q25), MIN_RAW_IQR)

    return UnsupervisedBundle(
        scaler=scaler,
        model=model,
        feature_cols=feature_cols,
        raw_median=float(q50),
        raw_iqr=raw_iqr,
        raw_p95=float(q95),
    )


def score_unsupervised(df: pd.DataFrame, bundle: UnsupervisedBundle) -> pd.DataFrame:
    """Score rows with frozen ``bundle`` into ``iforest_raw`` and bounded ``s8_multivariate``."""
    out = df.copy()
    if out.empty:
        out["iforest_raw"] = pd.Series(dtype=np.float64)
        out["s8_multivariate"] = pd.Series(dtype=np.float64)
        return out

    x_mat = _prepare_feature_matrix(out, bundle.feature_cols, z_clip=bundle.z_clip)
    x_scaled = bundle.scaler.transform(x_mat)
    raw = np.nan_to_num(
        -bundle.model.decision_function(x_scaled),
        nan=bundle.raw_median,
        posinf=bundle.raw_p95 + 10.0 * bundle.raw_iqr,
        neginf=bundle.raw_median - 10.0 * bundle.raw_iqr,
    )

    center = bundle.raw_p95 + 0.5 * bundle.raw_iqr
    scale = max(0.5 * bundle.raw_iqr, MIN_RAW_IQR)
    logits = np.clip((raw - center) / scale, -40.0, 40.0)
    s8 = 1.0 / (1.0 + np.exp(-logits))

    out["iforest_raw"] = raw.astype(np.float64)
    out["s8_multivariate"] = np.clip(s8, 0.0, 1.0).astype(np.float64)
    return out
