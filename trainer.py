"""
trainer.py — ML Model Trainer for Matadar Buy Signal Prediction
Run this manually after the collector has accumulated enough data (1-2 weeks recommended).

What it does:
  1. Loads your trade history (history_*.json) as labeled examples
  2. Joins each trade with the market conditions that existed at buy time
  3. Engineers all features via features.py
  4. Trains a LightGBM binary classifier (label = trade was profitable)
  5. Saves ml_model.pkl + prints feature importance + backtest report

Usage:
    python trainer.py

Output:
    ml_model.pkl          — loaded by bot.py for live scoring
    feature_importance.txt — which features matter most
"""

import glob
import json
import logging
import pickle
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("trainer")

DB_PATH    = Path("market_data.db")
MODEL_PATH = Path("ml_model.pkl")

# ── Label definition: what counts as a "good" trade?
PROFIT_THRESHOLD = 1.3  # pnl_pct >= 1.3% → label = 1


# ─────────────────────────────────────────────────────────────
# DEPENDENCY CHECK
# ─────────────────────────────────────────────────────────────

def check_deps():
    missing = []
    for pkg in ("lightgbm", "sklearn", "pandas", "numpy"):
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        log.error(f"Missing packages: {missing}")
        log.error("Run: pip install -r requirements_ml.txt")
        sys.exit(1)

check_deps()

import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.metrics import classification_report, roc_auc_score
from features import build_features, feature_names


# ─────────────────────────────────────────────────────────────
# LOAD TRADE HISTORY
# ─────────────────────────────────────────────────────────────

def load_all_trades() -> list:
    """Load all history_*.json files from the current directory."""
    trades = []
    for path in glob.glob("history_*.json"):
        try:
            with open(path) as f:
                batch = json.load(f)
                trades.extend(batch)
                log.info(f"Loaded {len(batch)} trades from {path}")
        except Exception as e:
            log.warning(f"Failed to load {path}: {e}")
    log.info(f"Total trades loaded: {len(trades)}")
    return trades


# ─────────────────────────────────────────────────────────────
# DB HELPERS
# ─────────────────────────────────────────────────────────────

def get_candles_at_time(conn: sqlite3.Connection, symbol: str, buy_ts: int, n: int = 168) -> list:
    """
    Get the N hourly candles that were available at buy_ts for a symbol.
    Returns closes and volumes in chronological order.
    """
    rows = conn.execute(
        """SELECT close, volume, high, low FROM candles_1h
           WHERE symbol = ? AND open_time <= ?
           ORDER BY open_time DESC LIMIT ?""",
        (symbol, buy_ts * 1000, n)  # open_time is in ms
    ).fetchall()
    rows.reverse()  # chronological order
    closes  = [r[0] for r in rows]
    volumes = [r[1] for r in rows]
    highs   = [r[2] for r in rows]
    lows    = [r[3] for r in rows]
    return closes, volumes, highs, lows


def get_btc_eth_at_time(conn: sqlite3.Connection, buy_ts: int, n: int = 168) -> tuple:
    """Get BTC and ETH closes at/before buy_ts."""
    def _get(sym):
        rows = conn.execute(
            """SELECT close FROM btc_eth_prices
               WHERE symbol = ? AND open_time <= ?
               ORDER BY open_time DESC LIMIT ?""",
            (sym, buy_ts * 1000, n)
        ).fetchall()
        rows.reverse()
        return [r[0] for r in rows]
    return _get("BTCUSDT"), _get("ETHUSDT")


def get_fear_greed_at_time(conn: sqlite3.Connection, buy_ts: int) -> Optional[int]:
    """Get the most recent fear/greed value at or before buy_ts."""
    row = conn.execute(
        "SELECT value FROM fear_greed WHERE ts <= ? ORDER BY ts DESC LIMIT 1",
        (buy_ts,)
    ).fetchone()
    return row[0] if row else None


# ─────────────────────────────────────────────────────────────
# BUILD DATASET
# ─────────────────────────────────────────────────────────────

def build_dataset(trades: list) -> pd.DataFrame:
    """
    Join each trade with its market context at buy time → feature matrix.
    Skips trades where not enough candle data exists.
    """
    if not DB_PATH.exists():
        log.error(f"Database not found: {DB_PATH}")
        log.error("Run collector.py first to gather market data.")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    rows = []
    skipped = 0

    for trade in trades:
        symbol   = trade.get("symbol", "")
        buy_time = trade.get("buy_time", "")
        pnl_pct  = trade.get("pnl_pct", 0.0)

        if not symbol or not buy_time:
            skipped += 1
            continue

        # Parse buy timestamp
        try:
            dt = datetime.fromisoformat(buy_time.replace("Z", "+00:00"))
            buy_ts = int(dt.timestamp())
        except Exception:
            skipped += 1
            continue

        # Get market data at buy time
        closes, volumes, highs, lows = get_candles_at_time(conn, symbol, buy_ts)
        btc_closes, eth_closes = get_btc_eth_at_time(conn, buy_ts)
        fear_greed = get_fear_greed_at_time(conn, buy_ts)

        # Need at least 24 candles to build meaningful features
        if len(closes) < 24:
            log.debug(f"Skipping {symbol} @ {buy_time}: only {len(closes)} candles in DB")
            skipped += 1
            continue

        # Build feature dict
        dt_utc = datetime.fromtimestamp(buy_ts, tz=timezone.utc)
        try:
            feats = build_features(
                closes_1h=closes,
                volumes_1h=volumes,
                highs_1h=highs,
                lows_1h=lows,
                btc_closes_1h=btc_closes,
                eth_closes_1h=eth_closes,
                fear_greed=fear_greed,
                hour_of_day=dt_utc.hour,
                day_of_week=dt_utc.weekday(),
            )
        except Exception as e:
            log.warning(f"Feature build failed for {symbol}: {e}")
            skipped += 1
            continue

        # Add label and metadata
        feats["label"]       = 1 if pnl_pct >= PROFIT_THRESHOLD else 0
        feats["pnl_pct"]     = pnl_pct
        feats["symbol"]      = symbol
        feats["buy_time"]    = buy_time
        feats["exit_reason"] = trade.get("exit_reason", "")

        rows.append(feats)

    conn.close()
    log.info(f"Dataset built: {len(rows)} samples, {skipped} skipped (insufficient data)")

    if not rows:
        log.error("No training samples! Make sure collector.py has been running for at least 24h.")
        sys.exit(1)

    df = pd.DataFrame(rows)
    return df


# ─────────────────────────────────────────────────────────────
# TRAIN
# ─────────────────────────────────────────────────────────────

def train(df: pd.DataFrame):
    feat_cols = feature_names()
    # Only keep feature columns that exist in df
    feat_cols = [c for c in feat_cols if c in df.columns]

    X = df[feat_cols].values
    y = df["label"].values

    pos_count = y.sum()
    neg_count = len(y) - pos_count
    log.info(f"Label distribution: {pos_count} profitable ({pos_count/len(y)*100:.1f}%), "
             f"{neg_count} losses ({neg_count/len(y)*100:.1f}%)")

    if pos_count < 10 or neg_count < 10:
        log.warning("Very few samples in one class — model may not generalize well. "
                    "Collect more data before trusting predictions.")

    # LightGBM params — tuned for small crypto datasets
    scale_pos_weight = neg_count / pos_count if pos_count > 0 else 1.0
    params = {
        "objective":        "binary",
        "metric":           "auc",
        "boosting_type":    "gbdt",
        "num_leaves":       31,
        "learning_rate":    0.05,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq":     5,
        "min_child_samples": 5,
        "scale_pos_weight": scale_pos_weight,
        "verbose":          -1,
        "n_estimators":     500,
        "early_stopping_rounds": 50,
    }

    log.info("Running 5-fold cross-validation...")
    model = lgb.LGBMClassifier(**params)

    # Cross-validation AUC
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    cv_scores = cross_val_score(model, X, y, cv=skf, scoring="roc_auc")
    log.info(f"CV AUC scores: {cv_scores.round(3)}")
    log.info(f"Mean CV AUC: {cv_scores.mean():.3f} ± {cv_scores.std():.3f}")

    if cv_scores.mean() < 0.55:
        log.warning("AUC near 0.5 — model is barely better than random. "
                    "Need more data or the features aren't predictive yet. "
                    "Keep collecting and retrain in another week.")

    # Final model on all data
    log.info("Training final model on all data...")
    model.fit(X, y)

    # ── Feature importance ─────────────────────────────────────
    importances = sorted(
        zip(feat_cols, model.feature_importances_),
        key=lambda x: x[1], reverse=True
    )
    log.info("\n─── Top 20 Most Important Features ───")
    for name, imp in importances[:20]:
        bar = "█" * int(imp / max(i for _, i in importances) * 30)
        log.info(f"  {name:<35} {bar} {imp:.0f}")

    # Save to file
    with open("feature_importance.txt", "w") as f:
        f.write("Feature Importance Report\n")
        f.write(f"Generated: {datetime.now().isoformat()}\n")
        f.write(f"Model CV AUC: {cv_scores.mean():.3f} ± {cv_scores.std():.3f}\n\n")
        for name, imp in importances:
            f.write(f"{name:<40} {imp:.1f}\n")
    log.info("Feature importance saved to feature_importance.txt")

    # ── Backtest report ────────────────────────────────────────
    df["ml_score"] = model.predict_proba(X)[:, 1]
    backtest_report(df)

    # ── Save model ─────────────────────────────────────────────
    model_data = {
        "model":       model,
        "feature_cols": feat_cols,
        "trained_at":  datetime.now(timezone.utc).isoformat(),
        "n_samples":   len(df),
        "cv_auc_mean": float(cv_scores.mean()),
        "cv_auc_std":  float(cv_scores.std()),
    }
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(model_data, f)
    log.info(f"✅ Model saved to {MODEL_PATH}")

    return model, feat_cols


def backtest_report(df: pd.DataFrame):
    """Simulate applying the ML filter at different thresholds and show win rates."""
    log.info("\n─── Backtest: ML Filter Impact ───")
    log.info(f"  {'Threshold':<12} {'Trades Taken':<15} {'Win Rate':<12} {'Avg PnL%':<12} {'vs Baseline'}")
    log.info(f"  {'-'*65}")

    baseline_wr  = df["label"].mean() * 100
    baseline_pnl = df["pnl_pct"].mean()
    log.info(f"  {'No filter':<12} {len(df):<15} {baseline_wr:<12.1f} {baseline_pnl:<12.2f} (baseline)")

    for threshold in (0.5, 0.55, 0.60, 0.65, 0.70, 0.75):
        filtered = df[df["ml_score"] >= threshold]
        if len(filtered) == 0:
            continue
        wr  = filtered["label"].mean() * 100
        avg = filtered["pnl_pct"].mean()
        pct_taken = len(filtered) / len(df) * 100
        log.info(f"  {threshold:<12.2f} {len(filtered):<6} ({pct_taken:.0f}%)     "
                 f"{wr:<12.1f} {avg:<12.2f} {wr - baseline_wr:+.1f}%")

    log.info("\n  Recommendation: pick the threshold where win rate improvement")
    log.info("  is significant without filtering out too many trades (>30% kept).")


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────

def main():
    log.info("=" * 60)
    log.info("Matadar ML Trainer")
    log.info("=" * 60)

    trades = load_all_trades()
    if len(trades) < 20:
        log.warning(f"Only {len(trades)} trades found. Model accuracy will be low.")
        log.warning("Keep running bot.py and collector.py to gather more data.")
        if len(trades) < 5:
            log.error("Too few trades to train. Exiting.")
            sys.exit(1)

    log.info("Building feature dataset...")
    df = build_dataset(trades)

    log.info(f"\nDataset shape: {df.shape}")
    log.info(f"Features: {len(feature_names())}")
    log.info(f"Symbols in dataset: {df['symbol'].nunique()}")
    log.info(f"Date range: {df['buy_time'].min()} → {df['buy_time'].max()}")

    train(df)

    log.info("\n" + "=" * 60)
    log.info("Training complete!")
    log.info(f"  Model: {MODEL_PATH}")
    log.info(f"  Features: feature_importance.txt")
    log.info("  → Restart bot.py to load the new model")
    log.info("=" * 60)


if __name__ == "__main__":
    main()
