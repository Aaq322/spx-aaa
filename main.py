from flask import Flask
import os
app = Flask("app")
@app.route('/')
def home():
    return "Bot SPX-AAA is running"
port = int(os.environ.get('PORT', 10000))
app.run(host='0.0.0.0', port=port)
