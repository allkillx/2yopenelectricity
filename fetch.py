"""
抓取 Open Electricity 过去 2 年的 demand + 各燃料类型 generation 历史数据。

- API key 从环境变量 OPENELECTRICITY_API_KEY 读取（在 GitHub Secrets 里配）
- 自动按 interval 限制分段
- 时间窗口默认取“现在往前 2 年”（Community 账号上限）
- 输出到 data/ 目录的 CSV

本地用法:
    export OPENELECTRICITY_API_KEY=xxxx
    python fetch.py
"""
import os
import sys
import time
import requests
import pandas as pd
from datetime import datetime, timedelta

API_KEY = os.environ.get("OPENELECTRICITY_API_KEY")
if not API_KEY:
    sys.exit("缺少环境变量 OPENELECTRICITY_API_KEY")

BASE = "https://api.openelectricity.org.au/v4"
HEADERS = {"Authorization": f"Bearer {API_KEY}"}

# ---- 可调参数 ----
NETWORK = os.environ.get("OE_NETWORK", "NEM")      # NEM 或 WEM
INTERVAL = os.environ.get("OE_INTERVAL", "1d")     # 5m / 1h / 1d / 1M ...
OUTDIR = "data"
# ------------------

# 每个 interval 单次允许的最大天数（官方限制，留一点余量）
MAX_DAYS = {"5m": 7, "1h": 30, "1d": 365, "7d": 365, "1M": 730, "1y": 3650}


def fetch_chunk(metrics, start, end, **extra):
    params = {
        "metrics": metrics,
        "interval": INTERVAL,
        "date_start": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "date_end": end.strftime("%Y-%m-%dT%H:%M:%S"),
        **extra,
    }
    r = requests.get(f"{BASE}/data/network/{NETWORK}", headers=HEADERS, params=params, timeout=60)
    if r.status_code == 400:
        # 多半是触碰到了 2 年历史窗口边界，跳过该段
        print(f"    [skip 400] {start.date()} -> {end.date()}: {r.text[:120]}")
        return []
    r.raise_for_status()
    return r.json()["data"]


def fetch_all(metrics, start, end, **extra):
    max_days = MAX_DAYS[INTERVAL]
    out = []
    cur = start
    while cur < end:
        chunk_end = min(cur + timedelta(days=max_days - 1), end)
        print(f"    {cur.date()} -> {chunk_end.date()}")
        out.extend(fetch_chunk(metrics, cur, chunk_end, **extra))
        cur = chunk_end + timedelta(days=1)
        time.sleep(0.3)
    return out


def to_dataframe(series_list):
    frames = []
    for ts in series_list:
        for res in ts.get("results", []):
            cols = res.get("columns", {}) or {}
            name = res.get("name") or cols.get("fueltech_group") or cols.get("network_region") or "value"
            df = pd.DataFrame(res["data"], columns=["time", name])
            df["time"] = pd.to_datetime(df["time"])
            frames.append(df.set_index("time"))
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, axis=1)
    # 同名列合并（不同 chunk 的同一序列）
    df = df.groupby(level=0, axis=1).first()
    return df.sort_index()


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    end = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    # 往前 2 年，再往里收 2 天，避开窗口边界的 400
    start = end - timedelta(days=730 - 2)

    print(f"网络={NETWORK} 粒度={INTERVAL}")
    print(f"区间 {start.date()} -> {end.date()}\n")

    print("[1/2] demand（按州）")
    demand = to_dataframe(fetch_all(["demand"], start, end, primary_grouping="network_region"))
    demand.to_csv(f"{OUTDIR}/demand_{NETWORK}_{INTERVAL}.csv")
    print(f"  -> {len(demand)} 行\n")

    print("[2/2] generation（按燃料类型）")
    gen = to_dataframe(fetch_all(["power"], start, end, secondary_grouping="fueltech_group"))
    gen.to_csv(f"{OUTDIR}/generation_{NETWORK}_{INTERVAL}.csv")
    print(f"  -> {len(gen)} 行\n")

    print("完成。")


if __name__ == "__main__":
    main()
