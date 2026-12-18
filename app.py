import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from flask import Flask, jsonify, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
TW_TZ = timezone(timedelta(hours=8))

# 預設監控股票池（tse=上市, otc=上櫃，日後可直接在 GitHub 網頁編輯增減）
UNIVERSE = {
    "2330": "tse", "2454": "tse", "2308": "tse", "2317": "tse", "2382": "tse",
    "2383": "tse", "3653": "tse", "6669": "tse", "3443": "tse", "3661": "tse",
    "2368": "tse", "4958": "tse", "2313": "tse", "3017": "tse", "3231": "tse",
    "2303": "tse", "2891": "tse", "2409": "tse", "2344": "tse", "3481": "tse",
    "0050": "tse", "6510": "otc", "8299": "otc", "6640": "otc",
}

_CACHE = {"ts": 0.0, "payload": None}
CACHE_TTL_SEC = 5

app = Flask(__name__)


def parse_float(val, default=0.0) -> float:
    try:
        if val in (None, "", "-"):
            return default
        return float(val)
    except Exception:
        return default


def fetch_twse_realtime(stock_map: dict) -> list:
    ex_ch = "|".join(f"{mkt}_{sid}.tw" for sid, mkt in stock_map.items())
    url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
    params = {"ex_ch": ex_ch, "json": "1", "delay": "0", "_": int(time.time() * 1000)}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://mis.twse.com.tw/stock/fibest.jsp",
    }

    resp = requests.get(url, params=params, headers=headers, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    now_tw = datetime.now(TW_TZ)
    results = []
    for item in data.get("msgArray", []):
        sid = item.get("c", "").strip()
        if not sid:
            continue
        prev_close = parse_float(item.get("y"))
        price = parse_float(item.get("z"))
        if price <= 0:
            bids = str(item.get("b", "")).split("_")
            price = parse_float(bids[0]) if bids else 0.0
        if price <= 0:
            price = prev_close

        open_p = parse_float(item.get("o"), prev_close)
        high_p = parse_float(item.get("h"), price)
        low_p = parse_float(item.get("l"), price)
        vol_shares = int(parse_float(item.get("v")) * 1000)

        change = round(price - prev_close, 2) if prev_close > 0 else 0.0
        pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0

        # 簡易盤中規則狀態判斷
        mid_day = (high_p + low_p) / 2 if high_p > 0 and low_p > 0 else price
        if 1.5 <= pct <= 6.0 and price >= mid_day and price >= open_p:
            signal = "強勢突破"
        elif pct > 6.0:
            signal = "急漲防追高"
        elif pct <= -3.0:
            signal = "弱勢警戒"
        elif price >= open_p and pct > 0:
            signal = "多方控盤"
        else:
            signal = "區間觀察"

        d_raw = item.get("d", "")
        date_fmt = f"{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else now_tw.strftime("%m-%d")
        t_raw = item.get("t", "--:--:--")

        results.append({
            "id": sid,
            "name": item.get("n", sid),
            "price": price,
            "prev_close": prev_close,
            "change": change,
            "pct": pct,
            "volume": vol_shares,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "signal": signal,
            "time": f"{date_fmt} {t_raw}",
        })
    return results


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/quotes")
def api_quotes():
    now = time.time()
    if _CACHE["payload"] and (now - _CACHE["ts"] < CACHE_TTL_SEC):
        return jsonify(_CACHE["payload"])

    try:
        quotes = fetch_twse_realtime(UNIVERSE)
        up = sum(1 for q in quotes if q["change"] > 0)
        flat = sum(1 for q in quotes if q["change"] == 0)
        down = sum(1 for q in quotes if q["change"] < 0)

        payload = {
            "status": "ok",
            "updated_at": datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "summary": {"total": len(quotes), "up": up, "flat": flat, "down": down},
            "stocks": quotes,
        }
        _CACHE["ts"] = now
        _CACHE["payload"] = payload
        return jsonify(payload)
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
