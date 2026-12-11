import os
import time
import threading
import requests
from flask import Flask

app = Flask(__name__)


@app.route("/")
def health():
    return "SPX Trial Bot is running", 200


MASSIVE_KEY = os.getenv("MASSIVE_API_KEY")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")

MIN_PRICE = 2.0
MIN_VOL = 500
POLL_SECONDS = 20
MAX_CALLS = 550
SPX_REFRESH_SECONDS = 180

calls_today = 0
last_spx_price = None
last_spx_fetch = 0.0
seen = set()
_bot_started = False
_bot_lock = threading.Lock()


def api_get(url):
    global calls_today
    if calls_today >= MAX_CALLS:
        print("Reached MAX_CALLS limit (550), sleeping 1 hour...")
        time.sleep(3600)
        return None
    calls_today += 1
    try:
        r = requests.get(url, timeout=10)
        return r.json()
    except Exception as e:
        print("API error:", e)
        return None


def send_tg(text):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("Missing Telegram env vars")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        resp = requests.post(url, json={"chat_id": CHANNEL_ID, "text": text}, timeout=10)
        print("TG status:", resp.status_code, resp.text)
    except Exception as e:
        print("TG error:", e)


def get_spx_price():
    global last_spx_price, last_spx_fetch
    now = time.time()
    if last_spx_price is not None and (now - last_spx_fetch) < SPX_REFRESH_SECONDS:
        return last_spx_price

    data = api_get(f"https://api.massive.com/v2/last/trade/SPX?apiKey={MASSIVE_KEY}")
    if data and isinstance(data.get("results"), dict) and data["results"].get("p"):
        last_spx_price = float(data["results"]["p"])
        last_spx_fetch = now
        return last_spx_price

    agg = api_get(f"https://api.massive.com/v2/aggs/ticker/SPX/prev?apiKey={MASSIVE_KEY}")
    if agg and agg.get("results"):
        c_val = agg["results"][0].get("c")
        if c_val:
            last_spx_price = float(c_val)
            last_spx_fetch = now
            return last_spx_price

    return last_spx_price


def stars_by_distance(strike, spx_price):
    if not spx_price or spx_price <= 0:
        return "⭐⭐⭐"
    dist = abs(float(strike) - float(spx_price))
    if dist <= 5:
        return "⭐⭐⭐⭐⭐"
    elif dist <= 15:
        return "⭐⭐⭐⭐"
    elif dist <= 30:
        return "⭐⭐⭐"
    elif dist <= 60:
        return "⭐⭐"
    else:
        return "⭐"


def gems_by_price(price):
    p = float(price)
    if p >= 20:
        return "💎💎💎💎💎"
    elif p >= 12:
        return "💎💎💎💎"
    elif p >= 7:
        return "💎💎💎"
    elif p >= 4:
        return "💎💎"
    else:
        return "💎"


def bot_loop():
    print("SPX Trial Bot Started - Price >= 2$, Vol >= 500, Every 20s")
    send_tg("✅ بدء تشغيل البوت التجريبي لـ SPXW (السعر ≥ 2$ | الكمية ≥ 500 | كل 20 ثانية)")

    while True:
        spx_price = get_spx_price()
        url = f"https://api.massive.com/v3/snapshot/options/SPXW?apiKey={MASSIVE_KEY}&limit=250"
        if spx_price:
            low_s = int(spx_price - 120)
            high_s = int(spx_price + 120)
            url += f"&strike_price.gte={low_s}&strike_price.lte={high_s}"

        snap = api_get(url)
        if snap and snap.get("results"):
            for opt in snap["results"]:
                day = opt.get("day") or {}
                last_trade = opt.get("last_trade") or {}
                details = opt.get("details") or {}
                greeks = opt.get("greeks") or {}

                vol = int(day.get("volume") or 0)
                price = float(last_trade.get("price") or day.get("close") or 0)

                if vol >= MIN_VOL and price >= MIN_PRICE:
                    symbol = opt.get("ticker", "")
                    strike = details.get("strike_price", 0)
                    expiry = details.get("expiration_date", "")
                    ctype = (details.get("contract_type") or "").lower()
                    side = "CALL" if ctype == "call" else "PUT"
                    gamma = round(float(greeks.get("gamma") or 0), 3)

                    st = stars_by_distance(strike, spx_price)
                    gm = gems_by_price(price)

                    key = f"{symbol}-{vol}-{round(price, 2)}"
                    if key in seen:
                        continue
                    seen.add(key)

                    msg = (
                        f"📈 إشارة تنفيذ كميات على عقد {side} 📈\n"
                        f"════════════════════════\n"
                        f"🆔 رمز العقد: {symbol}\n"
                        f"📆 تاريخ الانتهاء: {expiry}\n"
                        f"🎯 السترايك: {strike}\n"
                        f"💹 السعر الحالي: {price} $\n"
                        f"📦 الكمية المنفذة: {vol}\n"
                        f"قاما: {gamma}\n"
                        f"════════════════════════\n\n"
                        f"{st}\n"
                        f"{gm}"
                    )
                    send_tg(msg)
                    print(f"Sent alert: {symbol} | vol={vol} | price={price} | calls={calls_today}")

        time.sleep(POLL_SECONDS)


def start_bot_once():
    global _bot_started
    with _bot_lock:
        if not _bot_started:
            _bot_started = True
            threading.Thread(target=bot_loop, daemon=True).start()


start_bot_once()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
