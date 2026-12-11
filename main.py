import os
import threading
import time
from flask import Flask
import requests

app = Flask(__name__)

MASSIVE_KEY = os.getenv("MASSIVE_API_KEY", "").strip()
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()

MIN_PRICE = 1.0
MIN_VOL = 500
POLL_SECONDS = 20
MAX_FAILS = 150

_bot_started = False
_bot_lock = threading.Lock()


def send_tg(msg: str):
  if not BOT_TOKEN or not CHANNEL_ID:
    print(
        "TG_CONFIG_MISSING: BOT_TOKEN or CHANNEL_ID is empty",
        flush=True,
    )
    return
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  try:
    r = requests.post(
        url, json={"chat_id": CHANNEL_ID, "text": msg}, timeout=15
    )
    print(f"TG_RESPONSE: {r.status_code} | {r.text}", flush=True)
  except Exception as e:
    print(f"TG_SEND_ERROR: {e}", flush=True)


@app.route("/")
def health():
  return "SPX Flow Bot is running", 200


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
  print("BOT_LOOP_STARTED", flush=True)
  send_tg("✅ بدء تشغيل خيط البوت على Render.")

  fails = 0
  while True:
    try:
      # ضع هنا كود جلب بيانات SPX/SPXW من MASSIVE_KEY وفلترة الصفقات وإرسال التنبيهات عبر send_tg(msg)
      # مثال:
      # if not MASSIVE_KEY:
      #     print("MASSIVE_API_KEY is missing", flush=True)

      fails = 0
      time.sleep(POLL_SECONDS)
    except Exception as e:
      fails += 1
      print(f"BOT_LOOP_ERROR ({fails}): {e}", flush=True)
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
