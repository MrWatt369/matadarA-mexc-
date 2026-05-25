#!/usr/bin/env python3
"""
Matadar Trading Bot — Pennystock ROI Strategy
Binance Demo Account | Spot Trading
Dashboard: http://localhost:8080
"""

import asyncio
import json
import logging
import os
import pickle
import sqlite3
import time

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from contextlib import asynccontextmanager
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from binance import AsyncClient, BinanceSocketManager
from binance.exceptions import BinanceAPIException
import httpx

# Switch base endpoint URLs to Demo Mode routes
AsyncClient.API_URL = "https://demo-api.binance.com/api"
AsyncClient.API_TESTNET_URL = "https://demo-api.binance.com/api"
BinanceSocketManager.STREAM_URL = "wss://demo-ws-api.binance.com/ws-api/v3"
BinanceSocketManager.STREAM_TESTNET_URL = "wss://demo-ws-api.binance.com/ws-api/v3"


# ─────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────
load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("matadar")

STABLECOINS = {
    "USDT","USDC","DAI","BUSD","TUSD","USDP","FDUSD",
    "USDD","FRAX","LUSD","GUSD","SUSD","EURC","PYUSD","AEUR",
}

# Strategy constants (match strategy.md exactly)
MIN_PRICE        = 0.001
MAX_PRICE        = 1.00
BUY_THRESHOLD    = 0.95     # price ≤ 95% of 7d high
TRAILING_START   = 0.015    # activate trailing at +1.5%
TRAILING_GAP     = 0.002    # sell if drops 0.2% from peak
MIN_PROFIT_FLOOR = 0.013    # min profit during trailing exit = 1.3%
TAKE_PROFIT      = 0.08     # hard take-profit at +8%
SCAN_INTERVAL    = 5        # seconds between full scans
TOP_N_COINS      = 300      # scan top N coins by 24h volume
KLINE_CACHE_TTL  = 3600     # cache 7d high for 1 hour (seconds)
LOTSIZE_CACHE_TTL = 86400   # cache lot size info for 24 hours
SELL_COOLDOWN_SEC = 3600    # don't re-buy a coin within 1 hour of selling it
ML_SCORE_THRESHOLD = float(os.getenv("ML_SCORE_THRESHOLD", "0.0"))  # 0.0 = disabled until model trained
ML_MODEL_PATH = Path("ml_model.pkl")
ML_DB_PATH    = Path("market_data.db")

# ─────────────────────────────────────────────────────────────
# TELEGRAM CONFIG
# ─────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN  = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID    = os.getenv("TELEGRAM_CHAT_ID", "")
APPROVAL_TIMEOUT    = int(os.getenv("APPROVAL_TIMEOUT_SEC", "120"))  # seconds to wait for buy approval
AUTO_APPROVE_BUYS   = os.getenv("AUTO_APPROVE_BUYS", "true").lower() == "true"  # skip Telegram approval

# ─────────────────────────────────────────────────────────────
# DATA CLASSES
# ─────────────────────────────────────────────────────────────
class Position:
    def __init__(self, symbol: str, buy_price: float, qty: float, deployed: float, order_id: str = ""):
        self.symbol = symbol
        self.buy_price = buy_price
        self.qty = qty
        self.deployed_capital = deployed
        self.order_id = order_id
        self.entry_time = datetime.now(timezone.utc).isoformat()
        self.peak_roi: float = 0.0
        self.trailing_active: bool = False
        self.current_price: float = buy_price

    def roi(self) -> float:
        if self.buy_price == 0:
            return 0.0
        return (self.current_price - self.buy_price) / self.buy_price

    def pnl_usd(self) -> float:
        return (self.current_price - self.buy_price) * self.qty

    def current_value(self) -> float:
        return self.current_price * self.qty

    def to_dict(self):
        return {
            "symbol": self.symbol,
            "buy_price": self.buy_price,
            "current_price": self.current_price,
            "qty": self.qty,
            "deployed_capital": self.deployed_capital,
            "current_value": self.current_value(),
            "pnl_pct": self.roi() * 100,
            "pnl_usd": self.pnl_usd(),
            "peak_roi": self.peak_roi * 100,
            "trailing_active": self.trailing_active,
            "entry_time": self.entry_time,
        }

    def serialize(self) -> dict:
        return {
            "symbol": self.symbol,
            "buy_price": self.buy_price,
            "qty": self.qty,
            "deployed_capital": self.deployed_capital,
            "order_id": self.order_id,
            "entry_time": self.entry_time,
            "peak_roi": self.peak_roi,
            "trailing_active": self.trailing_active,
            "current_price": self.current_price,
        }

    @classmethod
    def from_dict(cls, d: dict):
        pos = cls(d["symbol"], d["buy_price"], d["qty"], d["deployed_capital"], d.get("order_id", ""))
        pos.entry_time = d.get("entry_time", pos.entry_time)
        pos.peak_roi = d.get("peak_roi", 0.0)
        pos.trailing_active = d.get("trailing_active", False)
        pos.current_price = d.get("current_price", d["buy_price"])
        return pos


class BotState:
    def __init__(self):
        self.running: bool = False
        self.capital_limit: float = float(os.getenv("CAPITAL_LIMIT", "2000"))
        self.trade_amount: float = float(os.getenv("TRADE_AMOUNT", "100"))
        self.max_trades: int = int(os.getenv("MAX_TRADES", "20"))
        self.scan_count: int = 0
        self.last_scan_time: str = "Never"
        self.errors: List[str] = []

    def log_error(self, msg: str):
        self.errors.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
        if len(self.errors) > 100:
            self.errors = self.errors[-100:]


# ─────────────────────────────────────────────────────────────
# GLOBAL STATE
# ─────────────────────────────────────────────────────────────
state = BotState()
positions: Dict[str, Position] = {}
history: List[dict] = []
portfolio_snapshots: List[dict] = []        # [{time, value}, ...]
kline_cache: Dict[str, Tuple[float, float, float]] = {}  # symbol -> (7d_high, ath, timestamp)
pending_buys: set = set()
lotsize_cache: Dict[str, Tuple[float, float]] = {}  # symbol -> (stepSize, timestamp)
sell_cooldown: Dict[str, float] = {}  # symbol -> timestamp of last sell
pending_approvals: Dict[str, dict] = {}   # approval_id -> {event, approved}
_tg_last_update_id: int = 0
_lock = asyncio.Lock()

# ─────────────────────────────────────────────────────────────
# ML MODEL (optional — loads if ml_model.pkl exists)
# ─────────────────────────────────────────────────────────────
_ml_model = None
_ml_feature_cols: list = []
_ml_model_info: dict = {}

def load_ml_model():
    """Load the trained ML model from disk. Called at startup and can be hot-reloaded."""
    global _ml_model, _ml_feature_cols, _ml_model_info
    if not ML_MODEL_PATH.exists():
        log.info("ML model not found — running without ML filter (train model with trainer.py)")
        return
    try:
        with open(ML_MODEL_PATH, "rb") as f:
            data = pickle.load(f)
        _ml_model = data["model"]
        _ml_feature_cols = data["feature_cols"]
        _ml_model_info = data
        auc = data.get("cv_auc_mean", 0)
        n   = data.get("n_samples", 0)
        log.info(f"✅ ML model loaded: {n} training samples, CV AUC={auc:.3f}")
        log.info(f"   Features: {len(_ml_feature_cols)} | Threshold: {ML_SCORE_THRESHOLD:.2f}")
        if ML_SCORE_THRESHOLD <= 0:
            log.info("   ⚠️  ML_SCORE_THRESHOLD=0 → ML filter DISABLED. Set in .env to activate.")
    except Exception as e:
        log.error(f"ML model load failed: {e} — continuing without ML")
        _ml_model = None


def ml_score_symbol(
    symbol: str,
    price: float,
    hour_of_day: int,
    day_of_week: int,
) -> Optional[float]:
    """
    Compute the ML buy-signal score for a symbol using live data from the collector DB.
    Returns a float 0.0–1.0 (probability of profitable trade), or None if unavailable.
    """
    if _ml_model is None or ML_SCORE_THRESHOLD <= 0:
        return None  # ML disabled — caller should proceed with rule-based logic

    if not ML_DB_PATH.exists():
        return None  # collector hasn't run yet

    try:
        from features import build_features
        conn = sqlite3.connect(ML_DB_PATH)
        now_ms = int(time.time() * 1000)

        # Load hourly candles for this coin
        rows = conn.execute(
            "SELECT close, volume, high, low FROM candles_1h "
            "WHERE symbol=? AND open_time<=? ORDER BY open_time DESC LIMIT 168",
            (symbol, now_ms)
        ).fetchall()
        rows.reverse()
        if len(rows) < 24:
            conn.close()
            return None  # not enough data yet

        closes  = [r[0] for r in rows]
        volumes = [r[1] for r in rows]
        highs   = [r[2] for r in rows]
        lows    = [r[3] for r in rows]

        # BTC
        btc = conn.execute(
            "SELECT close FROM btc_eth_prices WHERE symbol='BTCUSDT' "
            "AND open_time<=? ORDER BY open_time DESC LIMIT 168", (now_ms,)
        ).fetchall()
        btc_closes = [r[0] for r in reversed(btc)]

        # ETH
        eth = conn.execute(
            "SELECT close FROM btc_eth_prices WHERE symbol='ETHUSDT' "
            "AND open_time<=? ORDER BY open_time DESC LIMIT 168", (now_ms,)
        ).fetchall()
        eth_closes = [r[0] for r in reversed(eth)]

        # Fear & Greed
        fg_row = conn.execute(
            "SELECT value FROM fear_greed ORDER BY ts DESC LIMIT 1"
        ).fetchone()
        fear_greed = fg_row[0] if fg_row else None
        conn.close()

        feats = build_features(
            closes_1h=closes,
            volumes_1h=volumes,
            highs_1h=highs,
            lows_1h=lows,
            btc_closes_1h=btc_closes,
            eth_closes_1h=eth_closes,
            fear_greed=fear_greed,
            hour_of_day=hour_of_day,
            day_of_week=day_of_week,
        )

        # Build feature vector in the same column order as training
        import numpy as np
        X = np.array([[feats.get(col) for col in _ml_feature_cols]], dtype=float)
        prob = float(_ml_model.predict_proba(X)[0][1])
        return prob

    except Exception as e:
        log.debug(f"ML score failed for {symbol}: {e}")
        return None

# ─────────────────────────────────────────────────────────────
# DB PATHS (Isolated by API Key)
# ─────────────────────────────────────────────────────────────
import hashlib
api_key = os.getenv("BINANCE_API_KEY") or os.getenv("BYBIT_API_KEY", "")
api_hash = hashlib.md5(api_key.encode()).hexdigest()[:8] if api_key else "default"

POSITIONS_FILE     = Path(f"positions_{api_hash}.json")
HISTORY_FILE       = Path(f"history_{api_hash}.json")
PORTFOLIO_FILE     = Path(f"portfolio_history_{api_hash}.json")

log.info(f"Database files: {POSITIONS_FILE.name}, {HISTORY_FILE.name}, {PORTFOLIO_FILE.name}")


# ─────────────────────────────────────────────────────────────
# BINANCE CLIENT
# ─────────────────────────────────────────────────────────────
binance_client: Optional[AsyncClient] = None

# ─────────────────────────────────────────────────────────────
# PERSISTENCE
# ─────────────────────────────────────────────────────────────
def save_positions():
    try:
        with open(POSITIONS_FILE, "w") as f:
            json.dump({k: v.serialize() for k, v in positions.items()}, f, indent=2)
    except Exception as e:
        log.error(f"Save positions failed: {e}")

def save_history():
    try:
        with open(HISTORY_FILE, "w") as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        log.error(f"Save history failed: {e}")

def save_portfolio():
    try:
        with open(PORTFOLIO_FILE, "w") as f:
            json.dump(portfolio_snapshots[-2880:], f, indent=2)
    except Exception as e:
        log.error(f"Save portfolio failed: {e}")

def load_data():
    global positions, history, portfolio_snapshots
    if POSITIONS_FILE.exists():
        try:
            raw = json.loads(POSITIONS_FILE.read_text())
            positions = {k: Position.from_dict(v) for k, v in raw.items()}
            log.info(f"Loaded {len(positions)} positions from disk")
        except Exception as e:
            log.error(f"Load positions failed: {e}")
    if HISTORY_FILE.exists():
        try:
            history = json.loads(HISTORY_FILE.read_text())
            log.info(f"Loaded {len(history)} history entries")
        except Exception as e:
            log.error(f"Load history failed: {e}")
    if PORTFOLIO_FILE.exists():
        try:
            portfolio_snapshots = json.loads(PORTFOLIO_FILE.read_text())
        except Exception as e:
            log.error(f"Load portfolio history failed: {e}")

# ─────────────────────────────────────────────────────────────
# API HELPERS
# ─────────────────────────────────────────────────────────────
async def get_7d_high_and_ath(symbol: str) -> Tuple[Optional[float], Optional[float]]:
    now = time.time()
    if symbol in kline_cache:
        cached_data = kline_cache[symbol]
        if len(cached_data) == 3:
            cached_high, cached_ath, cached_ts = cached_data
            if now - cached_ts < KLINE_CACHE_TTL:
                return cached_high, cached_ath
    try:
        # Fetch up to 1000 daily candles for long term history (ath proxy)
        candles = await binance_client.get_klines(symbol=symbol, interval=AsyncClient.KLINE_INTERVAL_1DAY, limit=1000)
        if not candles:
            return None, None
        # High is at index 2 of candle list.
        # The 7-day high is the maximum high of the last 7 candles (or all available if < 7).
        seven_day_high = max(float(c[2]) for c in candles[-7:])
        # ATH is the maximum high of all historical candles fetched (up to 1000 days).
        ath = max(float(c[2]) for c in candles)
        kline_cache[symbol] = (seven_day_high, ath, now)
        return seven_day_high, ath
    except Exception as e:
        log.debug(f"7d high and ATH fetch failed for {symbol}: {e}")
        return None, None

_balance_cache: Tuple[float, float] = (0.0, 0.0)  # (balance, timestamp)
BALANCE_CACHE_TTL = 30  # seconds

async def get_balance_usdt() -> float:
    global _balance_cache
    now = time.time()
    cached_bal, cached_ts = _balance_cache
    if now - cached_ts < BALANCE_CACHE_TTL:
        return cached_bal
    try:
        acct = await binance_client.get_account()
        for item in acct.get("balances", []):
            if item.get("asset") == "USDT":
                bal = float(item.get("free", 0.0))
                _balance_cache = (bal, now)
                return bal
    except Exception as e:
        log.debug(f"Balance fetch failed: {e}")
    return cached_bal if cached_bal > 0 else 0.0

async def get_lot_step(symbol: str) -> float:
    """Return the stepSize from LOT_SIZE filter for a spot symbol."""
    now = time.time()
    if symbol in lotsize_cache:
        step, ts = lotsize_cache[symbol]
        if now - ts < LOTSIZE_CACHE_TTL:
            return step
    try:
        info = await binance_client.get_symbol_info(symbol)
        if info:
            for f in info.get("filters", []):
                if f.get("filterType") == "LOT_SIZE":
                    step = float(f.get("stepSize", "0.0001"))
                    lotsize_cache[symbol] = (step, now)
                    return step
    except Exception as e:
        log.debug(f"lot step fetch failed for {symbol}: {e}")
    return 0.0001  # safe fallback


def round_qty(qty: float, step: float) -> float:
    """Floor qty to the nearest valid step size."""
    if step <= 0:
        step = 0.0001
    import math
    decimals = max(0, round(-math.log10(step)))
    floored = math.floor(qty / step) * step
    return round(floored, decimals)


async def get_ticker_price(symbol: str) -> Optional[float]:
    try:
        ticker = await binance_client.get_symbol_ticker(symbol=symbol)
        return float(ticker["price"])
    except Exception as e:
        log.debug(f"Ticker fetch failed for {symbol}: {e}")
    return None


# ─────────────────────────────────────────────────────────────
# TELEGRAM INTEGRATION
# ─────────────────────────────────────────────────────────────
async def telegram_send(text: str, reply_markup: Optional[dict] = None) -> Optional[dict]:
    """Send a message to the configured Telegram chat."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return None
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload: dict = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, json=payload, timeout=10)
            return resp.json()
    except Exception as e:
        log.error(f"Telegram send failed: {e}")
        return None


async def telegram_answer_callback(callback_query_id: str, text: str = ""):
    """Acknowledge a Telegram inline keyboard button press."""
    if not TELEGRAM_BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/answerCallbackQuery"
    try:
        async with httpx.AsyncClient() as client:
            await client.post(url, json={"callback_query_id": callback_query_id, "text": text}, timeout=5)
    except Exception as e:
        log.debug(f"Telegram answerCallbackQuery failed: {e}")


async def telegram_notify_sell(symbol: str, buy_price: float, sell_price: float,
                               pnl_pct: float, pnl_usd: float, reason: str):
    """Send a sell notification to Telegram."""
    emoji = "✅" if pnl_usd >= 0 else "❌"
    text = (
        f"{emoji} <b>SOLD {symbol.replace('USDT', '')} / USDT</b>\n"
        f"📥 Buy:  <code>${buy_price:.6f}</code>\n"
        f"📤 Sell: <code>${sell_price:.6f}</code>\n"
        f"📊 P&L: <b>{pnl_pct:+.2f}%</b> | <b>${pnl_usd:+.2f}</b>\n"
        f"🔔 Exit: <i>{reason}</i>"
    )
    await telegram_send(text)


async def request_buy_approval(symbol: str, price: float, high_7d: float) -> bool:
    """
    Send a Telegram approval request for a buy order.
    Returns True if approved (or if Telegram is not configured).
    Auto-rejects after APPROVAL_TIMEOUT seconds.
    """
    if AUTO_APPROVE_BUYS:
        return True  # auto-approve — set AUTO_APPROVE_BUYS=false in .env to re-enable Telegram approval
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return True  # auto-approve when Telegram not configured

    approval_id = f"buy_{symbol}_{int(time.time())}"
    event = asyncio.Event()
    pending_approvals[approval_id] = {"event": event, "approved": False}

    dip_pct = (1.0 - price / high_7d) * 100 if high_7d > 0 else 0
    text = (
        f"🛒 <b>BUY REQUEST: {symbol.replace('USDT', '')} / USDT</b>\n"
        f"💵 Price:   <code>${price:.6f}</code>\n"
        f"📈 7d High: <code>${high_7d:.6f}</code>\n"
        f"📉 Dip:     <b>{dip_pct:.1f}%</b> below 7d high\n"
        f"💸 Amount:  <b>${state.trade_amount}</b>\n\n"
        f"⏳ Auto-reject in <b>{APPROVAL_TIMEOUT}s</b> if no response."
    )
    markup = {
        "inline_keyboard": [[
            {"text": "✅ APPROVE", "callback_data": f"approve:{approval_id}"},
            {"text": "❌ REJECT",  "callback_data": f"reject:{approval_id}"},
        ]]
    }

    resp = await telegram_send(text, reply_markup=markup)
    if not resp or not resp.get("ok"):
        log.warning(f"Telegram send failed for {symbol} buy approval — auto-approving")
        pending_approvals.pop(approval_id, None)
        return True

    log.info(f"⏳ Waiting for Telegram approval for {symbol} (timeout={APPROVAL_TIMEOUT}s)...")
    try:
        await asyncio.wait_for(event.wait(), timeout=float(APPROVAL_TIMEOUT))
        approved = pending_approvals[approval_id]["approved"]
        log.info(f"Telegram approval for {symbol}: {'APPROVED ✅' if approved else 'REJECTED ❌'}")
        return approved
    except asyncio.TimeoutError:
        log.info(f"Buy approval TIMED OUT for {symbol} — auto-rejecting")
        await telegram_send(f"⏳ <b>TIMEOUT</b>: Buy request for <b>{symbol}</b> expired — auto-rejected.")
        return False
    finally:
        pending_approvals.pop(approval_id, None)


async def telegram_poll_loop():
    """
    Background loop: long-polls Telegram for callback_query updates
    (inline keyboard presses) and resolves pending buy approvals.
    """
    global _tg_last_update_id
    if not TELEGRAM_BOT_TOKEN:
        log.info("Telegram not configured (TELEGRAM_BOT_TOKEN missing) — notifications disabled")
        return
    log.info("Telegram polling loop started")
    await telegram_send("🤖 <b>Matadar Bot started!</b>\nWaiting for market opportunities...")
    while True:
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
            params = {
                "offset": _tg_last_update_id + 1,
                "timeout": 10,
                "allowed_updates": ["callback_query"],
            }
            async with httpx.AsyncClient() as client:
                resp = await client.get(url, params=params, timeout=20)
                data = resp.json()

            if data.get("ok"):
                for update in data.get("result", []):
                    _tg_last_update_id = update["update_id"]
                    cb = update.get("callback_query")
                    if not cb:
                        continue
                    cb_data = cb.get("data", "")
                    cb_id   = cb["id"]
                    if ":" not in cb_data:
                        await telegram_answer_callback(cb_id, "⚠️ Unknown action.")
                        continue
                    action, approval_id = cb_data.split(":", 1)
                    if action not in ("approve", "reject"):
                        await telegram_answer_callback(cb_id, "⚠️ Unknown action.")
                        continue
                    info = pending_approvals.get(approval_id)
                    if info is None:
                        await telegram_answer_callback(cb_id, "⏳ This request has already expired.")
                        continue
                    info["approved"] = (action == "approve")
                    info["event"].set()
                    ack = "✅ Approved! Placing buy order..." if action == "approve" else "❌ Rejected. Skipping."
                    await telegram_answer_callback(cb_id, ack)
        except asyncio.CancelledError:
            break
        except Exception as e:
            log.debug(f"Telegram poll error: {e}")
            await asyncio.sleep(5)


# ─────────────────────────────────────────────────────────────
# TRADING LOGIC
# ─────────────────────────────────────────────────────────────
async def get_real_spot_balances() -> Dict[str, float]:
    """Return {coin: free_qty} for all non-zero spot balances."""
    try:
        acct = await binance_client.get_account()
        balances = {}
        for item in acct.get("balances", []):
            qty = float(item.get("free", 0.0))
            if qty > 0.0:
                balances[item["asset"]] = qty
        return balances
    except Exception as e:
        log.debug(f"get_real_spot_balances failed: {e}")
    return {}


_last_sync_time = 0.0

async def sync_positions_from_wallet():
    """
    Sync positions in memory/disk with the actual Binance wallet balances.
    If a coin is in the wallet but not in positions, import it.
    If a coin is in positions but not in the wallet, remove it.
    If the qty changed, update it.
    """
    global positions, _last_sync_time
    _last_sync_time = time.time()
    real_balances = await get_real_spot_balances()
    if not real_balances:
        log.warning("Sync positions skipped: wallet balance API returned empty (likely auth/timestamp error)")
        return

    # Fetch all tickers to filter out dust balances (< 2.0 USDT value)
    price_map = {}
    try:
        tickers = await binance_client.get_all_tickers()
        for t in tickers:
            sym = t.get("symbol", "")
            try:
                price_map[sym] = float(t["price"])
            except (ValueError, KeyError):
                pass
    except Exception as e:
        log.debug(f"Sync: failed to fetch tickers for dust filter: {e}")

    ignored_coins = STABLECOINS.union({"BTC", "ETH"})
    filtered_balances = {}
    for coin, qty in real_balances.items():
        if coin in ignored_coins:
            filtered_balances[coin] = qty
            continue
        symbol = f"{coin}USDT"
        price = price_map.get(symbol)
        if not price:
            if symbol in positions:
                price = positions[symbol].current_price
            else:
                price = await get_ticker_price(symbol)
        
        if price:
            val = qty * price
            if val < 2.0:
                log.info(f"Sync: ignoring dust balance for {coin} ({qty:.6f} @ ${price:.6f} = ${val:.4f} < $2.00)")
                continue
        filtered_balances[coin] = qty
    real_balances = filtered_balances

    # 1. Reconcile existing positions
    to_remove = []
    async with _lock:
        for symbol, pos in list(positions.items()):
            base = symbol.replace("USDT", "")
            real_qty = real_balances.get(base, 0.0)
            if real_qty < pos.qty * 0.05:  # less than 5% of expected quantity -> sold/gone/dust
                to_remove.append(symbol)
                log.info(f"Sync: removing {symbol} — real balance={real_qty:.6f}, recorded={pos.qty:.6f}")
            else:
                if abs(pos.qty - real_qty) / pos.qty > 0.01: # update if difference is > 1%
                    log.info(f"Sync: updating qty of {symbol} from {pos.qty:.6f} to {real_qty:.6f}")
                    pos.qty = real_qty
        
        for symbol in to_remove:
            positions.pop(symbol, None)

        # 2. Import new positions
        for coin, qty in real_balances.items():
            if coin in ignored_coins:
                continue
            symbol = f"{coin}USDT"
            if symbol in positions:
                continue
            
            # This is a new coin! Fetch current price and trade history to discover buy_price
            current_price = price_map.get(symbol)
            if not current_price:
                current_price = await get_ticker_price(symbol)
            if not current_price:
                continue
            
            buy_price = current_price
            order_id = ""
            
            try:
                trades = await binance_client.get_my_trades(symbol=symbol, limit=10)
                for t in reversed(trades):
                    if t.get("isBuyer"):
                        avg = float(t.get("price", 0))
                        if avg > 0:
                            buy_price = avg
                            order_id = str(t.get("orderId", ""))
                            log.info(f"Sync: Found buy history for {symbol}: ${buy_price:.6f}")
                            break
            except Exception as e:
                log.debug(f"Failed to fetch trade history for {symbol}: {e}")

            deployed = buy_price * qty
            positions[symbol] = Position(
                symbol=symbol,
                buy_price=buy_price,
                qty=qty,
                deployed=deployed,
                order_id=order_id,
            )
            positions[symbol].current_price = current_price
            log.info(f"Sync: Imported position {symbol} — qty={qty:.4f}, buy_price=${buy_price:.6f}")

        if to_remove or real_balances:
            save_positions()


async def get_order_with_retry(symbol: str, order_id: int) -> Optional[dict]:
    """Query Binance order with retries for replication lag."""
    for attempt in range(5):
        try:
            o = await binance_client.get_order(symbol=symbol, orderId=order_id)
            if o:
                if o.get("status") == "FILLED" or float(o.get("executedQty", 0)) > 0:
                    return o
        except Exception as e:
            log.debug(f"Order fetch attempt {attempt+1} failed: {e}")
        await asyncio.sleep(1.0 + attempt * 0.5)
    return None


async def execute_buy(symbol: str, price: float, high_7d: float = 0.0):
    """Place a market buy order for TRADE_AMOUNT USDT of symbol."""
    if symbol in pending_buys:
        return
    pending_buys.add(symbol)
    try:
        # ── Telegram approval ──────────────────────────────────────
        approved = await request_buy_approval(symbol, price, high_7d if high_7d > 0 else price)
        if not approved:
            log.info(f"⛔ BUY {symbol} rejected via Telegram — skipping")
            return
        # ──────────────────────────────────────────────────────────
        log.info(f"BUY {symbol} @ {price:.6f} | ${state.trade_amount} USDT")
        resp = await binance_client.create_order(
            symbol=symbol,
            side=AsyncClient.SIDE_BUY,
            type=AsyncClient.ORDER_TYPE_MARKET,
            quoteOrderQty=state.trade_amount,
        )
        order_id = resp.get("orderId", "")
        if not order_id:
            log.error(f"BUY {symbol} failed: {resp}")
            return

        # Fetch filled quantities and prices
        filled_qty = float(resp.get("executedQty", 0))
        cummulative_quote_qty = float(resp.get("cummulativeQuoteQty", 0))
        avg_price = cummulative_quote_qty / filled_qty if filled_qty > 0 else price

        if filled_qty <= 0 or resp.get("status") != "FILLED":
            o = await get_order_with_retry(symbol, order_id)
            if o:
                filled_qty = float(o.get("executedQty", 0))
                cummulative_quote_qty = float(o.get("cummulativeQuoteQty", 0))
                avg_price = cummulative_quote_qty / filled_qty if filled_qty > 0 else price
            else:
                log.error(f"Order {order_id} not found in history after retries")
                return

        if filled_qty <= 0:
            log.warning(f"BUY {symbol}: zero fill qty")
            return

        async with _lock:
            positions[symbol] = Position(
                symbol=symbol,
                buy_price=avg_price,
                qty=filled_qty,
                deployed=state.trade_amount,
                order_id=str(order_id),
            )
            save_positions()

        log.info(f"✅ BOUGHT {symbol}: {filled_qty:.4f} @ {avg_price:.6f}")

    except Exception as e:
        log.error(f"BUY {symbol} exception: {e}")
        state.log_error(f"BUY {symbol}: {e}")
    finally:
        pending_buys.discard(symbol)


async def execute_sell(symbol: str, reason: str) -> bool:
    """Place a market sell order for all qty of symbol. Returns True on success."""
    async with _lock:
        pos = positions.get(symbol)
        if pos is None:
            return False
        # Remove immediately to prevent double-sell
        del positions[symbol]

    try:
        # Round qty to valid lot step size to avoid errors
        step = await get_lot_step(symbol)
        sell_qty = round_qty(pos.qty, step)
        if sell_qty <= 0:
            log.error(f"SELL {symbol}: rounded qty is 0 (step={step}, raw={pos.qty})")
            # Restore position — we can't sell zero qty
            async with _lock:
                positions[symbol] = pos
            state.log_error(f"SELL {symbol}: qty rounded to 0 (step={step}, raw={pos.qty})")
            return False

        log.info(f"SELL {symbol} reason={reason} qty={sell_qty} (step={step})")
        resp = await binance_client.create_order(
            symbol=symbol,
            side=AsyncClient.SIDE_SELL,
            type=AsyncClient.ORDER_TYPE_MARKET,
            quantity=sell_qty,
        )
        order_id = resp.get("orderId", "")
        if not order_id:
            log.error(f"SELL {symbol} FAILED | full resp: {resp}")
            state.log_error(f"SELL {symbol}: order creation failed")
            async with _lock:
                positions[symbol] = pos
            return False

        filled_qty = float(resp.get("executedQty", 0))
        cummulative_quote_qty = float(resp.get("cummulativeQuoteQty", 0))
        sell_price = cummulative_quote_qty / filled_qty if filled_qty > 0 else pos.current_price

        if filled_qty <= 0 or resp.get("status") != "FILLED":
            o = await get_order_with_retry(symbol, order_id)
            if o:
                filled_qty = float(o.get("executedQty", 0))
                cummulative_quote_qty = float(o.get("cummulativeQuoteQty", 0))
                sell_price = cummulative_quote_qty / filled_qty if filled_qty > 0 else pos.current_price

        pnl_pct = (sell_price - pos.buy_price) / pos.buy_price * 100
        pnl_usd  = (sell_price - pos.buy_price) * pos.qty

        trade_record = {
            "symbol":           symbol,
            "buy_price":        pos.buy_price,
            "sell_price":       sell_price,
            "qty":              pos.qty,
            "deployed_capital": pos.deployed_capital,
            "pnl_pct":          pnl_pct,
            "pnl_usd":          pnl_usd,
            "peak_roi":         pos.peak_roi * 100,
            "buy_time":         pos.entry_time,
            "sell_time":        datetime.now(timezone.utc).isoformat(),
            "exit_reason":      reason,
        }
        history.append(trade_record)
        save_history()
        save_positions()
        # Record cooldown so scan_markets() won't re-buy immediately
        sell_cooldown[symbol] = time.time()
        log.info(f"✅ SOLD {symbol}: {pnl_pct:+.2f}% | ${pnl_usd:+.2f} | {reason}")
        # Send Telegram sell notification (non-blocking)
        asyncio.create_task(telegram_notify_sell(
            symbol, pos.buy_price, sell_price, pnl_pct, pnl_usd, reason
        ))
        return True

    except Exception as e:
        log.error(f"SELL {symbol} exception: {e}")
        state.log_error(f"SELL {symbol}: {e}")
        # Restore position on error
        async with _lock:
            positions[symbol] = pos
        return False


async def batch_update_prices():
    """Fetch ALL spot tickers in one API call and update every open position."""
    if not positions:
        return
    try:
        tickers = await binance_client.get_all_tickers()
        price_map = {t["symbol"]: float(t["price"]) for t in tickers if "price" in t}
        for symbol in list(positions.keys()):
            pos = positions.get(symbol)
            if pos is None:
                continue
            if symbol in price_map:
                pos.current_price = price_map[symbol]
    except Exception as e:
        log.error(f"Batch price update failed: {e}")


async def monitor_positions():
    """Check all open positions for exit conditions — called on a FAST loop."""
    if not positions:
        return
    # Batch-fetch all prices in one call
    await batch_update_prices()

    for symbol in list(positions.keys()):
        pos = positions.get(symbol)
        if pos is None:
            continue
        try:
            roi = pos.roi()

            # Track peak ROI
            if roi > pos.peak_roi:
                old_peak = pos.peak_roi
                pos.peak_roi = roi
                if pos.trailing_active:
                    log.info(f"📈 {symbol} new peak ROI: {roi*100:.2f}% (was {old_peak*100:.2f}%)")

            # Hard take-profit
            if roi >= TAKE_PROFIT:
                await execute_sell(symbol, "TAKE_PROFIT_8%")
                continue

            # Trailing stop activation
            if roi >= TRAILING_START:
                if not pos.trailing_active:
                    log.info(f"🔔 {symbol} trailing ACTIVATED at ROI={roi*100:.2f}%")
                pos.trailing_active = True

            # Trailing stop exit check
            if pos.trailing_active:
                drop = pos.peak_roi - roi
                if drop >= TRAILING_GAP and roi >= MIN_PROFIT_FLOOR:
                    log.info(f"🔻 {symbol} trailing SELL: peak={pos.peak_roi*100:.2f}% now={roi*100:.2f}% drop={drop*100:.2f}%")
                    await execute_sell(symbol, "TRAILING_STOP")

        except Exception as e:
            log.debug(f"Monitor {symbol} error: {e}")


async def scan_markets():
    """Scan for new buy opportunities."""
    if not state.running:
        return
    try:
        # Check actual USDT balance first
        actual_usdt = await get_balance_usdt()
        if actual_usdt < state.trade_amount:
            log.debug(f"Scan skipped: insufficient USDT balance on Binance (${actual_usdt:.2f} < ${state.trade_amount:.2f})")
            return

        deployed = sum(p.deployed_capital for p in positions.values())
        available = state.capital_limit - deployed

        if available < state.trade_amount:
            return
        if len(positions) >= state.max_trades:
            return

        tickers = await binance_client.get_ticker()

        candidates = []
        for t in tickers:
            sym = t.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            base = sym[:-4]
            if base in STABLECOINS:
                continue
            try:
                price = float(t.get("lastPrice", 0))
                vol = float(t.get("quoteVolume", 0))  # quoteVolume is equivalent to 24h turnover in USDT
            except (ValueError, TypeError):
                continue
            if MIN_PRICE <= price <= MAX_PRICE and vol > 0:
                candidates.append((sym, price, vol))

        candidates.sort(key=lambda x: -x[2])
        candidates = candidates[:TOP_N_COINS]

        # Purge expired cooldowns
        now_cd = time.time()
        expired = [s for s, t in sell_cooldown.items() if now_cd - t >= SELL_COOLDOWN_SEC]
        for s in expired:
            del sell_cooldown[s]

        for sym, price, _ in candidates:
            if sym in positions or sym in pending_buys:
                continue
            # Skip coins that were recently sold
            if sym in sell_cooldown:
                continue
            deployed = sum(p.deployed_capital for p in positions.values())
            if state.capital_limit - deployed < state.trade_amount:
                break
            if len(positions) >= state.max_trades:
                break

            high_7d, ath = await get_7d_high_and_ath(sym)
            if not high_7d or not ath or high_7d <= 0:
                continue

            # Skip if this week's peak is the All-Time High (highest it has ever reached)
            if high_7d >= ath:
                log.debug(f"Scan: skipping {sym} — weekly peak (${high_7d:.6f}) is the All-Time High (${ath:.6f})")
                continue

            if price <= high_7d * BUY_THRESHOLD:
                # ── ML gate (optional) ────────────────────────────────
                if _ml_model is not None and ML_SCORE_THRESHOLD > 0:
                    now_dt   = datetime.now(timezone.utc)
                    ml_prob  = ml_score_symbol(
                        sym, price, now_dt.hour, now_dt.weekday()
                    )
                    if ml_prob is not None:
                        if ml_prob < ML_SCORE_THRESHOLD:
                            log.debug(
                                f"🤖 ML skipped {sym}: score={ml_prob:.2f} < {ML_SCORE_THRESHOLD:.2f}"
                            )
                            continue
                        else:
                            log.info(
                                f"🤖 ML approved {sym}: score={ml_prob:.2f} ✅"
                            )
                # ─────────────────────────────────────────────────────
                await execute_buy(sym, price, high_7d)

        state.scan_count += 1
        state.last_scan_time = datetime.now().strftime("%H:%M:%S")

    except Exception as e:
        log.error(f"Scan error: {e}")
        state.log_error(f"Scan: {e}")


async def snapshot_portfolio():
    """Save a portfolio value snapshot every minute."""
    total = sum(p.current_value() for p in positions.values())
    # Add USDT balance approximation
    portfolio_snapshots.append({
        "time": datetime.now(timezone.utc).isoformat(),
        "value": total,
        "positions": len(positions),
    })
    save_portfolio()


# ─────────────────────────────────────────────────────────────
# BACKGROUND TASKS
# ─────────────────────────────────────────────────────────────
async def monitor_loop():
    """Fast loop — checks positions every 1 second for trailing stop exits."""
    log.info("Monitor loop started (1s interval)")
    while True:
        try:
            if state.running:
                await monitor_positions()
        except Exception as e:
            log.error(f"Monitor loop error: {e}")
        await asyncio.sleep(1)


async def trading_loop():
    """Slower loop — scans for new buys & snapshots."""
    log.info("Trading loop started")
    snapshot_tick = 0
    sync_tick = 0
    while True:
        try:
            if state.running:
                await scan_markets()
                snapshot_tick += 1
                if snapshot_tick >= 12:   # every ~60s
                    await snapshot_portfolio()
                    snapshot_tick = 0
            
            # Sync positions from Binance wallet every 15s (3 ticks * 5s)
            # We do this whether bot is running or not to keep dashboard up to date
            sync_tick += 1
            if sync_tick >= 3:
                await sync_positions_from_wallet()
                sync_tick = 0
        except Exception as e:
            log.error(f"Loop error: {e}")
        await asyncio.sleep(SCAN_INTERVAL)


# ─────────────────────────────────────────────────────────────
# LIFESPAN
# ─────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    global binance_client
    api_key = os.getenv("BINANCE_API_KEY") or os.getenv("BYBIT_API_KEY", "")
    api_secret = os.getenv("BINANCE_API_SECRET") or os.getenv("BYBIT_API_SECRET", "")
    binance_client = await AsyncClient.create(
        api_key=api_key,
        api_secret=api_secret,
        testnet=True
    )
    load_data()
    load_ml_model()  # Load ML model if available (non-blocking, degrades gracefully)
    # Sync positions from real account balances on startup
    try:
        await sync_positions_from_wallet()
    except Exception as e:
        log.error(f"Startup sync error: {e}")
    asyncio.create_task(monitor_loop())
    asyncio.create_task(trading_loop())
    asyncio.create_task(telegram_poll_loop())
    log.info("Matadar Bot ready → http://localhost:8080")
    yield
    # Shutdown
    if binance_client:
        await binance_client.close_connection()

# ─────────────────────────────────────────────────────────────
# FASTAPI APP
# ─────────────────────────────────────────────────────────────
app = FastAPI(title="Matadar Bot", docs_url=None, redoc_url=None, lifespan=lifespan)

DASHBOARD_FILE = Path("dashboard.html")

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    if DASHBOARD_FILE.exists():
        return HTMLResponse(DASHBOARD_FILE.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>dashboard.html not found</h1>", status_code=404)


@app.get("/api/status")
async def api_status():
    global _last_sync_time
    # Trigger sync from status check if more than 10 seconds since last sync
    if time.time() - _last_sync_time > 10:
        try:
            await sync_positions_from_wallet()
        except Exception as e:
            log.error(f"Status poll sync failed: {e}")

    deployed = sum(p.deployed_capital for p in positions.values())
    total_pnl = sum(t["pnl_usd"] for t in history)
    current_pnl = sum(p.pnl_usd() for p in positions.values())
    balance = 0.0
    try:
        balance = await get_balance_usdt()
    except Exception:
        pass
    return {
        "running":          state.running,
        "capital_limit":    state.capital_limit,
        "trade_amount":     state.trade_amount,
        "max_trades":       state.max_trades,
        "deployed_capital": deployed,
        "available_budget": state.capital_limit - deployed,
        "wallet_balance":   balance,
        "open_positions":   len(positions),
        "completed_trades": len(history),
        "realized_pnl_usd": total_pnl,
        "unrealized_pnl":   current_pnl,
        "scan_count":       state.scan_count,
        "last_scan":        state.last_scan_time,
        "errors":           state.errors[-10:],
    }


@app.get("/api/positions")
async def api_positions():
    return [p.to_dict() for p in positions.values()]


@app.get("/api/history")
async def api_history():
    return list(reversed(history))


@app.get("/api/portfolio-history")
async def api_portfolio_history():
    return portfolio_snapshots[-500:]


@app.get("/api/chart/{symbol}")
async def api_chart(symbol: str):
    """Return last 200 1-minute candles for a symbol."""
    try:
        # Fetch 1m klines from Binance. Note that they are naturally returned in oldest-to-newest order, so no reversing is needed.
        candles = await binance_client.get_klines(symbol=symbol, interval=AsyncClient.KLINE_INTERVAL_1MINUTE, limit=200)
        result = []
        for c in candles:
            result.append({"time": int(c[0]), "open": float(c[1]), "high": float(c[2]),
                           "low": float(c[3]), "close": float(c[4]), "volume": float(c[5])})
        # Mark buy point if in positions
        pos = positions.get(symbol)
        return {"candles": result, "buy_price": pos.buy_price if pos else None}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/sell/{symbol}")
async def api_sell(symbol: str):
    if symbol not in positions:
        raise HTTPException(status_code=404, detail=f"{symbol} not in open positions")
    success = await execute_sell(symbol, "MANUAL")
    if not success:
        raise HTTPException(status_code=500, detail=f"Sell {symbol} failed — check error log")
    return {"ok": True, "symbol": symbol}


@app.post("/api/sell-all")
async def api_sell_all():
    syms = list(positions.keys())
    sold = []
    failed = []
    for sym in syms:
        ok = await execute_sell(sym, "MANUAL_SELL_ALL")
        (sold if ok else failed).append(sym)
    return {"ok": len(failed) == 0, "sold": sold, "failed": failed}


class BotToggle(BaseModel):
    running: bool

@app.post("/api/bot/toggle")
async def api_toggle(body: BotToggle):
    state.running = body.running
    log.info(f"Bot {'STARTED' if state.running else 'STOPPED'}")
    return {"running": state.running}


class Settings(BaseModel):
    capital_limit: Optional[float] = None
    trade_amount:  Optional[float] = None
    max_trades:    Optional[int]   = None

@app.post("/api/settings")
async def api_settings(body: Settings):
    if body.capital_limit is not None and body.capital_limit > 0:
        state.capital_limit = body.capital_limit
    if body.trade_amount is not None and body.trade_amount > 0:
        state.trade_amount = body.trade_amount
    if body.max_trades is not None and body.max_trades > 0:
        state.max_trades = body.max_trades
    return {
        "capital_limit": state.capital_limit,
        "trade_amount": state.trade_amount,
        "max_trades": state.max_trades,
    }


if __name__ == "__main__":
    uvicorn.run("bot:app", host="0.0.0.0", port=8080, reload=False)
