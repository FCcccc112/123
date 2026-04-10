"""
数据处理：合并 OI + K线，计算技术指标

用法:
    python scripts/process_data.py

输入:
    data/{symbol}_oi.csv
    data/{symbol}_klines.csv

输出:
    data/combined/{symbol}.csv  — 包含所有指标的合并数据
"""

import os
import sys
import json
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from scripts.utils import calc_all_emas, calc_ema_spread, calc_volume_ratio


def load_and_merge(symbol: str) -> pd.DataFrame:
    """加载并合并 OI 和 K线数据"""
    oi_path = os.path.join(config.DATA_DIR, f"{symbol}_oi.csv")
    kline_path = os.path.join(config.DATA_DIR, f"{symbol}_klines.csv")

    if not os.path.exists(kline_path):
        print(f"  {symbol}: K线文件不存在，跳过")
        return pd.DataFrame()

    # 加载 K线
    klines = pd.read_csv(kline_path, index_col=0, parse_dates=True)
    for col in ["open", "high", "low", "close", "volume"]:
        if col in klines.columns:
            klines[col] = pd.to_numeric(klines[col], errors="coerce")

    # 加载 OI（如果存在）
    if os.path.exists(oi_path):
        oi = pd.read_csv(oi_path, index_col=0, parse_dates=True)
        for col in oi.columns:
            oi[col] = pd.to_numeric(oi[col], errors="coerce")
        # 合并（以 K线的时间轴为基准，OI 向前填充）
        df = klines.join(oi, how="left")
        # OI 可能有小的时间偏移，用 nearest merge 兜底
        if df[oi.columns[0]].isna().sum() > len(df) * 0.5:
            print(f"  {symbol}: OI 时间对齐不佳，尝试 merge_asof...")
            klines_reset = klines.reset_index()
            oi_reset = oi.reset_index()
            klines_reset.columns = ["timestamp"] + list(klines.columns)
            oi_reset.columns = ["timestamp"] + list(oi.columns)
            merged = pd.merge_asof(
                klines_reset.sort_values("timestamp"),
                oi_reset.sort_values("timestamp"),
                on="timestamp",
                tolerance=pd.Timedelta("2h"),
                direction="nearest",
            )
            merged = merged.set_index("timestamp")
            df = merged
    else:
        df = klines
        print(f"  {symbol}: 无 OI 数据，仅处理 K线")

    return df


def process_symbol(symbol: str) -> pd.DataFrame:
    """处理单个币种：计算所有技术指标"""
    df = load_and_merge(symbol)
    if df.empty:
        return df

    # 计算 EMA
    df = calc_all_emas(df, "close")

    # 计算 EMA spread
    df["ema_spread"] = calc_ema_spread(df)

    # 计算量比
    df["vol_ratio"] = calc_volume_ratio(df)

    # 计算 EMA 密集/发散状态
    df["is_tight"] = df["ema_spread"] < config.EMA_TIGHT_THRESHOLD
    df["is_diverging"] = df["ema_spread"] > 0.10

    # 计算价格相对 EMA200 的位置
    df["above_ema200"] = df["close"] > df["ema_200"]

    # 如果有 OI 数据，计算 OI 相关指标
    oi_cols = [c for c in df.columns if c.startswith("oi_")]
    if oi_cols:
        for col in oi_cols:
            # OI 24h 变化率（6根4H）
            df[f"{col}_chg_24h"] = df[col].pct_change(6)
            # OI 7d 变化率（42根4H）
            df[f"{col}_chg_7d"] = df[col].pct_change(42)
            # OI 相对 20 根均值的比值
            df[f"{col}_ratio"] = df[col] / df[col].rolling(20).mean()

        # 如果有多个交易所，计算 Bybit/Binance 比值
        if "oi_binance" in df.columns and "oi_bybit" in df.columns:
            # Bybit 占比
            total = df.get("oi_total", df["oi_binance"] + df["oi_bybit"])
            df["bybit_share"] = df["oi_bybit"] / total.replace(0, np.nan)
            # 交易所 OI 背离（Bybit 涨 Binance 跌，或反过来）
            df["oi_divergence"] = df["oi_bybit_chg_24h"] - df["oi_binance_chg_24h"]

    # 标记突破信号
    spread = df["ema_spread"]
    min_spread_30 = spread.rolling(30, min_periods=1).min()
    df["breakout_signal"] = (
        (min_spread_30 < config.EMA_TIGHT_THRESHOLD) &
        (spread > 0.10) &
        (df["vol_ratio"] > config.VOLUME_EXPANSION_THRESHOLD) &
        df["above_ema200"]
    )

    return df


def process_all():
    """处理所有币种"""
    combined_dir = os.path.join(config.DATA_DIR, "combined")
    os.makedirs(combined_dir, exist_ok=True)

    summary = {}

    for i, symbol in enumerate(config.TRENDING_SYMBOLS):
        print(f"[{i + 1}/{len(config.TRENDING_SYMBOLS)}] 处理 {symbol}...")
        df = process_symbol(symbol)

        if df.empty:
            print(f"  跳过")
            continue

        # 保存
        out_path = os.path.join(combined_dir, f"{symbol}.csv")
        df.to_csv(out_path)

        # 统计
        oi_cols = [c for c in df.columns if c.startswith("oi_") and not c.endswith(("chg_24h", "chg_7d", "ratio"))]
        exchanges = [c.replace("oi_", "") for c in oi_cols if c != "oi_total"]

        tight_bars = df["is_tight"].sum() if "is_tight" in df.columns else 0
        signals = df["breakout_signal"].sum() if "breakout_signal" in df.columns else 0

        summary[symbol] = {
            "rows": len(df),
            "date_range": f"{df.index[0]} → {df.index[-1]}",
            "exchanges": exchanges,
            "tight_bars": int(tight_bars),
            "tight_pct": f"{tight_bars / len(df) * 100:.1f}%",
            "breakout_signals": int(signals),
        }

        print(f"  {len(df)} 行, 交易所: {exchanges}, "
              f"密集期: {tight_bars} 根 ({tight_bars / len(df) * 100:.1f}%), "
              f"突破信号: {signals} 个")

    # 保存处理摘要
    with open(os.path.join(config.RESULTS_DIR, "process_summary.json"), "w") as f:
        json.dump(summary, f, indent=2, default=str)

    print(f"\n=== 数据处理完成 ===")
    print(f"处理了 {len(summary)} 个币种")
    print(f"结果保存在 {combined_dir}/")


if __name__ == "__main__":
    os.makedirs(config.RESULTS_DIR, exist_ok=True)
    process_all()
