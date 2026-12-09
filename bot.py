import os
import json
import urllib.request
import urllib.parse
from datetime import datetime, timezone

TG_TOKEN = os.environ.get("TG_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

ASSETS = [
    {
        "symbol": "PAXGUSDT",
        "name": "GOLD (XAU)",
        "min_risk_sell": 1.5,
        "min_risk_buy": 2.5,
    },
    {
        "symbol": "BTCUSDT",
        "name": "BITCOIN (BTC)",
        "min_risk_sell": 20.0,
        "min_risk_buy": 30.0,
    },
]

def fetch_candles(symbol, interval, limit=60):
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read().decode())
    return [
        {
            "time": int(d[0]),
            "open": float(d[1]),
            "high": float(d[2]),
            "low": float(d[3]),
            "close": float(d[4]),
        }
        for d in raw
    ]

def calc_ema(candles, period=5):
    k = 2 / (period + 1)
    ema = candles[0]["close"]
    out = []
    for i, c in enumerate(candles):
        ema = c["close"] if i == 0 else c["close"] * k + ema * (1 - k)
        out.append(ema)
    return out

def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        print("Missing TG_TOKEN or TG_CHAT_ID")
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": TG_CHAT_ID, "text": text}).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        print("Telegram response:", resp.read().decode())

def check_setup(asset, interval):
    symbol = asset["symbol"]
    display_name = asset["name"]

    candles = fetch_candles(symbol, interval)
    ema = calc_ema(candles, 5)

    # Check if the just-closed candle (index -2) broke the latest unbroken alert candle
    active_alert = None
    triggered_on_last_closed = False

    for i in range(10, len(candles) - 1):
        c = candles[i]
        e = ema[i]

        if interval == "5m":
            if c["low"] > e and c["close"] > e:
                active_alert = (i, c, "SELL")
                triggered_on_last_closed = False
            elif active_alert:
                if c["low"] <= active_alert[1]["low"]:
                    if i == len(candles) - 2:
                        triggered_on_last_closed = True
                    else:
                        active_alert = None
                elif i - active_alert[0] > 5:
                    active_alert = None
        else:
            if c["high"] < e and c["close"] < e:
                active_alert = (i, c, "BUY")
                triggered_on_last_closed = False
            elif active_alert:
                if c["high"] >= active_alert[1]["high"]:
                    if i == len(candles) - 2:
                        triggered_on_last_closed = True
                    else:
                        active_alert = None
                elif i - active_alert[0] > 5:
                    active_alert = None

    if not active_alert or not triggered_on_last_closed:
        print(f"[{display_name} - {interval}] No fresh trigger.")
        return

    idx, ac, side = active_alert
    # Video 2 Conviction Filter
    has_gap = any(
        (candles[j]["low"] > candles[j - 2]["high"] if side == "SELL" else candles[j]["high"] < candles[j - 2]["low"])
        for j in range(max(2, idx - 6), idx + 1)
    )
    older_low = min(x["low"] for x in candles[idx - 12 : idx - 5])
    older_high = max(x["high"] for x in candles[idx - 12 : idx - 5])
    recent_low = min(x["low"] for x in candles[idx - 5 : idx])
    recent_high = max(x["high"] for x in candles[idx - 5 : idx])
    has_shift = (recent_low < older_low) if side == "SELL" else (recent_high > older_high)

    conv = "🔥 HIGH CONVICTION (Full Lot)" if (has_gap or has_shift) else "⚖️ STANDARD (Reduced Lot)"

    if side == "SELL":
        entry = ac["low"]
        risk = max(ac["high"] - entry, asset["min_risk_sell"])
        sl = entry + risk
        tp1 = entry - risk * 1.5
        tp2 = entry - risk * 3.0
    else:
        entry = ac["high"]
        risk = max(entry - ac["low"], asset["min_risk_buy"])
        sl = entry - risk
        tp1 = entry + risk * 1.5
        tp2 = entry + risk * 3.0

    msg = (
        f"🚨 24/7 AUTO 5 EMA {side} ({display_name})\n"
        f"⏱ Timeframe: {interval}\n"
        f"🎯 Setup: {conv}\n\n"
        f"📌 Entry: ${entry:.2f}\n"
        f"🛑 Stop Loss: ${sl:.2f}\n"
        f"✅ TP 1 (1:1.5): ${tp1:.2f}\n"
        f"🚀 TP 2 (1:3): ${tp2:.2f}\n\n"
        f"⚠️ Rule: Max 2 SL per day!"
    )
    send_telegram(msg)

if __name__ == "__main__":
    now_min = datetime.now(timezone.utc).minute
    run_15m = (now_min % 15 < 5)

    for asset in ASSETS:
        try:
            # 5m Short always checked every run
            check_setup(asset, "5m")

            # 15m Long checked right after each 15m candle close
            if run_15m:
                check_setup(asset, "15m")
        except Exception as err:
            print(f"Error checking {asset['name']}: {err}")
