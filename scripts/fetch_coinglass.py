"""
从 Coinglass API 拉取多交易所 OI + Klines 数据

用法:
    python scripts/fetch_coinglass.py

输出:
    data/{symbol}_oi.csv     — 各交易所 OI 明细 + 合计
    data/{symbol}_klines.csv — 4H K线数据
"""

import os
import sys
import time
import json
import requests
import pandas as pd
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config


def coinglass_request(endpoint: str, params: dict = None) -> dict:
    """调用 Coinglass API，自动处理限速和错误"""
    url = f"{config.COINGLASS_BASE_URL}{endpoint}"
    headers = {
        "accept": "application/json",
        "CG-API-KEY": config.COINGLASS_API_KEY,
    }

    for attempt in range(3):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 2 ** (attempt + 1)
                print(f"  限速，等待 {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != "0" and data.get("success") is not True:
                print(f"  API 错误: {data.get('msg', data)}")
                return None
            time.sleep(config.API_RATE_LIMIT_SLEEP)
            return data
        except requests.exceptions.RequestException as e:
            print(f"  请求失败 (attempt {attempt + 1}): {e}")
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))

    return None


def fetch_oi_history(symbol: str, interval: str = "h4") -> pd.DataFrame:
    """
    拉取指定币种的多交易所 OI 历史数据

    Coinglass API: /api/pro/v1/futures/openInterest/ohlc-history
    或者: /api/pro/v1/futures/openInterest/chart

    返回 DataFrame 列: timestamp, oi_binance, oi_bybit, oi_okx, ..., oi_total
    """
    print(f"  拉取 {symbol} OI 数据...")

    # 尝试聚合 OI 端点（按交易所拆分）
    # Coinglass v3 API: /api/pro/v1/futures/openInterest/ohlc-aggregated-history
    params = {
        "symbol": symbol,
        "interval": interval,
        "startTime": config.START_TIME,
        "endTime": config.END_TIME,
    }

    # 方案1: 尝试 aggregated OI history (含各交易所明细)
    data = coinglass_request(
        "/api/pro/v1/futures/openInterest/ohlc-aggregated-history",
        params
    )

    if data and data.get("data"):
        return _parse_aggregated_oi(data["data"], symbol)

    # 方案2: 尝试 OI chart 端点
    data = coinglass_request(
        "/api/pro/v1/futures/openInterest/chart",
        {"symbol": symbol, "interval": interval}
    )

    if data and data.get("data"):
        return _parse_oi_chart(data["data"], symbol)

    # 方案3: 尝试 v2/v3 端点格式
    for endpoint in [
        "/api/pro/v2/futures/openInterest/ohlc-aggregated-history",
        "/api/pro/v1/futures/open-interest-aggregated-ohlc",
    ]:
        data = coinglass_request(endpoint, params)
        if data and data.get("data"):
            return _parse_aggregated_oi(data["data"], symbol)

    print(f"  警告: {symbol} OI 数据拉取失败，所有端点都无数据")
    return pd.DataFrame()


def _parse_aggregated_oi(raw_data: dict | list, symbol: str) -> pd.DataFrame:
    """
    解析聚合 OI 数据（含各交易所明细）

    Coinglass 的返回格式可能是:
    1) {"dataMap": {"Binance": [...], "Bybit": [...]}, "dateList": [...]}
    2) [{"t": timestamp, "exchanges": {"Binance": val, ...}}]
    3) 其他变体
    """
    # 格式1: dataMap + dateList
    if isinstance(raw_data, dict) and "dataMap" in raw_data:
        date_list = raw_data.get("dateList", [])
        data_map = raw_data["dataMap"]

        rows = []
        for i, ts in enumerate(date_list):
            row = {"timestamp": ts}
            total = 0
            for exchange, values in data_map.items():
                if i < len(values):
                    val = values[i] if values[i] is not None else 0
                    row[f"oi_{exchange.lower()}"] = val
                    total += val
            row["oi_total"] = total
            rows.append(row)

        df = pd.DataFrame(rows)
        if not df.empty:
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            df = df.set_index("timestamp").sort_index()
        return df

    # 格式2: 列表格式
    if isinstance(raw_data, list):
        rows = []
        for item in raw_data:
            ts = item.get("t") or item.get("timestamp") or item.get("time")
            row = {"timestamp": ts}

            # 可能有 exchanges 子对象
            exchanges = item.get("exchanges", item.get("exchangeList", {}))
            if isinstance(exchanges, dict):
                total = 0
                for ex, val in exchanges.items():
                    v = val if isinstance(val, (int, float)) else val.get("openInterest", 0)
                    row[f"oi_{ex.lower()}"] = v
                    total += v
                row["oi_total"] = total
            else:
                # 扁平格式
                row["oi_total"] = item.get("openInterest") or item.get("oi") or item.get("o", 0)

            rows.append(row)

        df = pd.DataFrame(rows)
        if not df.empty:
            # 时间戳可能是秒或毫秒
            ts_col = df["timestamp"]
            if ts_col.max() > 1e12:
                df["timestamp"] = pd.to_datetime(ts_col, unit="ms", utc=True)
            else:
                df["timestamp"] = pd.to_datetime(ts_col, unit="s", utc=True)
            df = df.set_index("timestamp").sort_index()
        return df

    print(f"  未识别的 OI 数据格式: {type(raw_data)}")
    if isinstance(raw_data, dict):
        print(f"  keys: {list(raw_data.keys())[:10]}")
    return pd.DataFrame()


def _parse_oi_chart(raw_data: dict | list, symbol: str) -> pd.DataFrame:
    """解析 OI chart 端点数据"""
    return _parse_aggregated_oi(raw_data, symbol)


def fetch_klines(symbol: str, interval: str = "h4") -> pd.DataFrame:
    """
    拉取 4H K线数据

    Coinglass API 或直接从 Binance 拉
    """
    print(f"  拉取 {symbol} K线数据...")

    # 尝试 Coinglass kline 端点
    params = {
        "symbol": symbol,
        "interval": interval,
        "startTime": config.START_TIME,
        "endTime": config.END_TIME,
    }

    data = coinglass_request("/api/pro/v1/futures/kline/chart", params)
    if data and data.get("data"):
        return _parse_klines(data["data"])

    # 备选: 直接调 Binance API
    print(f"  Coinglass K线失败，尝试 Binance API...")
    return _fetch_binance_klines(symbol, interval)


def _parse_klines(raw_data: dict | list) -> pd.DataFrame:
    """解析 K线数据"""
    if isinstance(raw_data, dict):
        # 格式: {"t": [...], "o": [...], "h": [...], "l": [...], "c": [...], "v": [...]}
        if "t" in raw_data:
            df = pd.DataFrame({
                "timestamp": raw_data["t"],
                "open": raw_data.get("o", []),
                "high": raw_data.get("h", []),
                "low": raw_data.get("l", []),
                "close": raw_data.get("c", []),
                "volume": raw_data.get("v", []),
            })
        else:
            print(f"  未识别的 K线格式 (dict keys): {list(raw_data.keys())[:10]}")
            return pd.DataFrame()
    elif isinstance(raw_data, list):
        # 格式: [{t, o, h, l, c, v}, ...]
        df = pd.DataFrame(raw_data)
        col_map = {"t": "timestamp", "o": "open", "h": "high", "l": "low",
                    "c": "close", "v": "volume"}
        df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})
    else:
        return pd.DataFrame()

    if df.empty:
        return df

    # 转换时间戳
    ts = df["timestamp"]
    if ts.max() > 1e12:
        df["timestamp"] = pd.to_datetime(ts, unit="ms", utc=True)
    else:
        df["timestamp"] = pd.to_datetime(ts, unit="s", utc=True)

    df = df.set_index("timestamp").sort_index()

    # 确保数值类型
    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


def _fetch_binance_klines(symbol: str, interval: str = "h4") -> pd.DataFrame:
    """直接从 Binance 拉 K线作为备选"""
    binance_interval = "4h"  # Binance 用 "4h" 不是 "h4"
    binance_symbol = f"{symbol}USDT"

    all_data = []
    start_ms = config.START_TIME * 1000
    end_ms = config.END_TIME * 1000
    limit = 1500  # Binance 每次最多 1500 根

    while start_ms < end_ms:
        url = "https://fapi.binance.com/fapi/v1/klines"
        params = {
            "symbol": binance_symbol,
            "interval": binance_interval,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": limit,
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"  Binance K线拉取失败: {e}")
            break

        if not data:
            break

        for candle in data:
            all_data.append({
                "timestamp": candle[0],
                "open": float(candle[1]),
                "high": float(candle[2]),
                "low": float(candle[3]),
                "close": float(candle[4]),
                "volume": float(candle[5]),
            })

        # 下一批从最后一根的下一毫秒开始
        start_ms = data[-1][0] + 1
        time.sleep(0.2)

    if not all_data:
        return pd.DataFrame()

    df = pd.DataFrame(all_data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("timestamp").sort_index()
    return df


def fetch_all_symbols():
    """拉取所有配置币种的数据"""
    os.makedirs(config.DATA_DIR, exist_ok=True)

    success = []
    failed = []

    for i, symbol in enumerate(config.TRENDING_SYMBOLS):
        print(f"\n[{i + 1}/{len(config.TRENDING_SYMBOLS)}] 处理 {symbol}...")

        # 拉 OI
        oi_df = fetch_oi_history(symbol)
        if not oi_df.empty:
            oi_path = os.path.join(config.DATA_DIR, f"{symbol}_oi.csv")
            oi_df.to_csv(oi_path)
            print(f"  OI: {len(oi_df)} 行, 交易所: {[c for c in oi_df.columns if c.startswith('oi_')]}")
        else:
            print(f"  OI: 无数据!")

        # 拉 K线
        kline_df = fetch_klines(symbol)
        if not kline_df.empty:
            kline_path = os.path.join(config.DATA_DIR, f"{symbol}_klines.csv")
            kline_df.to_csv(kline_path)
            print(f"  K线: {len(kline_df)} 行, {kline_df.index[0]} → {kline_df.index[-1]}")
        else:
            print(f"  K线: 无数据!")

        if not oi_df.empty and not kline_df.empty:
            success.append(symbol)
        else:
            failed.append(symbol)

    print(f"\n=== 数据拉取完成 ===")
    print(f"成功: {len(success)} 个币种")
    print(f"失败: {len(failed)} 个币种 {failed}")

    # 保存拉取结果摘要
    summary = {
        "fetch_time": datetime.now(timezone.utc).isoformat(),
        "success": success,
        "failed": failed,
        "total_symbols": len(config.TRENDING_SYMBOLS),
    }
    with open(os.path.join(config.DATA_DIR, "fetch_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)


def debug_api():
    """调试模式：测试 API 连通性和返回格式"""
    print("=== Coinglass API 调试 ===")

    if not config.COINGLASS_API_KEY:
        print("错误: 请先在 config.py 中设置 COINGLASS_API_KEY")
        return

    # 测试1: 检查 API key 有效性
    print("\n1. 测试 API key...")
    data = coinglass_request("/api/pro/v1/futures/openInterest/ohlc-aggregated-history", {
        "symbol": "BTC",
        "interval": "h4",
    })
    if data:
        print(f"  OK! 返回 keys: {list(data.keys()) if isinstance(data, dict) else type(data)}")
        if isinstance(data.get("data"), dict):
            print(f"  data keys: {list(data['data'].keys())[:10]}")
        elif isinstance(data.get("data"), list):
            print(f"  data 长度: {len(data['data'])}")
            if data["data"]:
                print(f"  第一条: {json.dumps(data['data'][0], default=str)[:200]}")
    else:
        print("  失败!")

    # 测试2: 用小币种测试
    print(f"\n2. 测试小币种 (SIREN)...")
    data = coinglass_request("/api/pro/v1/futures/openInterest/ohlc-aggregated-history", {
        "symbol": "SIREN",
        "interval": "h4",
    })
    if data:
        print(f"  OK! 返回格式同上")
        if data.get("data"):
            result = data["data"]
            if isinstance(result, dict):
                print(f"  data keys: {list(result.keys())[:10]}")
                # 查看有哪些交易所
                if "dataMap" in result:
                    print(f"  交易所: {list(result['dataMap'].keys())}")
            elif isinstance(result, list) and result:
                print(f"  第一条: {json.dumps(result[0], default=str)[:200]}")
    else:
        print(f"  SIREN 无数据（可能 Coinglass 没收录）")

    # 测试3: K线端点
    print(f"\n3. 测试 K线端点...")
    data = coinglass_request("/api/pro/v1/futures/kline/chart", {
        "symbol": "BTC",
        "interval": "h4",
    })
    if data:
        print(f"  OK!")
    else:
        print(f"  K线端点不可用，将使用 Binance 备选")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--debug":
        debug_api()
    else:
        if not config.COINGLASS_API_KEY:
            print("错误: 请先在 config.py 中设置 COINGLASS_API_KEY")
            print("提示: 先运行 python scripts/fetch_coinglass.py --debug 测试 API")
            sys.exit(1)
        fetch_all_symbols()
