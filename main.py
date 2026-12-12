from datetime import datetime, timezone
import os
import threading
import time
from zoneinfo import ZoneInfo
from flask import Flask
import requests

app = Flask(__name__)

MASSIVE_KEY = os.getenv("MASSIVE_API_KEY", "").strip()
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()

MIN_PRICE = 2.0
MIN_QTY = 500
STRIKE_RANGE = 120
POLL_SECONDS = 60  # فحص كل دقيقة
MAX_CALLS = 550  # حد أمان قبل 600 استدعاء
ONLY_MARKET_HOURS = True  # يعمل فقط وقت السوق الرسمي الأمريكي

_bot_started = False
_bot_lock = threading.Lock()
_calls = 0
_prev_vol = {}
_seen = set()


def is_us_market_open() -> bool:
  if not ONLY_MARKET_HOURS:
    return True
  now_ny = datetime.now(ZoneInfo("America/New_York"))
  # الاثنين (0) إلى الجمعة (4)
  if now_ny.weekday() > 4:
    return False
  current_mins = now_ny.hour * 60 + now_ny.minute
  market_open_mins = 9 * 60 + 30  # 09:30 AM نيويورك
  market_close_mins = 16 * 60  # 04:00 PM نيويورك
  return market_open_mins <= current_mins <= market_close_mins


def massive_get(url: str):
  global _calls
  if not MASSIVE_KEY:
    print("MASSIVE_API_KEY is missing", flush=True)
    return None
  if _calls >= MAX_CALLS:
    print("وصلنا 550 - نوقف مؤقتاً لتجنب الحظر", flush=True)
    time.sleep(3600)
    return None
  _calls += 1
  try:
    r = requests.get(url, timeout=15)
    if r.status_code != 200:
      print(f"MASSIVE_HTTP_{r.status_code}: {r.text[:200]}", flush=True)
      return None
    return r.json()
  except Exception as e:
    print(f"MASSIVE_GET_ERROR: {e}", flush=True)
    return None


def send_tg(msg: str):
  if not BOT_TOKEN or not CHANNEL_ID:
    print("TG_CONFIG_MISSING", flush=True)
    return
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  try:
    r = requests.post(
        url, json={"chat_id": CHANNEL_ID, "text": msg}, timeout=15
    )
    print(f"TG_RESPONSE: {r.status_code} | {r.text}", flush=True)
  except Exception as e:
    print(f"TG_SEND_ERROR: {e}", flush=True)


def get_spx_price():
  today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
  spx = massive_get(
      f"https://api.massive.com/v2/aggs/ticker/SPX/range/1/minute/{today_str}/{today_str}"
      f"?adjusted=true&sort=desc&limit=1&apiKey={MASSIVE_KEY}"
  )
  if spx and spx.get("results"):
    candle = spx["results"][0]
    price = candle.get("c") or candle.get("vw") or candle.get("o")
    if price:
      return float(price)

  snap_spx = massive_get(
      f"https://api.massive.com/v3/snapshot/indices/SPX?apiKey={MASSIVE_KEY}"
  )
  if snap_spx and snap_spx.get("results"):
    res = snap_spx["results"]
    if isinstance(res, list) and res:
      val = res[0].get("value") or res[0].get("session", {}).get("price")
      if val:
        return float(val)
    elif isinstance(res, dict):
      val = res.get("value") or res.get("session", {}).get("price")
      if val:
        return float(val)
  return None


def calc_stars(distance: float) -> str:
  if distance <= 10:
    return "⭐⭐⭐⭐⭐"
  elif distance <= 25:
    return "⭐⭐⭐⭐"
  elif distance <= 50:
    return "⭐⭐⭐"
  elif distance <= 85:
    return "⭐⭐"
  return "⭐"


def calc_gems(price: float) -> str:
  if price >= 25.0:
    return "💎💎💎💎💎"
  elif price >= 15.0:
    return "💎💎💎💎"
  elif price >= 8.0:
    return "💎💎💎"
  elif price >= 4.0:
    return "💎💎"
  return "💎"


def scan_whale_flow():
  if not is_us_market_open():
    print("Market closed - waiting for official US market hours.", flush=True)
    return

  spx_price = get_spx_price()
  if not spx_price:
    print("No SPX price available right now.", flush=True)
    return

  low_s = int(spx_price - STRIKE_RANGE)
  high_s = int(spx_price + STRIKE_RANGE)

  snap = massive_get(
      f"https://api.massive.com/v3/snapshot/options/SPXW"
      f"?strike_price.gte={low_s}&strike_price.lte={high_s}"
      f"&limit=250&apiKey={MASSIVE_KEY}"
  )
  if not snap or not snap.get("results"):
    print(f"No SPXW contracts around SPX={spx_price}", flush=True)
    return

  print(
      f"SPX={spx_price} | Contracts={len(snap['results'])} | Calls={_calls}",
      flush=True,
  )

  for opt in snap["results"]:
    details = opt.get("details") or {}
    day = opt.get("day") or {}
    last_trade = opt.get("last_trade") or {}
    greeks = opt.get("greeks") or {}

    symbol = opt.get("ticker") or details.get("ticker")
    strike = details.get("strike_price")
    expiry = details.get("expiration_date", "")
    ctype = (details.get("contract_type") or "").lower()

    if not symbol or strike is None or ctype not in ("call", "put"):
      continue

    price = float(
        last_trade.get("price") or day.get("close") or day.get("vwap") or 0
    )
    day_vol = int(day.get("volume") or 0)
    trade_size = int(last_trade.get("size") or 0)

    prev_vol = _prev_vol.get(symbol, day_vol)
    delta_vol = max(0, day_vol - prev_vol)
    _prev_vol[symbol] = day_vol

    qty = max(delta_vol, trade_size if delta_vol == 0 else 0)

    if price >= MIN_PRICE and qty >= MIN_QTY:
      key = f"{symbol}-{qty}-{round(price, 2)}"
      if key in _seen:
        continue
      _seen.add(key)

      side = "CALL" if ctype == "call" else "PUT"
      distance = abs(float(strike) - float(spx_price))
      gamma = round(float(greeks.get("gamma") or 0.15), 3)

      stars = calc_stars(distance)
      gems = calc_gems(price)

      msg = (
          f"📈 إشارة تنفيذ كميات على عقد {side} 📈\n"
          f"════════════════════════\n"
          f"🆔 رمز العقد: {symbol}\n"
          f"📆 تاريخ الانتهاء: {expiry}\n"
          f"🎯 السترايك: {strike}\n"
          f"💹 السعر الحالي: {price:.2f} $\n"
          f"📦 الكمية المنفذة: {qty}\n"
          f"قاما: {gamma}\n"
          f"════════════════════════\n\n"
          f"{stars}\n"
          f"{gems}"
      )
      send_tg(msg)
      print(f"Sent: {symbol} | qty={qty} | price={price}", flush=True)


@app.route("/")
def health():
  return "SPX Aaa Bot is running", 200


@app.route("/test-tg")
def test_tg():
  if not BOT_TOKEN or not CHANNEL_ID:
    return "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHANNEL_ID", 400
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  try:
    r = requests.post(
        url,
        json={"chat_id": CHANNEL_ID, "text": "✅ اختبار مباشر من /test-tg"},
        timeout=15,
    )
    return f"{r.status_code} | {r.text}", 200
  except Exception as e:
    return f"ERROR: {e}", 500


def bot_loop():
  print("BOT_LOOP_STARTED - SPX Aaa صيد الكميات كل دقيقة", flush=True)
  send_tg("✅ تم تشغيل خيط البوت على Render.")

  while True:
    try:
      scan_whale_flow()
      time.sleep(POLL_SECONDS)
    except Exception as e:
      print(f"BOT_LOOP_ERROR: {e}", flush=True)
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
