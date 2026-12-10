from flask import Flask
import os
import threading
import time

app = Flask("app")

@app.route('/')
def home():
    return "Bot SPX-AAA is running"

def bot_loop():
    while True:
        print("Bot is alive...")
        time.sleep(60)

threading.Thread(target=bot_loop, daemon=True).start()

if name == "main":
    port = int(os.environ.get('PORT', 10000))
    app.run(host='0.0.0.0', port=port)
