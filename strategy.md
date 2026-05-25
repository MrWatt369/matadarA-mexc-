# Pennystock ROI Strategy Detail

This document provides a technical breakdown of the **Pennystock ROI** trading strategy implemented in `pennystock_bot.py`.

---

## 1. Market Selection (The "Pennystock" Filter)
The bot targets high-volatility, low-cap assets to maximize percentage gains:
*   **Asset Universe:** Top 300 coins by 24-hour trading volume.
*   **Price Bracket:** Only assets priced between **$0.001 and $1.00 USD**.
*   **Exclusions:** Automatically filters out stablecoins (USDT, USDC, DAI, etc.) to ensure capital is only deployed on volatile assets.

## 2. Entry Strategy: The "7-Day Pulldown" (with ATH Avoidance)
The bot utilizes a **Mean Reversion** logic based on weekly price action with a trend-exhaustion filter:
*   **The Anchor:** Fetches the **7-day High** for every qualifying coin.
*   **ATH Avoidance Filter:** Checks the **All-Time High (ATH)** (proxied by the highest price reached over the past 1000 days of history on Binance) for the asset. If the 7-day High is equal to or greater than the All-Time High, the coin is excluded from candidate scans. This prevents entering positions near the absolute peak of a parabolic run or during a volatile distribution phase.
*   **The Trigger:** Generates a **BUY** signal if the asset passes the ATH filter and the current price is at least **5% below** its weekly high (Price ≤ 95% of 7d High).
*   **Rationale:** Assumes that coins within this price bracket frequently "pull back" before continuing their trend or oscillating, allowing for entries at a relative discount, provided the asset is not trading at its historical extremes.

## 3. Exit Strategy: Dynamic Trailing Stop Loss
To maximize profits during "moons" while protecting gains, the bot uses a sophisticated **Trailing Stop**:
*   **Activation (1.5%):** The trailing logic activates once the position reaches **+1.5% profit**.
*   **Peak Tracking:** Once active, the bot continuously monitors and saves the highest ROI reached (the "Peak").
*   **The Exit (0.2% Drop):** If the price drops **0.2%** from that peak, the bot executes a market sell.
*   **Profit Floor (1.3%):** To ensure a net gain after potential slippage, the bot will not trigger the trailing sell unless the profit remains at least **1.3%**.
*   **Safety Moon Exit (8%):** A hard "Take Profit" at **8%** acts as a fallback if the trailing logic is not initiated.

## 4. Risk & Capital Management
*   **Position Sizing:** Fixed allocation of **$100 USD** per trade.
*   **Concurrency:** Limits the portfolio to **50 open positions** to prevent over-exposure.
*   **High-Frequency Scanning:** Executes a full market scan every **5 seconds**.

---

## Technical Parameters Summary

| Parameter | Value | Description |
| :--- | :--- | :--- |
| `MIN_PRICE` | $0.001 | Minimum asset price for entry. |
| `MAX_PRICE` | $1.00 | Maximum asset price for entry. |
| `BUY_THRESHOLD` | -5.0% | Required dip from 7-day high to buy. |
| `TRAILING_START` | +1.5% | Profit level where trailing logic activates. |
| `TRAILING_GAP` | -0.2% | Maximum allowed drop from peak we have reached with the asset before selling. |
| `MIN_PROFIT_FLOOR` | +1.3% | Minimum profit guaranteed during a trailing exit. |
| `TRADE_AMOUNT` | $100 | Fixed dollar amount per trade. |
| `MAX_TRADES` | 50 | Maximum number of concurrent positions. |
| `SCAN_INTERVAL` | 5s | Time between market scans. |




