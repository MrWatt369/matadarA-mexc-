"""
features.py — Shared Technical Indicator & Feature Engineering Library
Used by collector.py (to compute live features) and trainer.py (to build the training dataset).
All functions accept plain Python lists or numpy arrays and return floats.
No pandas dependency required here — keeps it fast for real-time use.
"""

import math
import statistics
from typing import List, Optional, Tuple


# ─────────────────────────────────────────────────────────────
# MOVING AVERAGES
# ─────────────────────────────────────────────────────────────

def sma(prices: List[float], period: int) -> Optional[float]:
    """Simple Moving Average."""
    if len(prices) < period:
        return None
    window = prices[-period:]
    return sum(window) / period


def ema(prices: List[float], period: int) -> Optional[float]:
    """Exponential Moving Average (using standard smoothing factor)."""
    if len(prices) < period:
        return None
    k = 2.0 / (period + 1)
    result = prices[0]
    for p in prices[1:]:
        result = p * k + result * (1 - k)
    return result


# ─────────────────────────────────────────────────────────────
# RSI
# ─────────────────────────────────────────────────────────────

def rsi(prices: List[float], period: int = 14) -> Optional[float]:
    """
    Relative Strength Index (0–100).
    < 30 = oversold (potential buy), > 70 = overbought (potential sell).
    """
    if len(prices) < period + 1:
        return None
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [d if d > 0 else 0.0 for d in deltas]
    losses = [-d if d < 0 else 0.0 for d in deltas]

    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1 + rs))


# ─────────────────────────────────────────────────────────────
# MACD
# ─────────────────────────────────────────────────────────────

def macd(prices: List[float],
         fast: int = 12,
         slow: int = 26,
         signal: int = 9) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Returns (macd_line, signal_line, histogram).
    macd_line > 0 → bullish momentum.
    histogram > 0 and growing → strong buy signal.
    """
    if len(prices) < slow + signal:
        return None, None, None
    fast_ema = ema(prices, fast)
    slow_ema = ema(prices, slow)
    if fast_ema is None or slow_ema is None:
        return None, None, None
    macd_line = fast_ema - slow_ema

    # Build a series of MACD values to compute the signal line
    macd_series = []
    for i in range(len(prices) - slow, len(prices) + 1):
        sub = prices[:slow + (i - (len(prices) - slow))]
        fe = ema(sub, fast)
        se = ema(sub, slow)
        if fe is not None and se is not None:
            macd_series.append(fe - se)

    signal_line = ema(macd_series, signal) if len(macd_series) >= signal else None
    histogram = (macd_line - signal_line) if signal_line is not None else None
    return macd_line, signal_line, histogram


# ─────────────────────────────────────────────────────────────
# BOLLINGER BANDS
# ─────────────────────────────────────────────────────────────

def bollinger_bands(prices: List[float],
                    period: int = 20,
                    std_dev: float = 2.0) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Returns (upper_band, middle_band, lower_band).
    Price near lower band → potential buy (oversold).
    %B = (price - lower) / (upper - lower)  →  0=at lower, 1=at upper.
    """
    if len(prices) < period:
        return None, None, None
    window = prices[-period:]
    mid = sum(window) / period
    variance = sum((p - mid) ** 2 for p in window) / period
    std = math.sqrt(variance)
    return mid + std_dev * std, mid, mid - std_dev * std


def bollinger_pct_b(prices: List[float], period: int = 20, std_dev: float = 2.0) -> Optional[float]:
    """
    %B indicator: where is current price within the Bollinger Bands?
    0.0 = at lower band, 0.5 = at middle, 1.0 = at upper band.
    Negative = below lower band (extreme oversold).
    """
    upper, mid, lower = bollinger_bands(prices, period, std_dev)
    if upper is None or upper == lower:
        return None
    return (prices[-1] - lower) / (upper - lower)


# ─────────────────────────────────────────────────────────────
# VOLATILITY
# ─────────────────────────────────────────────────────────────

def volatility(prices: List[float], period: int = 12) -> Optional[float]:
    """
    Standard deviation of percentage returns over the last N periods.
    Higher = more volatile (both good and bad for trading).
    """
    if len(prices) < period + 1:
        return None
    window = prices[-(period + 1):]
    returns = [(window[i] - window[i - 1]) / window[i - 1] * 100
               for i in range(1, len(window))
               if window[i - 1] != 0]
    if len(returns) < 2:
        return None
    return statistics.stdev(returns)


def atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> Optional[float]:
    """Average True Range — measures market volatility in price units."""
    if len(highs) < period + 1:
        return None
    trs = []
    for i in range(1, len(highs)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )
        trs.append(tr)
    if len(trs) < period:
        return None
    return sum(trs[-period:]) / period


# ─────────────────────────────────────────────────────────────
# PRICE-PATTERN FEATURES
# ─────────────────────────────────────────────────────────────

def consecutive_red_candles(closes: List[float]) -> int:
    """Count how many consecutive candles closed lower than the previous."""
    count = 0
    for i in range(len(closes) - 1, 0, -1):
        if closes[i] < closes[i - 1]:
            count += 1
        else:
            break
    return count


def consecutive_green_candles(closes: List[float]) -> int:
    """Count how many consecutive candles closed higher than the previous."""
    count = 0
    for i in range(len(closes) - 1, 0, -1):
        if closes[i] > closes[i - 1]:
            count += 1
        else:
            break
    return count


def max_drawdown_pct(prices: List[float]) -> float:
    """
    Maximum drawdown from peak to trough over the given prices (as %).
    Useful for measuring how badly a coin crashed recently.
    """
    if not prices:
        return 0.0
    peak = prices[0]
    max_dd = 0.0
    for p in prices:
        if p > peak:
            peak = p
        dd = (peak - p) / peak * 100 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    return max_dd


def pct_from_high(current: float, prices: List[float]) -> Optional[float]:
    """How far (%) is the current price below the period's high?"""
    if not prices:
        return None
    high = max(prices)
    if high == 0:
        return None
    return (current - high) / high * 100


def pct_from_low(current: float, prices: List[float]) -> Optional[float]:
    """How far (%) is the current price above the period's low?"""
    if not prices:
        return None
    low = min(prices)
    if low == 0:
        return None
    return (current - low) / low * 100


def hours_since_last_pump(closes: List[float], threshold_pct: float = 5.0) -> int:
    """
    How many candles ago was the last 'pump' (a candle that rose >= threshold_pct)?
    Returns len(closes) if no pump found.
    """
    for i in range(len(closes) - 1, 0, -1):
        change = (closes[i] - closes[i - 1]) / closes[i - 1] * 100
        if change >= threshold_pct:
            return len(closes) - 1 - i
    return len(closes)


def volume_spike_ratio(current_volume: float, volumes: List[float]) -> Optional[float]:
    """
    Ratio of current volume to the average volume over the period.
    > 2.0 = volume spike (unusual activity).
    """
    if not volumes or len(volumes) == 0:
        return None
    avg = sum(volumes) / len(volumes)
    if avg == 0:
        return None
    return current_volume / avg


# ─────────────────────────────────────────────────────────────
# CORRELATION
# ─────────────────────────────────────────────────────────────

def pearson_correlation(xs: List[float], ys: List[float]) -> Optional[float]:
    """
    Pearson correlation coefficient between two price series.
    1.0 = perfect positive correlation, -1.0 = perfect inverse, 0 = no correlation.
    """
    n = min(len(xs), len(ys))
    if n < 5:
        return None
    xs = xs[-n:]
    ys = ys[-n:]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((xs[i] - mean_x) * (ys[i] - mean_y) for i in range(n))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return num / (den_x * den_y)


# ─────────────────────────────────────────────────────────────
# FEATURE ASSEMBLER — builds the full feature dict for one coin snapshot
# ─────────────────────────────────────────────────────────────

def build_features(
    closes_1h: List[float],         # last 168 hourly closes (7 days)
    volumes_1h: List[float],        # last 168 hourly volumes
    highs_1h: List[float],          # last 168 hourly highs
    lows_1h: List[float],           # last 168 hourly lows
    btc_closes_1h: List[float],     # BTC closes for same period
    eth_closes_1h: List[float],     # ETH closes for same period
    fear_greed: Optional[int],      # 0–100 fear/greed score
    hour_of_day: int,               # 0–23
    day_of_week: int,               # 0=Monday, 6=Sunday
) -> dict:
    """
    Assembles all ML features for a single coin at a single point in time.
    Returns a flat dict ready to be used as a model input row.
    Missing values are filled with None (handled by LightGBM natively).
    """
    c = closes_1h
    v = volumes_1h
    h = highs_1h
    lo = lows_1h
    current = c[-1] if c else 0.0

    features = {}

    # ── Time features ──────────────────────────────────────────
    features["hour_of_day"] = hour_of_day
    features["day_of_week"] = day_of_week
    features["is_weekend"] = int(day_of_week >= 5)

    # ── Momentum / trend ────────────────────────────────────────
    features["rsi_14"] = rsi(c, 14)
    features["rsi_7"]  = rsi(c, 7)

    macd_line, sig_line, hist = macd(c)
    features["macd_line"]      = macd_line
    features["macd_signal"]    = sig_line
    features["macd_histogram"] = hist

    features["sma_7_pct_diff"]  = ((current - sma(c, 7)) / sma(c, 7) * 100) if sma(c, 7) else None
    features["sma_24_pct_diff"] = ((current - sma(c, 24)) / sma(c, 24) * 100) if sma(c, 24) else None

    # ── Bollinger Bands ─────────────────────────────────────────
    features["bb_pct_b"] = bollinger_pct_b(c, 20, 2.0)

    # ── Volatility ──────────────────────────────────────────────
    features["volatility_12h"] = volatility(c, 12)
    features["volatility_24h"] = volatility(c, 24)
    features["atr_14"] = atr(h, lo, c, 14) if len(h) >= 15 else None

    # ── Price position ──────────────────────────────────────────
    features["pct_from_high_24h"]  = pct_from_high(current, c[-24:])
    features["pct_from_low_24h"]   = pct_from_low(current, c[-24:])
    features["pct_from_high_7d"]   = pct_from_high(current, c[-168:])
    features["pct_from_low_7d"]    = pct_from_low(current, c[-168:])
    features["max_drawdown_24h"]   = max_drawdown_pct(c[-24:])
    features["max_drawdown_7d"]    = max_drawdown_pct(c[-168:])

    # ── Candle patterns ─────────────────────────────────────────
    features["consecutive_red"]    = consecutive_red_candles(c)
    features["consecutive_green"]  = consecutive_green_candles(c)
    features["hours_since_pump_5pct"] = hours_since_last_pump(c, 5.0)
    features["hours_since_pump_3pct"] = hours_since_last_pump(c, 3.0)

    # 1h, 4h, 24h price change %
    features["change_1h"]  = ((c[-1] - c[-2])   / c[-2]   * 100) if len(c) >= 2   and c[-2]   != 0 else None
    features["change_4h"]  = ((c[-1] - c[-5])   / c[-5]   * 100) if len(c) >= 5   and c[-5]   != 0 else None
    features["change_24h"] = ((c[-1] - c[-25])  / c[-25]  * 100) if len(c) >= 25  and c[-25]  != 0 else None
    features["change_7d"]  = ((c[-1] - c[-169]) / c[-169] * 100) if len(c) >= 169 and c[-169] != 0 else None

    # ── Volume ──────────────────────────────────────────────────
    if v:
        features["vol_spike_1h"]  = volume_spike_ratio(v[-1], v[-25:-1]) if len(v) >= 25 else None
        features["vol_spike_4h"]  = volume_spike_ratio(sum(v[-4:]), [sum(v[i:i+4]) for i in range(-28, -4, 4)]) if len(v) >= 28 else None
        features["vol_change_1h"] = ((v[-1] - v[-2]) / v[-2] * 100) if len(v) >= 2 and v[-2] != 0 else None
    else:
        features["vol_spike_1h"]  = None
        features["vol_spike_4h"]  = None
        features["vol_change_1h"] = None

    # ── BTC / ETH correlation ────────────────────────────────────
    if btc_closes_1h:
        features["btc_change_1h"]  = ((btc_closes_1h[-1] - btc_closes_1h[-2]) / btc_closes_1h[-2] * 100) if len(btc_closes_1h) >= 2 and btc_closes_1h[-2] != 0 else None
        features["btc_change_24h"] = ((btc_closes_1h[-1] - btc_closes_1h[-25]) / btc_closes_1h[-25] * 100) if len(btc_closes_1h) >= 25 and btc_closes_1h[-25] != 0 else None
        features["btc_corr_7d"]    = pearson_correlation(c[-168:], btc_closes_1h[-168:])
    else:
        features["btc_change_1h"]  = None
        features["btc_change_24h"] = None
        features["btc_corr_7d"]    = None

    if eth_closes_1h:
        features["eth_change_1h"]  = ((eth_closes_1h[-1] - eth_closes_1h[-2]) / eth_closes_1h[-2] * 100) if len(eth_closes_1h) >= 2 and eth_closes_1h[-2] != 0 else None
        features["eth_corr_7d"]    = pearson_correlation(c[-168:], eth_closes_1h[-168:])
    else:
        features["eth_change_1h"]  = None
        features["eth_corr_7d"]    = None

    # ── Fear & Greed ─────────────────────────────────────────────
    features["fear_greed_index"] = fear_greed
    features["fear_greed_zone"]  = (
        0 if fear_greed is None else
        0 if fear_greed <= 25 else   # extreme fear
        1 if fear_greed <= 45 else   # fear
        2 if fear_greed <= 55 else   # neutral
        3 if fear_greed <= 75 else   # greed
        4                            # extreme greed
    )

    return features


def feature_names() -> List[str]:
    """Returns the ordered list of feature names (for model training column alignment)."""
    dummy = build_features(
        closes_1h=[1.0] * 200,
        volumes_1h=[1000.0] * 200,
        highs_1h=[1.1] * 200,
        lows_1h=[0.9] * 200,
        btc_closes_1h=[50000.0] * 200,
        eth_closes_1h=[3000.0] * 200,
        fear_greed=50,
        hour_of_day=12,
        day_of_week=1,
    )
    return list(dummy.keys())
