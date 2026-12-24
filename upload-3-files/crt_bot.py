"""GitHub Actions mate GUI vagar no CRT scanner. Logic Q.py mathi j vaparay chhe."""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import Q

SYMBOL = os.environ.get("SYMBOL") or "XAU/USD"
TF = os.environ.get("TF") or "1H"              # 1H / 15m / 5m
MAX_AGE = timedelta(hours=2)                   # aathi junu box mokalvu nahi
STATE = "state/sent.json"                      # mokalela box ni yaadi (duplicate rokva)

CFG = {"tf": TF, "show_bull": True, "show_bear": True, "strict": False,
       "ignore_outside": True, "allow_outside_close": True, "use_window": False,
       "start_h": 18, "start_m": 0, "end_h": 8, "end_m": 0,
       "box_source": "Range Candle (previous)", "extend": 1}


def send_telegram(text: str):
    url = f"https://api.telegram.org/bot{os.environ['TG_TOKEN'].strip()}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"].strip(), "text": text}).encode()
    with urllib.request.urlopen(url, data=data, timeout=20):
        pass


def load_sent() -> list:
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save_sent(sent: list):
    os.makedirs("state", exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(sent[-500:], f)


def message(b: dict) -> str:
    name = "🟢 CRT Bull" if b["kind"] == "bull" else "🔴 CRT Bear"
    return (f"{name} | {SYMBOL} | {TF}\n"
            f"CRT કેન્ડલ: {b['time']:%d-%b %H:%M} IST\n"
            f"Box High: {b['high']:.2f}\n"
            f"Box Low: {b['low']:.2f}\n"
            f"Mid (50%): {b['mid']:.2f}\n"
            f"Box સમય: {b['bstart']:%H:%M} → {b['bend']:%H:%M}")


def main():
    if os.environ.get("TEST") == "true":
        send_telegram("✅ GitHub Actions થી Telegram connection બરાબર છે")

    df = Q.fetch_closed_candles(SYMBOL, TF)
    if df.empty:
        print("ડેટા ખાલી મળ્યો")
        return

    sent = load_sent()
    now = datetime.now(Q.TZ)
    delta = Q.TF_BOX[TF][1]
    count = 0
    for b in Q.find_boxes(df, CFG):
        key = f"{SYMBOL}|{TF}|{b['key']}"
        if key in sent or now - (b["time"] + delta) > MAX_AGE:
            continue
        send_telegram(message(b))
        sent.append(key)
        save_sent(sent)
        count += 1
    print(f"કેન્ડલ: {len(df)}, છેલ્લી: {df.index[-1]:%d-%b %H:%M} IST, નવા box મોકલ્યા: {count}")


if __name__ == "__main__":
    main()
