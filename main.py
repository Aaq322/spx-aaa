from flask import Flask
import os
import threading
import time
import requests

app = Flask("app")

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

@app.route('/')
def home():
    return "Bot SPX-AAA is running - Telegram connected"

def send_telegram(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("Missing BOT_TOKEN or CHAT_ID")
        return
    try:
        url = "https://api.telegram.org/bot" + BOT_TOKEN + "/sendMessage"
        data = {"chat_id": CHAT_ID, "text": message}
        requests.post(url, json=data, timeout=10)
        print("Telegram sent")
    except Exception as e:
        print("Telegram error")

def bot_loop():
    time.sleep(10)
    send_telegram("Bot SPX-AAA اشتغل - الرسالة تجي مثل الاتفاق")
    while True:
        print("Bot is alive...")
        time.sleep(60)
requests
threading.Thread(target=bot_loop, daemon=True).start()

port = int(os.environ.get('PORT', 10000))
app.run(host='0.0.0.0', port=port)
