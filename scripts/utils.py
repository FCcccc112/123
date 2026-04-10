"""工具函数：EMA计算、信号检测、趋势识别"""

import numpy as np
import pandas as pd


def calc_ema(series: pd.Series, period: int) -> pd.Series:
    """计算 EMA"""
    return series.ewm(span=period, adjust=False).mean()


def calc_all_emas(df: pd.DataFrame, price_col: str = "close") -> pd.DataFrame:
    """计算 EMA(7,25,99,200) 并添加到 DataFrame"""
    for p in [7, 25, 99, 200]:
        df[f"ema_{p}"] = calc_ema(df[price_col], p)
    return df


def calc_ema_spread(df: pd.DataFrame) -> pd.Series:
    """
    计算 EMA spread（归一化的均线发散度）
    spread = (max(ema) - min(ema)) / close
    值越小表示均线越密集
    """
    ema_cols = [f"ema_{p}" for p in [7, 25, 99, 200]]
    ema_max = df[ema_cols].max(axis=1)
    ema_min = df[ema_cols].min(axis=1)
    return (ema_max - ema_min) / df["close"]


def calc_volume_ratio(df: pd.DataFrame, window: int = 20) -> pd.Series:
    """计算成交量相对 MA20 的比值"""
    vol_ma = df["volume"].rolling(window).mean()
    return df["volume"] / vol_ma


def detect_tight_periods(df: pd.DataFrame, threshold: float = 0.05,
                         min_bars: int = 30) -> list[dict]:
    """
    检测 EMA 密集期

    Args:
        threshold: spread 低于此值视为密集
        min_bars: 最少持续根数（4H 的 30 根 = 5天）

    Returns:
        list of {start_idx, end_idx, start_time, end_time, duration_bars}
    """
    is_tight = df["ema_spread"] < threshold
    periods = []
    start = None

    for i in range(len(df)):
        if is_tight.iloc[i] and start is None:
            start = i
        elif not is_tight.iloc[i] and start is not None:
            if i - start >= min_bars:
                periods.append({
                    "start_idx": start,
                    "end_idx": i - 1,
                    "start_time": df.index[start],
                    "end_time": df.index[i - 1],
                    "duration_bars": i - start,
                })
            start = None

    # 处理末尾还在密集期的情况
    if start is not None and len(df) - start >= min_bars:
        periods.append({
            "start_idx": start,
            "end_idx": len(df) - 1,
            "start_time": df.index[start],
            "end_time": df.index[-1],
            "duration_bars": len(df) - start,
        })

    return periods


def detect_breakout_signals(df: pd.DataFrame,
                            tight_threshold: float = 0.05,
                            diverge_threshold: float = 0.10,
                            vol_threshold: float = 1.5) -> pd.Series:
    """
    检测 EMA 密集→发散 + 放量 的突破信号

    条件：
    1. 前 N 根中有 EMA 密集期（spread < tight_threshold）
    2. 当前 spread 从密集变为发散（> diverge_threshold）
    3. 成交量放大（vol_ratio > vol_threshold）

    Returns:
        Boolean Series，True = 信号触发
    """
    spread = df["ema_spread"]
    vol_ratio = df["vol_ratio"]

    # 过去 30 根（5天）内的最小 spread
    min_spread_30 = spread.rolling(30).min()

    signal = (
        (min_spread_30 < tight_threshold) &  # 近期有密集
        (spread > diverge_threshold) &        # 当前发散
        (vol_ratio > vol_threshold) &          # 放量
        (df["close"] > df["ema_200"])          # 价格在 EMA200 上方
    )

    return signal


def identify_trends(df: pd.DataFrame, min_gain: float = 0.30,
                    lookforward: int = 90) -> list[dict]:
    """
    识别趋势行情（30%+ 涨幅）

    Args:
        min_gain: 最小涨幅比例
        lookforward: 向前看的根数（4H 的 90 根 = 15天）

    Returns:
        list of {start_idx, start_time, peak_idx, peak_time, gain}
    """
    trends = []
    i = 0
    while i < len(df) - lookforward:
        future_prices = df["close"].iloc[i:i + lookforward]
        peak_price = future_prices.max()
        current_price = df["close"].iloc[i]
        gain = (peak_price - current_price) / current_price

        if gain >= min_gain:
            peak_idx = future_prices.idxmax()
            peak_pos = df.index.get_loc(peak_idx)
            trends.append({
                "start_idx": i,
                "start_time": df.index[i],
                "peak_idx": peak_pos,
                "peak_time": peak_idx,
                "gain": gain,
            })
            # 跳过这波趋势避免重复计数
            i = peak_pos + 1
        else:
            i += 1

    return trends


def calc_oi_change(oi_series: pd.Series, window: int = 6) -> pd.Series:
    """计算 OI 变化率（默认 24h = 6根4H）"""
    return oi_series.pct_change(window)


def calc_oi_by_exchange(df: pd.DataFrame) -> dict:
    """
    从合并数据中提取各交易所 OI

    期望列名格式: oi_binance, oi_bybit, oi_okx, oi_total
    """
    exchanges = {}
    for col in df.columns:
        if col.startswith("oi_"):
            exchange = col.replace("oi_", "")
            exchanges[exchange] = df[col]
    return exchanges
