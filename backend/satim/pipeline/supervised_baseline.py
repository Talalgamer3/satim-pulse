"""Pure-supervised LightGBM baseline evaluated as a rejected alternative (D2 / FR-A5)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier

from satim.pipeline.evaluate import calibrate_threshold, merchant_group_folds

DEFAULT_SUPERVISED_FEATURES: tuple[str, ...] = (
    "z_tx_count",
    "z_amount_sum",
    "z_avg_ticket",
    "z_reject_rate",
    "z_cancel_rate",
    "z_unique_cards",
    "z_active_hours",
    "ratio_tx_count",
    "reject_rate",
    "cancel_rate",
    "max_gap_hours",
    "has_activity",
    "is_weekend",
    "is_holiday",
    "network_ratio_tx",
    "peer_ratio_tx",
)

FORBIDDEN_IDENTITY_FEATURES: frozenset[str] = frozenset(
    {"merchant_id", "day", "date", "category", "tx_count", "amount_sum"}
)


def _extract_supervised_cfg(cfg: dict[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    scfg = cfg.get("supervised_baseline", cfg) if isinstance(cfg, dict) else {}
    features = tuple(str(col) for col in scfg.get("features", DEFAULT_SUPERVISED_FEATURES))
    bad = FORBIDDEN_IDENTITY_FEATURES.intersection(features)
    if bad:
        raise ValueError(f"Forbidden identity/absolute feature(s) in supervised model: {bad}")
    return scfg, features


def _build_feature_frame(df: pd.DataFrame, features: tuple[str, ...]) -> pd.DataFrame:
    missing = [col for col in features if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required supervised feature column(s): {missing}")

    data: dict[str, np.ndarray] = {}
    for col in features:
        s = df[col]
        if pd.api.types.is_bool_dtype(s):
            arr = s.to_numpy(dtype=np.float64)
        else:
            arr = pd.to_numeric(s, errors="coerce").to_numpy(dtype=np.float64)
        data[col] = np.nan_to_num(arr, nan=0.0, posinf=100.0, neginf=-100.0)
    return pd.DataFrame(data, columns=list(features))


def _to_binary_target(series: pd.Series) -> np.ndarray:
    if pd.api.types.is_bool_dtype(series):
        return series.to_numpy(dtype=np.int64)
    num = pd.to_numeric(series, errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    return (num > 0.0).astype(np.int64)


def _make_lgbm_classifier(scfg: dict[str, Any]) -> LGBMClassifier:
    return LGBMClassifier(
        n_estimators=int(scfg.get("n_estimators", 100)),
        learning_rate=float(scfg.get("learning_rate", 0.05)),
        max_depth=int(scfg.get("max_depth", 3)),
        num_leaves=int(scfg.get("num_leaves", 7)),
        min_child_samples=int(scfg.get("min_child_samples", 15)),
        class_weight=scfg.get("class_weight", "balanced"),
        random_state=int(scfg.get("random_state", 42)),
        deterministic=True,
        n_jobs=1,
        verbosity=-1,
    )


def _fit_and_score_fold(
    x_train: pd.DataFrame,
    y_train: np.ndarray,
    x_eval: pd.DataFrame,
    scfg: dict[str, Any],
) -> np.ndarray:
    if x_eval.empty:
        return np.zeros(0, dtype=np.float64)
    if np.unique(y_train).size < 2:
        return np.full(len(x_eval), float(y_train.mean()), dtype=np.float64)

    clf = _make_lgbm_classifier(scfg)
    clf.fit(x_train, y_train)
    probs = clf.predict_proba(x_eval)[:, 1]
    return np.clip(np.nan_to_num(probs, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)


def evaluate_supervised_cv(
    train_df: pd.DataFrame,
    cfg: dict[str, Any],
    n_splits: int = 5,
) -> dict[str, Any]:
    """Run leak-free merchant-group CV and calibrate episode-precision threshold."""
    if train_df.empty:
        raise ValueError("Cannot evaluate supervised CV on an empty DataFrame")

    scfg, features = _extract_supervised_cfg(cfg)
    x_all = _build_feature_frame(train_df, features)
    y_all = _to_binary_target(train_df["is_anomaly"])
    folds = merchant_group_folds(train_df, y_col="is_anomaly", n_splits=n_splits)

    oof_scores = np.zeros(len(train_df), dtype=np.float64)
    for tr_idx, va_idx in folds:
        oof_scores[va_idx] = _fit_and_score_fold(
            x_all.iloc[tr_idx],
            y_all[tr_idx],
            x_all.iloc[va_idx],
            scfg,
        )

    day_col = "day" if "day" in train_df.columns else "date"
    eval_frame = pd.DataFrame(
        {
            "merchant_id": train_df["merchant_id"].astype(str).to_numpy(),
            "day": pd.to_datetime(train_df[day_col]).dt.date.to_numpy(),
            "is_anomaly": y_all,
            "anomaly_score": oof_scores,
        }
    )
    min_ep_prec = float(cfg.get("threshold", {}).get("min_episode_precision", 0.60))
    tau, metrics = calibrate_threshold(
        eval_frame,
        score_col="anomaly_score",
        y_col="is_anomaly",
        min_episode_precision=min_ep_prec,
    )
    return {
        "model_name": "supervised_lgbm",
        "threshold": float(tau),
        "metrics": metrics,
        "oof_scores": oof_scores,
    }


def fit_predict_supervised(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    cfg: dict[str, Any],
) -> np.ndarray:
    """Fit pure-supervised LightGBM on full ``train_df`` and score ``test_df``."""
    if train_df.empty:
        raise ValueError("Cannot fit supervised baseline on an empty training DataFrame")
    if test_df.empty:
        return np.zeros(0, dtype=np.float64)

    scfg, features = _extract_supervised_cfg(cfg)
    x_train = _build_feature_frame(train_df, features)
    y_train = _to_binary_target(train_df["is_anomaly"])
    x_test = _build_feature_frame(test_df, features)
    return _fit_and_score_fold(x_train, y_train, x_test, scfg)
