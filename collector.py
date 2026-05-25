"""
collector.py — Background Market Data Collector for ML Training
Run this alongside bot.py (in a separate terminal) or as a background task.

It collects:
  - Fear & Greed index (every 1h)
  - BTC & ETH hourly prices
  - Top-300 coin 1h candles + 24h ticker data
  - Everything saved to market_data.db (SQLite)

Usage:
    python collector.py

The script runs forever. Stop it with Ctrl+C.
Data accumulates in market_data.db — trainer.py reads from it.
"""

import asyncio
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

# ─────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────
BINANCE_BASE      = "https://api.binance.com/api/v3"
FEAR_GREED_URL    = "https://api.alternative.me/fng/?limit=1"
COINGECKO_BASE    = "https://api.coingecko.com/api/v3"
DB_PATH           = Path("market_data.db")

COLLECT_INTERVAL  = 300   # seconds between full collection cycles (5 min)
CANDLE_LIMIT      = 168   # 7 days of 1h candles
TOP_N_COINS       = 300   # collect data for top N by 24h volume
MIN_PRICE         = 0.001 # Strategy price limits
MAX_PRICE         = 1.00
STABLECOINS       = {
    "USDT","USDC","DAI","BUSD","TUSD","USDP","FDUSD",
    "USDD","FRAX","LUSD","GUSD","SUSD","EURC","PYUSD","AEUR",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("collector")


# ─────────────────────────────────────────────────────────────
# DATABASE SETUP
# ─────────────────────────────────────────────────────────────

def init_db():
    """Create tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # Fear & Greed index — one row per day
    c.execute("""
        CREATE TABLE IF NOT EXISTS fear_greed (
            ts          INTEGER PRIMARY KEY,  -- unix timestamp
            value       INTEGER,              -- 0-100
            label       TEXT,                 -- e.g. "Greed"
            collected_at TEXT
        )
    """)

    # Hourly candle data per coin
    c.execute("""
        CREATE TABLE IF NOT EXISTS candles_1h (
            symbol      TEXT,
            open_time   INTEGER,              -- unix ms
            open        REAL,
            high        REAL,
            low         REAL,
            close       REAL,
            volume      REAL,
            trades      INTEGER,
            collected_at TEXT,
            PRIMARY KEY (symbol, open_time)
        )
    """)

    # BTC and ETH dedicated price table (for cross-correlation features)
    c.execute("""
        CREATE TABLE IF NOT EXISTS btc_eth_prices (
            symbol      TEXT,
            open_time   INTEGER,
            close       REAL,
            volume      REAL,
            PRIMARY KEY (symbol, open_time)
        )
    """)

    # Market snapshot — 24h ticker data per coin per collection cycle
    c.execute("""
        CREATE TABLE IF NOT EXISTS market_snapshot (
            symbol          TEXT,
            ts              INTEGER,          -- unix timestamp of collection
            price           REAL,
            price_change_pct REAL,            -- 24h change %
            volume_usdt     REAL,             -- 24h volume in USDT
            high_24h        REAL,
            low_24h         REAL,
            count           INTEGER,          -- number of trades in 24h
            PRIMARY KEY (symbol, ts)
        )
    """)

    # Collector run log (for debugging and continuity)
    c.execute("""
        CREATE TABLE IF NOT EXISTS collector_runs (
            ts              INTEGER PRIMARY KEY,
            coins_collected INTEGER,
            duration_sec    REAL,
            error           TEXT
        )
    """)

    conn.commit()
    conn.close()
    log.info(f"Database ready: {DB_PATH.absolute()}")


def save_fear_greed(value: int, label: str):
    conn = sqlite3.connect(DB_PATH)
    ts = int(datetime.now(timezone.utc).timestamp())
    try:
        conn.execute(
            "INSERT OR REPLACE INTO fear_greed (ts, value, label, collected_at) VALUES (?, ?, ?, ?)",
            (ts - (ts % 3600), value, label, datetime.now(timezone.utc).isoformat())  # round to hour
        )
        conn.commit()
    finally:
        conn.close()


def save_candles(symbol: str, candles: list):
    """Save a batch of 1h candles to the DB."""
    conn = sqlite3.connect(DB_PATH)
    now_iso = datetime.now(timezone.utc).isoformat()
    table = "btc_eth_prices" if symbol in ("BTCUSDT", "ETHUSDT") else "candles_1h"
    try:
        if table == "candles_1h":
            conn.executemany(
                "INSERT OR REPLACE INTO candles_1h VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (symbol, int(c[0]), float(c[1]), float(c[2]), float(c[3]),
                     float(c[4]), float(c[5]), int(c[8]), now_iso)
                    for c in candles
                ]
            )
        else:
            conn.executemany(
                "INSERT OR REPLACE INTO btc_eth_prices VALUES (?,?,?,?)",
                [(symbol, int(c[0]), float(c[4]), float(c[5])) for c in candles]
            )
        conn.commit()
    finally:
        conn.close()


def save_market_snapshot(rows: list):
    """rows = list of (symbol, ts, price, price_change_pct, volume_usdt, high_24h, low_24h, count)"""
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executemany(
            "INSERT OR REPLACE INTO market_snapshot VALUES (?,?,?,?,?,?,?,?)",
            rows
        )
        conn.commit()
    finally:
        conn.close()


def log_run(coins: int, duration: float, error: str = ""):
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO collector_runs VALUES (?,?,?,?)",
            (int(time.time()), coins, duration, error or None)
        )
        conn.commit()
    finally:
        conn.close()


def get_latest_fear_greed() -> Optional[int]:
    """Read the most recent fear/greed value from the DB."""
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute(
            "SELECT value FROM fear_greed ORDER BY ts DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def get_recent_candles(symbol: str, limit: int = 168) -> List[dict]:
    """Return the most recent N hourly candles for a symbol."""
    conn = sqlite3.connect(DB_PATH)
    table = "btc_eth_prices" if symbol in ("BTCUSDT", "ETHUSDT") else "candles_1h"
    try:
        if table == "candles_1h":
            rows = conn.execute(
                "SELECT open_time, open, high, low, close, volume FROM candles_1h "
                "WHERE symbol=? ORDER BY open_time DESC LIMIT ?",
                (symbol, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT open_time, close, volume FROM btc_eth_prices "
                "WHERE symbol=? ORDER BY open_time DESC LIMIT ?",
                (symbol, limit)
            ).fetchall()
        return rows
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# API FETCHERS
# ─────────────────────────────────────────────────────────────

async def fetch_fear_greed(client: httpx.AsyncClient) -> Optional[dict]:
    try:
        resp = await client.get(FEAR_GREED_URL, timeout=10)
        data = resp.json()
        entry = data.get("data", [{}])[0]
        return {"value": int(entry.get("value", 50)), "label": entry.get("value_classification", "Neutral")}
    except Exception as e:
        log.warning(f"Fear/Greed fetch failed: {e}")
        return None


async def fetch_top_symbols(client: httpx.AsyncClient) -> List[str]:
    """Return top N USDT symbols matching strategy price filters by 24h quote volume, excluding stablecoins."""
    try:
        resp = await client.get(f"{BINANCE_BASE}/ticker/24hr", timeout=30)
        tickers = resp.json()
        usdt_pairs = []
        for t in tickers:
            sym = t.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            base = sym[:-4]
            if base in STABLECOINS:
                continue
            try:
                price = float(t.get("lastPrice", 0))
                if not (MIN_PRICE <= price <= MAX_PRICE):
                    continue
                usdt_pairs.append(t)
            except (ValueError, TypeError):
                continue
        
        # Sort by quote volume (USDT volume)
        usdt_pairs.sort(key=lambda x: float(x.get("quoteVolume", 0)), reverse=True)
        return [t["symbol"] for t in usdt_pairs[:TOP_N_COINS]]
    except Exception as e:
        log.error(f"fetch_top_symbols failed: {e}")
        return []


async def fetch_24h_snapshot(client: httpx.AsyncClient) -> List[tuple]:
    """Fetch all strategy-matching USDT pair 24h tickers and return rows for DB."""
    try:
        resp = await client.get(f"{BINANCE_BASE}/ticker/24hr", timeout=30)
        tickers = resp.json()
        ts = int(time.time())
        rows = []
        for t in tickers:
            sym = t.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            base = sym[:-4]
            if base in STABLECOINS:
                continue
            try:
                price = float(t.get("lastPrice", 0))
                if not (MIN_PRICE <= price <= MAX_PRICE):
                    continue
                rows.append((
                    sym,
                    ts,
                    price,
                    float(t.get("priceChangePercent", 0)),
                    float(t.get("quoteVolume", 0)),
                    float(t.get("highPrice", 0)),
                    float(t.get("lowPrice", 0)),
                    int(t.get("count", 0)),
                ))
            except (ValueError, TypeError):
                pass
        return rows
    except Exception as e:
        log.error(f"fetch_24h_snapshot failed: {e}")
        return []


async def fetch_candles(client: httpx.AsyncClient, symbol: str, limit: int = 168) -> Optional[list]:
    """Fetch 1h candles for a symbol."""
    try:
        resp = await client.get(
            f"{BINANCE_BASE}/klines",
            params={"symbol": symbol, "interval": "1h", "limit": limit},
            timeout=15
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            log.debug(f"Candles {symbol}: HTTP {resp.status_code}")
            return None
    except Exception as e:
        log.debug(f"Candles fetch failed for {symbol}: {e}")
        return None


# ─────────────────────────────────────────────────────────────
# MAIN COLLECTION LOOP
# ─────────────────────────────────────────────────────────────

_last_fear_greed_fetch = 0.0
_last_candle_fetch: Dict[str, float] = {}  # symbol -> last fetch time
CANDLE_REFETCH_INTERVAL = 3600  # re-fetch full candle history every hour


async def run_collection_cycle():
    """One full collection cycle: fear/greed + BTC/ETH + top coins."""
    global _last_fear_greed_fetch

    start = time.time()
    coins_collected = 0

    async with httpx.AsyncClient(
        headers={"User-Agent": "MatadarCollector/1.0"},
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
    ) as client:

        # ── 1. Fear & Greed (once per hour max) ──────────────────
        if time.time() - _last_fear_greed_fetch > 3600:
            fg = await fetch_fear_greed(client)
            if fg:
                save_fear_greed(fg["value"], fg["label"])
                _last_fear_greed_fetch = time.time()
                log.info(f"Fear/Greed: {fg['value']} ({fg['label']})")

        # ── 2. 24h market snapshot ────────────────────────────────
        log.info("Fetching 24h market snapshot...")
        snapshot_rows = await fetch_24h_snapshot(client)
        if snapshot_rows:
            save_market_snapshot(snapshot_rows)
            log.info(f"Saved {len(snapshot_rows)} ticker snapshots")

        # ── 3. BTC & ETH candles (always) ────────────────────────
        for base_sym in ("BTCUSDT", "ETHUSDT"):
            candles = await fetch_candles(client, base_sym, CANDLE_LIMIT)
            if candles:
                save_candles(base_sym, candles)
            await asyncio.sleep(0.2)  # be gentle with the API

        # ── 4. Get top symbols from snapshot ─────────────────────
        if snapshot_rows:
            sorted_snapshots = sorted(snapshot_rows, key=lambda x: -x[4])  # index 4 is volume_usdt
            top_symbols = [row[0] for row in sorted_snapshots[:TOP_N_COINS]]
        else:
            top_symbols = []

        if not top_symbols:
            top_symbols = await fetch_top_symbols(client)

        # ── 5. Fetch candles for each top coin ────────────────────
        log.info(f"Fetching candles for {len(top_symbols)} coins...")
        batch_size = 10  # process in batches to avoid overwhelming API

        for i in range(0, len(top_symbols), batch_size):
            batch = top_symbols[i:i + batch_size]
            tasks = []
            for sym in batch:
                # Only re-fetch full history if enough time has passed
                last_fetch = _last_candle_fetch.get(sym, 0)
                if time.time() - last_fetch < CANDLE_REFETCH_INTERVAL:
                    # Just fetch last 2 candles (update latest)
                    tasks.append(fetch_candles(client, sym, 2))
                else:
                    tasks.append(fetch_candles(client, sym, CANDLE_LIMIT))

            results = await asyncio.gather(*tasks, return_exceptions=True)

            for sym, result in zip(batch, results):
                if isinstance(result, Exception) or result is None:
                    continue
                save_candles(sym, result)
                _last_candle_fetch[sym] = time.time()
                coins_collected += 1

            await asyncio.sleep(0.5)  # rate limit: 0.5s per batch of 10

        duration = time.time() - start
        log_run(coins_collected, duration)
        log.info(f"✅ Collection cycle done: {coins_collected} coins in {duration:.1f}s")


async def main():
    log.info("=" * 60)
    log.info("Matadar ML Data Collector starting...")
    log.info(f"Database: {DB_PATH.absolute()}")
    log.info(f"Collection interval: {COLLECT_INTERVAL}s ({COLLECT_INTERVAL//60} min)")
    log.info("=" * 60)

    init_db()

    cycle = 0
    while True:
        cycle += 1
        log.info(f"\n─── Cycle #{cycle} @ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ───")
        try:
            await run_collection_cycle()
        except Exception as e:
            log.error(f"Collection cycle failed: {e}", exc_info=True)
            log_run(0, 0, str(e))

        log.info(f"Sleeping {COLLECT_INTERVAL}s until next cycle...")
        await asyncio.sleep(COLLECT_INTERVAL)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Collector stopped by user.")
