# Matadar Bot — Machine Learning System Guide

Welcome to the **Matadar Bot Machine Learning System**. This guide provides an in-depth breakdown of how the background data collection, feature extraction, model training, and real-time buy-signal gates function, along with detailed operational instructions.

---

## 📐 Architecture & Data Flow

The system operates in a 3-stage loop: **Collect** ➔ **Train** ➔ **Predict**.

```
    [ COLLECT PHASE ] (Runs 24/7)
    collector.py ────> Fetches live Binance/F&G indices ────> Saves to market_data.db
                                                                     │
    [ TRAIN PHASE ] (Run weekly/bi-weekly)                           │ (Historical Join)
    trainer.py <───── Reads past trade logs (history_*.json) <───────┘
         │
         └──────────> Extracts features ──> Trains LightGBM ──> Outputs ml_model.pkl
                                                                     │
    [ PREDICT PHASE ] (Real-time bot execution)                      │ (Hot Loads)
    bot.py <───────── Reads candidate coin metrics <─────────────────┘
         │
         └──────────> Model Scores Candidate (e.g. 74% win probability)
                      ➔ Approved (>= Threshold) ➔ Execute Buy order
                      ➔ Rejected (< Threshold)  ➔ Skip Candidate
```

---

## 🗂️ Component Directory

Your workspace now includes the following components:

*   **`features.py`**: The mathematical core. Contains fast, low-overhead implementations of indicators (RSI, MACD, Bollinger Bands, Volatility, Consecutive Candles, and rolling BTC/ETH correlations).
*   **`collector.py`**: The data harvester. Runs a 5-minute loop fetching daily Fear & Greed indices, BTC/ETH benchmarks, and hourly candlestick data for the top 300 volume-ranked coins matching your strategy's exact price limits ($0.001 - $1.00 USD).
*   **`trainer.py`**: The intelligence generator. Joins your historical trades (`history_*.json`) with database logs at their exact entry times, runs stratified cross-validation, trains a LightGBM gradient-boosted tree model, and exports a performance backtest.
*   **`requirements_ml.txt`**: Declares package requirements (`lightgbm`, `scikit-learn`, `pandas`, `numpy`).
*   **`bot.py` (Updated)**: Includes the non-blocking ML model loader, live feature assembler, and the active `ML_SCORE_THRESHOLD` decision gate.

---

## 🧠 Engineered Features (What the Model Learns)

Rather than just looking at the price dip, the ML model processes a **32-dimensional feature snapshot** at the exact millisecond a buy candidate is evaluated:

| Feature Category | Indicators Calculated | Predictive Purpose |
| :--- | :--- | :--- |
| **Market Sentiment** | Fear & Greed score (0-100), F&G Category Zone (0-4) | Captures macro retail sentiment (buying dips during extreme greed is safer than during extreme fear). |
| **Technical Momentum** | RSI (7, 14), MACD Line, MACD Signal, MACD Hist, BB %B | Measures whether a dip is an oversold bouncing point or a dangerous momentum fall. |
| **Micro Price Action** | 1h, 4h, 24h, 7d change % | Detects intermediate trend lines. |
| **Candle Exhaustion** | Consecutive red/green candles, hours since last 3%/5% pump | Prevents buying a coin immediately following a pump correction, or catches a coin on an exhaustive red-candle drop. |
| **Asset Volatility** | Volatility (12h, 24h), Average True Range (ATR-14) | Scores the expected oscillation size (higher volatility can offer faster exits). |
| **Macro Correlation** | BTC & ETH 1h/24h shifts, Pearson 7d rolling correlation | Determines if the candidate coin is decoupled or moving in lockstep with major benchmark pivots. |
| **Volume Profiles** | 1h and 4h Volume Spike Ratios, Vol change % | Identifies institutional accumulation or sudden liquidity pumps. |
| **Temporal Context** | Hour of day (0-23), Day of week (0-6), Is Weekend (binary) | Discovers session-specific liquidity patterns (e.g. Asian session vs New York session volatility). |

---

## 🛠️ Step-by-Step Operations Guide

Follow these steps to successfully configure, run, and scale your machine learning system.

### Step 1: Start Background Data Collection
The collector **must** run in the background to build the historical context needed to evaluate features. 
Run this command in a separate terminal window:
```powershell
python collector.py
```
*   **Database Location**: `market_data.db` (SQLite) will be created automatically in your workspace directory.
*   **Performance Overhead**: Extremely low. It sleeps for 5 minutes between runs, taking only 10–30 seconds to fetch data, consuming virtually zero CPU and minimal memory.

### Step 2: Accumulate Trade Logs
As your bot runs and takes trades (using paper trading, demo account, or live keys), it automatically writes detailed outcome records to your trade logs:
*   `history_<api_hash>.json`
*   `positions_<api_hash>.json`

The training pipeline uses these files to label training samples:
*   **Label = 1 (Successful Trade)**: The trade reached a net PnL of **$\ge 1.3\%$** (satisfying your minimum profit floor).
*   **Label = 0 (Losing/Inefficient Trade)**: The trade did not reach the threshold or exited at a loss.

> [!TIP]
> Keep the bot running without the ML gate enabled first (or set to `0.0`) for at least **1–2 weeks** until you have **50 to 100 completed trades** in your history files to feed the model a healthy baseline of patterns.

### Step 3: Train the Model
Once you have collected a trade history, run the trainer:
```powershell
python trainer.py
```
When executed, the trainer will:
1.  Read all your local `history_*.json` logs.
2.  Extract the exact timestamps of your entries.
3.  Query the SQLite database to pull the market conditions (RSI, BTC price, volatility, F&G indices) that existed *precisely at those entry seconds*.
4.  Run a **5-Fold Stratified Cross-Validation** to prevent overfitting.
5.  Save your trained model to `ml_model.pkl`.
6.  Generate a `feature_importance.txt` report showing which features have the highest predictive weight.
7.  Print a **Backtest Decision Matrix** showing simulated win-rate gains at different thresholds.

### Step 4: Configure the Active ML Gate
To put your trained model into production, update the `.env` file in your workspace:

```env
# ── ML Gate Configuration ──
# 0.00 = Disabled (bot ignores ML and buys all standard dips)
# 0.65 = Highly Recommended (requires model to be 65%+ confident of profit)
# 0.75 = Ultra Conservative (fewer trades, but highly vetted)
ML_SCORE_THRESHOLD=0.65
```

### Step 5: Live Execution
Run your main bot:
```powershell
python bot.py
```
*   **Startup Verification**: The bot will log:
    `[INFO] ✅ ML model loaded: <N> training samples, CV AUC=<score>`
*   **Live Scoring**: The bot scans the top volume-ranked penny stock candidates. Whenever a coin drops $\ge 5\%$ below its 7d high, the bot queries the SQLite database, computes the live 32 features, and runs them through the loaded model.
    *   If score $\ge$ threshold: Logs `🤖 ML approved <COIN>: score=0.74 ✅` and places the buy order.
    *   If score $<$ threshold: Logs `🤖 ML skipped <COIN>: score=0.48 < 0.65` and silently ignores the candidate.

---

## 🧹 Maintenance & Best Practices

1.  **Periodic Retraining (Recommended Weekly)**:
    As the crypto market cycles shift between bullish trends, range oscillations, and bearish capitulations, indicators behave differently. Run `python trainer.py` once a week to incorporate recent trades and capture shifting market dynamics.
2.  **Graceful Degradation**:
    If your `ml_model.pkl` is ever deleted or fails to load, the bot prints a warning and automatically falls back to your rule-based strategy (pure $5\%$-dip filtering) so you never miss trades due to an ML exception.
3.  **Threshold Optimization**:
    Always look at the output of `trainer.py`'s backtest matrix. If you choose an `ML_SCORE_THRESHOLD` that is too high (e.g. `0.85`), the bot may only execute 1 trade a week. Aim for a balanced threshold that filters out the worst 30%–40% of trades while boosting your net win rate.
