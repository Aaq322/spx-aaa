from collections import deque
from datetime import datetime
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

SNAP_UNDERLYING = "SPXW"  # غيّرها إلى "SPX" إذا احتجت حسب بياناتك
MIN_PRICE = 2.0  # أقل سعر للصفقة الواحدة
MIN_QTY = 500  # أقل كمية في صفقة واحدة
STRIKE_RANGE = 120
POLL_SECONDS = 90  # مسح كل 90 ثانية = حوالي 260 استدعاء باليوم
DAILY_BUDGET = 450  # هامش أمان تحت الـ 600
MAX_PER_MIN = 6  # سقف الاستدعاءات بالدقيقة
MAX_TRADE_CALLS_PER_SCAN = 4
BLOCK_SECONDS = 1800  # عند 429 نوقف 30 دقيقة
ONLY_MARKET_HOURS = True
ONLY_0DTE = True
NY = ZoneInfo("America/New_York")

_bot_started = False
_bot_lock = threading.Lock()
_call_times = deque()
_prev_vol = {}
_seen = set()
_state = {
    "day": None,
    "last_ns": None,
    "calls": 0,
    "spx": None,
    "blocked_until": 0,
}


def is_us_market_open() -> bool:
  if not ONLY_MARKET_HOURS:
    return True
  now_ny = datetime.now(NY)
  if now_ny.weekday() > 4:
    return False
  m = now_ny.hour * 60 + now_ny.minute
  return 9 * 60 + 30 <= m <= 16 * 60


def secs_to_close() -> float:
  now = datetime.now(NY)
  close = now.replace(hour=16, minute=0, second=0, microsecond=0)
  return max(0.0, (close - now).total_seconds())


def budget_left() -> int:
  return DAILY_BUDGET - _state["calls"]


def spare_budget() -> int:
  # الرصيد الفاضي بعد حجز استدعاءات المسوح الباقية
  scans_left = int(secs_to_close() / POLL_SECONDS) + 1
  return budget_left() - scans_left


def rate_wait():
  while True:
    now = time.time()
    while _call_times and now - _call_times[0] > 60:
      _call_times.popleft()
    if len(_call_times) < MAX_PER_MIN:
      _call_times.append(now)
      return
    time.sleep(1)


def massive_get(url: str):
  if not MASSIVE_KEY:
    print("MASSIVE_API_KEY is missing", flush=True)
    return None
  if time.time() < _state["blocked_until"]:
    return None
  if budget_left() <= 0:
    print("DAILY_BUDGET reached - no more calls today", flush=True)
    return None
  rate_wait()
  _state["calls"] += 1
  try:
    r = requests.get(url, timeout=15)
    if r.status_code == 429:
      _state["blocked_until"] = time.time() + BLOCK_SECONDS
      print("MASSIVE_429 - توقف 30 دقيقة", flush=True)
      return None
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
    print(f"TG_RESPONSE: {r.status_code}", flush=True)
  except Exception as e:
    print(f"TG_SEND_ERROR: {e}", flush=True)


def get_spx_price_call():
  # استدعاء واحد، يُستخدم فقط لو ما عندنا سعر محفوظ
  today_str = datetime.now(NY).strftime("%Y-%m-%d")
  spx = massive_get(
      f"https://api.massive.com/v2/aggs/ticker/I:SPX/range/1/minute/"
      f"{today_str}/{today_str}?adjusted=true&sort=desc&limit=1"
      f"&apiKey={MASSIVE_KEY}"
  )
  if spx and spx.get("results"):
    c = spx["results"][0]
    price = c.get("c") or c.get("vw") or c.get("o")
    if price:
      return float(price)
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


def guess_side(price, quote):
  bid = quote.get("bid")
  ask = quote.get("ask")
  if not bid or not ask:
    return "غير معروف"
  if price >= ask:
    return "شراء (على الـ Ask) 🟢"
  if price <= bid:
    return "بيع (على الـ Bid) 🔴"
  return "وسط السعر ⚪"


def new_day_reset():
  today = datetime.now(NY).strftime("%Y-%m-%d")
  if _state["day"] != today:
    _state.update(day=today, last_ns=None, calls=0, spx=None)
    _prev_vol.clear()
    _seen.clear()
    print(f"NEW_DAY_RESET {today}", flush=True)


def fetch_big_trades(symbol: str, since_ns: int):
  url = (
      f"https://api.massive.com/v3/trades/{symbol}"
      f"?timestamp.gte={since_ns}&order=asc&limit=5000"
      f"&apiKey={MASSIVE_KEY}"
  )
  data = massive_get(url)
  if not data or not data.get("results"):
    return []
  out = []
  for t in data["results"]:
    size = int(t.get("size") or 0)
    price = float(t.get("price") or 0)
    if size >= MIN_QTY and price >= MIN_PRICE:
      out.append(t)
  return out


def scan_whale_flow():
  if not is_us_market_open():
    print("Market closed - waiting.", flush=True)
    return
  if time.time() < _state["blocked_until"]:
    print("Blocked after 429 - waiting.", flush=True)
    return

  new_day_reset()
  if budget_left() <= 5:
    print("Budget almost done - stopping for today.", flush=True)
    return

  scan_start_ns = time.time_ns()

  spx_price = _state["spx"]
  if not spx_price:
    spx_price = get_spx_price_call()
    if not spx_price:
      print("No SPX price available right now.", flush=True)
      return
    _state["spx"] = spx_price

  low_s = int(spx_price - STRIKE_RANGE)
  high_s = int(spx_price + STRIKE_RANGE)
  today_str = datetime.now(NY).strftime("%Y-%m-%d")

  url = (
      f"https://api.massive.com/v3/snapshot/options/{SNAP_UNDERLYING}"
      f"?strike_price.gte={low_s}&strike_price.lte={high_s}"
      f"&limit=250&apiKey={MASSIVE_KEY}"
  )
  if ONLY_0DTE:
    url += f"&expiration_date={today_str}"

  snap = massive_get(url)
  if not snap or not snap.get("results"):
    print(f"No contracts around SPX={spx_price}", flush=True)
    return

  # تحديث سعر SPX من نفس الـ snapshot بدون استدعاء إضافي
  for opt in snap["results"]:
    up = (opt.get("underlying_asset") or {}).get("price")
    if up:
      _state["spx"] = spx_price = float(up)
      break

  first_scan = _state["last_ns"] is None
  since_ns = (
      scan_start_ns - 120 * 10**9
      if first_scan
      else _state["last_ns"] - 10 * 10**9
  )

  candidates = []
  for opt in snap["results"]:
    details = opt.get("details") or {}
    day = opt.get("day") or {}
    symbol = details.get("ticker") or opt.get("ticker")
    if not symbol:
      continue
    day_vol = int(day.get("volume") or 0)
    prev = _prev_vol.get(symbol)
    _prev_vol[symbol] = day_vol
    if prev is None:
      continue  # أول مرة نشوفه: نسجل الأساس فقط
    delta = day_vol - prev
    if delta >= MIN_QTY:
      candidates.append((delta, opt))

  candidates.sort(key=lambda x: x[0], reverse=True)

  # كم استدعاء صفقات نسمح فيه الآن
  allowed = max(0, min(MAX_TRADE_CALLS_PER_SCAN, spare_budget()))
  to_check = candidates[:allowed]

  print(
      f"SPX={spx_price:.0f} | Contracts={len(snap['results'])} | "
      f"Candidates={len(candidates)} | Checking={len(to_check)} | "
      f"Calls={_state['calls']}/{DAILY_BUDGET}",
      flush=True,
  )

  for _, opt in to_check:
    details = opt.get("details") or {}
    greeks = opt.get("greeks") or {}
    quote = opt.get("last_quote") or {}
    symbol = details.get("ticker") or opt.get("ticker")
    strike = details.get("strike_price")
    expiry = details.get("expiration_date", "")
    ctype = (details.get("contract_type") or "").lower()
    if strike is None or ctype not in ("call", "put"):
      continue

    for t in fetch_big_trades(symbol, since_ns):
      tid = t.get("id") or t.get("sequence_number")
      key = f"{symbol}-{tid}-{t.get('sip_timestamp')}"
      if key in _seen:
        continue
      _seen.add(key)

      qty = int(t.get("size"))
      price = float(t.get("price"))
      ts_ns = int(t.get("sip_timestamp") or 0)
      t_str = (
          datetime.fromtimestamp(ts_ns / 1e9, NY).strftime("%H:%M:%S")
          if ts_ns
          else "-"
      )
      side = "CALL" if ctype == "call" else "PUT"
      distance = abs(float(strike) - spx_price)
      gamma = greeks.get("gamma")
      gamma_txt = f"{gamma:.3f}" if gamma is not None else "غير متاح"
      premium = qty * price * 100

      msg = (
          f"🐋 صفقة حوت واحدة على عقد {side} 🐋\n"
          f"════════════════════════\n"
          f"🆔 العقد: {symbol}\n"
          f"📆 الانتهاء: {expiry}\n"
          f"🎯 السترايك: {strike}  (SPX {spx_price:.0f})\n"
          f"💹 سعر الصفقة: {price:.2f} $\n"
          f"📦 الكمية (صفقة واحدة): {qty}\n"
          f"💰 القيمة: {premium:,.0f} $\n"
          f"🧭 الاتجاه (تقديري): {guess_side(price, quote)}\n"
          f"🕒 وقت التنفيذ (نيويورك): {t_str}\n"
          f"γ قاما: {gamma_txt}\n"
          f"════════════════════════\n\n"
          f"{calc_stars(distance)}\n"
          f"{calc_gems(price)}"
      )
      send_tg(msg)
      print(f"Sent: {symbol} | qty={qty} | price={price}", flush=True)

  _state["last_ns"] = scan_start_ns


@app.route("/")
def health():
  return "SPX Aaa Bot is running", 200


@app.route("/status")
def status():
  return (
      f"calls={_state['calls']}/{DAILY_BUDGET} | spx={_state['spx']} | "
      f"blocked={time.time() < _state['blocked_until']}",
      200,
  )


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
  print("BOT_LOOP_STARTED - صيد صفقات الحوت الفردية", flush=True)
  send_tg("✅ تم تشغيل خيط البوت على Render.")
  while True:
    try:
      scan_whale_flow()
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
