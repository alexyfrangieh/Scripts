from flask import Flask
import pandas as pd

app = Flask(__name__)

@app.route("/")
def home():
    df = pd.read_csv("data.csv")
    return df.to_html()

if __name__ == "__main__":
    app.run(host='0.0.0.0', port=5050)
