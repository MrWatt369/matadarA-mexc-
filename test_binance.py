import asyncio
import os
from binance import AsyncClient, BinanceSocketManager
from binance.exceptions import BinanceAPIException
from dotenv import load_dotenv

# Switch base endpoint URLs to Demo Mode routes
AsyncClient.API_URL = "https://demo-api.binance.com/api"
AsyncClient.API_TESTNET_URL = "https://demo-api.binance.com/api"
BinanceSocketManager.STREAM_URL = "wss://demo-ws-api.binance.com/ws-api/v3"
BinanceSocketManager.STREAM_TESTNET_URL = "wss://demo-ws-api.binance.com/ws-api/v3"


async def main():
    load_dotenv()
    api_key = os.getenv("BINANCE_API_KEY") or os.getenv("BYBIT_API_KEY", "")
    api_secret = os.getenv("BINANCE_API_SECRET") or os.getenv("BYBIT_API_SECRET", "")

    
    print("Initializing Binance Spot Testnet Client...")
    client = await AsyncClient.create(
        api_key=api_key,
        api_secret=api_secret,
        testnet=True
    )
    
    try:
        print("\n1. Testing connectivity / Account Balance info...")
        try:
            acct = await client.get_account()
            print("Success! Account fetched.")
            usdt_bal = 0.0
            for item in acct.get("balances", []):
                if item.get("asset") == "USDT":
                    usdt_bal = float(item.get("free", 0.0))
            print(f"USDT Testnet Balance: ${usdt_bal:.2f}")
        except Exception as e:
            print(f"Failed (Expected if no valid API credentials are set): {e}")
        
        print("\n2. Fetching exchange info for BTCUSDT...")
        try:
            info = await client.get_symbol_info("BTCUSDT")
            if info:
                print(f"BTCUSDT base asset: {info.get('baseAsset')}")
                for f in info.get("filters", []):
                    if f.get("filterType") == "LOT_SIZE":
                        print(f"LOT_SIZE stepSize: {f.get('stepSize')}")
            else:
                print("BTCUSDT symbol info returned None.")
        except Exception as e:
            print(f"Failed: {e}")
        
        print("\n3. Fetching 24h ticker info...")
        try:
            ticker = await client.get_symbol_ticker(symbol="BTCUSDT")
            print(f"BTCUSDT Current Price: ${float(ticker['price']):.2f}")
        except Exception as e:
            print(f"Failed: {e}")
        
        print("\n4. Fetching 7d Daily Klines for BTCUSDT...")
        try:
            candles = await client.get_klines(symbol="BTCUSDT", interval=AsyncClient.KLINE_INTERVAL_1DAY, limit=7)
            print(f"Fetched {len(candles)} daily candles.")
            if candles:
                high_price = max(float(c[2]) for c in candles)
                print(f"BTCUSDT 7-day High: ${high_price:.2f}")
        except Exception as e:
            print(f"Failed: {e}")
            
    except Exception as e:
        print(f"Error: {e}")
    finally:
        await client.close_connection()

if __name__ == "__main__":
    asyncio.run(main())
