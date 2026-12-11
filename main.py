import os
import time
import requests
import threading
from flask import Flask
from datetime import datetime
from zoneinfo import ZoneInfo

app = Flask(__name__)

@app.route('/')
def home():
    return "Bot SPX-AAA is running"

MASSIVE_KEY = os.getenv("MASSIVE_API_KEY")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")

MIN_VOLUME = 500
MIN_CONTRACT_PRICE = 2

CALLS = 0
MAX_CALLS = 550
CALLS_DAY = None
seen = set()
cached_spx_price = 0
cached_spx_time = 0

def reset_if_new_day():
    global CALLS, CALLS_DAY, cached_spx_price, cached_spx_time
    today_us = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    if CALLS_DAY != today_us:
        CALLS_DAY = today_us
        CALLS = 0
        seen.clear()
        cached_spx_price = 0
        cached_spx_time = 0
        print(f"يوم جديد: {today_us} - تصفير الكل")

def is_market_open():
    ny = datetime.now(ZoneInfo("America/New_York"))
    if ny.weekday() >= 5:
        return False
    mins = ny.hour * 60 + ny.minute
    return 570 <= mins < 960

def massive_get(url):
    global CALLS
    reset_if_new_day()
    if CALLS >= MAX_CALLS:
        print("وصلنا 550 - نوقف لبكرا")
        return None
    CALLS += 1
    try:
        r = requests.get(url, timeout=10)
        return r.json()
    except Exception as e:
        print("massive error:", e)
        return None

def send(text):
    if not BOT_TOKEN or not CHANNEL_ID:
        print("ناقص BOT_TOKEN او CHANNEL_ID")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        r = requests.post(url, json={"chat_id": CHANNEL_ID, "text": text}, timeout=10)
        if r.status_code == 200:
            return True
        print(f"send failed: {r.status_code} {r.text[:200]}")
        return False
    except Exception as e:
        print("send error:", e)
        return False

def get_stars(distance):
    if distance <= 10:
        return "⭐⭐⭐⭐⭐"
    if distance <= 25:
        return "⭐⭐⭐⭐"
    if distance <= 50:
        return "⭐⭐⭐"
    if distance <= 100:
        return "⭐⭐"
    return "⭐"

def get_gems(price):
    if price >= 20:
        return "💎💎💎💎💎"
    if price >= 10:
        return "💎💎💎💎"
    if price >= 5:
        return "💎💎💎"
    if price >= 3:
        return "💎💎"
    return "💎"

def bot_loop():
    global cached_spx_price, cached_spx_time
    print("SPX Started - 0DTE + Vol 500+ + Price 2$+")
    while True:
        try:
            reset_if_new_day()
            if not is_market_open():
                print("السوق مغلق - نوم 5 دقايق بدون طلبات")
                time.sleep(300)
                continue

            ny = datetime.now(ZoneInfo("America/New_York"))
            today = ny.strftime("%Y-%m-%d")

            now_ts = time.time()
            if now_ts - cached_spx_time >= 300 or cached_spx_price == 0:
                spx = massive_get(f"https://api.massive.com/v2/aggs/ticker/SPX/range/1/minute/{today}/{today}?apiKey={MASSIVE_KEY}")
                if spx and spx.get('results'):
                    candle = spx['results'][-1]
                    cached_spx_price = candle['c']
                    cached_spx_time = now_ts
                    print(f"SPX updated: {cached_spx_price} Calls: {CALLS}")

            spx_price = cached_spx_price
            if not spx_price:
                print("ما فيه سعر SPX - ننتظر")
                time.sleep(60)
                continue

            snap = massive_get(f"https://api.massive.com/v3/snapshot/options/SPXW?apiKey={MASSIVE_KEY}&limit=250")
            if snap and snap.get('results'):
                for opt in snap['results']:
                    details = opt.get('details', {}) or {}
                    if details.get('expiration_date') != today:
                        continue
                    day = opt.get('day', {}) or {}
                    vol = day.get('volume', 0) or 0
                    last = day.get('close', 0) or 0
                    if vol < MIN_VOLUME or last < MIN_CONTRACT_PRICE:
                        continue

                    strike = details.get('strike_price', 0) or 0
                    expiry = details.get('expiration_date')
                    is_call = details.get('contract_type') == 'call'
                    side = "CALL" if is_call else "PUT"
                    greeks = opt.get('greeks') or {}
                    gamma = round(greeks.get('gamma', 0) or 0, 3)
                    distance = abs(strike - spx_price)
                    stars = get_stars(distance)
                    gems = get_gems(last)
                    total_day_value = int(last * vol * 100)
                    symbol = opt.get('ticker')
                    if not symbol or symbol in seen:
                        continue

                    msg = f"""📈 إشارة تنفيذ كميات على عقد {side} 📈
════════════════════════
🆔 رمز العقد: {symbol}
📆 تاريخ الانتهاء: {expiry} - اليوم
🎯 السترايك: {strike}
📍 سعر SPX: {spx_price}
📏 المسافة: {distance}
💹 السعر الحالي: {last} $
📦 حجم اليوم: {vol} عقد
💰 قيمة اجمالي اليوم: {total_day_value} $
قاما: {gamma}
════════════════════════

{stars}
{gems}"""
                    if send(msg):
                        seen.add(symbol)
                        print(f"Sent: {symbol}")
        except Exception as e:
            print("loop error:", e)
        time.sleep(60)

if __name__ == "__main__":
    threading.Thread(target=bot_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
