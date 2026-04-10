"""
核心分析：多交易所 OI 三个测试

测试 A: 密集期建仓检测 — 各交易所 OI 在密集期的变化
测试 B: 信号改进测试 — 合并 OI 能否提升 EMA+量 信号的命中率
测试 C: 交易所 OI 背离信号 — Binance↓Bybit↑ 是否有预测力

用法:
    python scripts/analyze_multi_oi.py
"""

import os
import sys
import json
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from scripts.utils import detect_tight_periods, identify_trends


def load_combined(symbol: str) -> pd.DataFrame:
    """加载处理后的合并数据"""
    path = os.path.join(config.DATA_DIR, "combined", f"{symbol}.csv")
    if not os.path.exists(path):
        return pd.DataFrame()
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    return df


def get_oi_exchanges(df: pd.DataFrame) -> list[str]:
    """获取数据中有哪些交易所的 OI"""
    return [c.replace("oi_", "") for c in df.columns
            if c.startswith("oi_") and not any(c.endswith(s) for s in
            ["_chg_24h", "_chg_7d", "_ratio", "_total"])]


# ============================================================
# 测试 A: 密集期建仓检测
# ============================================================

def test_a_accumulation(symbols: list[str]) -> dict:
    """
    对每个币种的 EMA 密集期，分析各交易所 OI 的变化

    核心问题：SIREN 等 Binance OI 下降的币，Bybit 是否在建仓？
    """
    print("\n" + "=" * 60)
    print("测试 A: 密集期各交易所 OI 建仓检测")
    print("=" * 60)

    results = {}

    for symbol in symbols:
        df = load_combined(symbol)
        if df.empty:
            continue

        exchanges = get_oi_exchanges(df)
        if not exchanges:
            print(f"  {symbol}: 无 OI 数据，跳过")
            continue

        # 找 EMA 密集期
        periods = detect_tight_periods(df, config.EMA_TIGHT_THRESHOLD, min_bars=30)
        if not periods:
            # 降低门槛再试
            periods = detect_tight_periods(df, config.EMA_TIGHT_THRESHOLD * 2, min_bars=20)

        if not periods:
            print(f"  {symbol}: 未检测到密集期")
            continue

        symbol_result = {"periods": [], "exchanges": exchanges}

        for p in periods:
            period_data = df.iloc[p["start_idx"]:p["end_idx"] + 1]
            period_result = {
                "start": str(p["start_time"]),
                "end": str(p["end_time"]),
                "duration_days": p["duration_bars"] * 4 / 24,
                "price_change": (period_data["close"].iloc[-1] / period_data["close"].iloc[0] - 1) * 100,
                "oi_changes": {},
            }

            # 各交易所 OI 变化
            for ex in exchanges:
                col = f"oi_{ex}"
                if col in period_data.columns:
                    oi_start = period_data[col].dropna().iloc[0] if not period_data[col].dropna().empty else None
                    oi_end = period_data[col].dropna().iloc[-1] if not period_data[col].dropna().empty else None
                    if oi_start and oi_start > 0 and oi_end:
                        change_pct = (oi_end / oi_start - 1) * 100
                        period_result["oi_changes"][ex] = {
                            "start": round(oi_start, 2),
                            "end": round(oi_end, 2),
                            "change_pct": round(change_pct, 1),
                        }

            # 合计 OI
            if "oi_total" in period_data.columns:
                total_start = period_data["oi_total"].dropna().iloc[0] if not period_data["oi_total"].dropna().empty else None
                total_end = period_data["oi_total"].dropna().iloc[-1] if not period_data["oi_total"].dropna().empty else None
                if total_start and total_start > 0 and total_end:
                    period_result["oi_changes"]["total"] = {
                        "start": round(total_start, 2),
                        "end": round(total_end, 2),
                        "change_pct": round((total_end / total_start - 1) * 100, 1),
                    }

            symbol_result["periods"].append(period_result)

        results[symbol] = symbol_result

        # 打印
        for p in symbol_result["periods"]:
            print(f"\n  {symbol} 密集期: {p['start'][:10]} → {p['end'][:10]} "
                  f"({p['duration_days']:.0f}天, 价格{p['price_change']:+.1f}%)")
            for ex, chg in p["oi_changes"].items():
                indicator = "📈" if chg["change_pct"] > 5 else ("📉" if chg["change_pct"] < -5 else "➡️")
                print(f"    {ex:>10}: {chg['change_pct']:+.1f}% {indicator}")

    # 汇总：Binance OI 降的币，其他交易所什么情况
    print("\n\n--- 关键发现 ---")
    binance_down = []
    binance_up = []
    for sym, res in results.items():
        for p in res["periods"]:
            binance_chg = p["oi_changes"].get("binance", {}).get("change_pct")
            if binance_chg is None:
                continue
            row = {"symbol": sym, "period": f"{p['start'][:10]}→{p['end'][:10]}",
                   "binance": binance_chg}
            for ex in ["bybit", "okx", "total"]:
                row[ex] = p["oi_changes"].get(ex, {}).get("change_pct", "N/A")

            if binance_chg < -5:
                binance_down.append(row)
            elif binance_chg > 5:
                binance_up.append(row)

    if binance_down:
        print(f"\nBinance OI 下降的密集期 ({len(binance_down)} 个):")
        print(f"  {'币种':<12} {'期间':<25} {'Binance':>10} {'Bybit':>10} {'OKX':>10} {'合计':>10}")
        for r in binance_down:
            print(f"  {r['symbol']:<12} {r['period']:<25} {r['binance']:>+10.1f}% "
                  f"{str(r.get('bybit', 'N/A')):>10} {str(r.get('okx', 'N/A')):>10} "
                  f"{str(r.get('total', 'N/A')):>10}")

    if binance_up:
        print(f"\nBinance OI 上升的密集期 ({len(binance_up)} 个):")
        print(f"  {'币种':<12} {'期间':<25} {'Binance':>10} {'Bybit':>10} {'OKX':>10} {'合计':>10}")
        for r in binance_up:
            print(f"  {r['symbol']:<12} {r['period']:<25} {r['binance']:>+10.1f}% "
                  f"{str(r.get('bybit', 'N/A')):>10} {str(r.get('okx', 'N/A')):>10} "
                  f"{str(r.get('total', 'N/A')):>10}")

    return results


# ============================================================
# 测试 B: 信号改进测试
# ============================================================

def test_b_signal_improvement(symbols: list[str]) -> dict:
    """
    对比命中率：
    - 基准: 纯 EMA+量 信号
    - 变体1: EMA+量 + Binance OI 过滤
    - 变体2: EMA+量 + 合并 OI 过滤
    - 变体3: EMA+量 + Bybit OI 过滤
    """
    print("\n" + "=" * 60)
    print("测试 B: 信号改进 — 合并 OI 能否提升命中率")
    print("=" * 60)

    # 收集所有趋势和信号
    all_trends = []
    all_signals = {"base": [], "binance_oi": [], "total_oi": [], "bybit_oi": []}

    for symbol in symbols:
        df = load_combined(symbol)
        if df.empty or "breakout_signal" not in df.columns:
            continue

        # 识别趋势
        trends = identify_trends(df, config.TREND_MIN_GAIN)
        for t in trends:
            t["symbol"] = symbol
        all_trends.extend(trends)

        # 基准信号
        base_signals = df.index[df["breakout_signal"]].tolist()
        for ts in base_signals:
            all_signals["base"].append({"symbol": symbol, "time": ts})

        # OI 过滤变体
        has_binance = "oi_binance_chg_24h" in df.columns
        has_total = "oi_total_chg_24h" in df.columns
        has_bybit = "oi_bybit_chg_24h" in df.columns

        for ts in base_signals:
            idx = df.index.get_loc(ts)
            row = df.iloc[idx]

            # Binance OI 增加
            if has_binance and row.get("oi_binance_chg_24h", 0) > 0:
                all_signals["binance_oi"].append({"symbol": symbol, "time": ts})

            # 合并 OI 增加
            if has_total and row.get("oi_total_chg_24h", 0) > 0:
                all_signals["total_oi"].append({"symbol": symbol, "time": ts})

            # Bybit OI 增加
            if has_bybit and row.get("oi_bybit_chg_24h", 0) > 0:
                all_signals["bybit_oi"].append({"symbol": symbol, "time": ts})

    # 计算每个策略的命中率
    results = {}
    print(f"\n总趋势数: {len(all_trends)}")

    for strategy_name, signals in all_signals.items():
        hits = 0
        for trend in all_trends:
            # 趋势前 30 天内是否有信号
            trend_start = trend["start_time"]
            lookback = pd.Timedelta(days=30)

            for sig in signals:
                if (sig["symbol"] == trend["symbol"] and
                    trend_start - lookback <= sig["time"] <= trend_start):
                    hits += 1
                    break

        hit_rate = hits / len(all_trends) * 100 if all_trends else 0
        results[strategy_name] = {
            "total_signals": len(signals),
            "trends_hit": hits,
            "total_trends": len(all_trends),
            "hit_rate": round(hit_rate, 1),
        }
        print(f"\n  {strategy_name:>15}: {len(signals)} 个信号, "
              f"命中 {hits}/{len(all_trends)} 波趋势 ({hit_rate:.1f}%)")

    # 额外测试：多种 OI 阈值
    print("\n\n--- OI 阈值扫描 ---")
    if any("oi_total_chg_24h" in load_combined(s).columns for s in symbols[:3]):
        for oi_threshold in [0, 0.05, 0.10, 0.15, 0.20]:
            hits = 0
            signal_count = 0
            for symbol in symbols:
                df = load_combined(symbol)
                if df.empty or "oi_total_chg_24h" not in df.columns:
                    continue

                filtered = df[
                    df["breakout_signal"] &
                    (df["oi_total_chg_24h"] > oi_threshold)
                ]
                signal_count += len(filtered)

                trends = identify_trends(df, config.TREND_MIN_GAIN)
                for t in trends:
                    for ts in filtered.index:
                        if t["start_time"] - pd.Timedelta(days=30) <= ts <= t["start_time"]:
                            hits += 1
                            break

            total_trends = len(all_trends)
            hr = hits / total_trends * 100 if total_trends else 0
            print(f"  OI 24h变化 > {oi_threshold:>5.0%}: {signal_count} 信号, "
                  f"命中 {hits}/{total_trends} ({hr:.1f}%)")

    return results


# ============================================================
# 测试 C: 交易所 OI 背离信号
# ============================================================

def test_c_exchange_divergence(symbols: list[str]) -> dict:
    """
    测试交易所间 OI 背离是否有预测力

    背离定义：Binance OI 24h 降 >5% 且 Bybit OI 24h 涨 >5%（或反过来）
    """
    print("\n" + "=" * 60)
    print("测试 C: 交易所 OI 背离信号")
    print("=" * 60)

    divergence_before_trend = 0
    divergence_no_trend = 0
    total_trends = 0
    total_non_trend_bars = 0

    details = []

    for symbol in symbols:
        df = load_combined(symbol)
        if df.empty:
            continue

        has_divergence = ("oi_binance_chg_24h" in df.columns and
                          "oi_bybit_chg_24h" in df.columns)
        if not has_divergence:
            continue

        # 背离条件：一个涨一个跌
        diverge = (
            ((df["oi_binance_chg_24h"] < -0.05) & (df["oi_bybit_chg_24h"] > 0.05)) |
            ((df["oi_binance_chg_24h"] > 0.05) & (df["oi_bybit_chg_24h"] < -0.05))
        )

        # 识别趋势
        trends = identify_trends(df, config.TREND_MIN_GAIN)
        total_trends += len(trends)

        # 标记趋势前 30 天
        is_pre_trend = pd.Series(False, index=df.index)
        for t in trends:
            start = t["start_time"]
            lookback = pd.Timedelta(days=30)
            mask = (df.index >= start - lookback) & (df.index <= start)
            is_pre_trend |= mask

        # 统计
        diverge_pre = (diverge & is_pre_trend).sum()
        diverge_non = (diverge & ~is_pre_trend).sum()
        divergence_before_trend += diverge_pre
        divergence_no_trend += diverge_non
        total_non_trend_bars += (~is_pre_trend).sum()

        if diverge_pre > 0 or diverge_non > 0:
            details.append({
                "symbol": symbol,
                "trends": len(trends),
                "diverge_pre_trend": int(diverge_pre),
                "diverge_no_trend": int(diverge_non),
            })

    # 计算 lift
    if total_trends > 0 and total_non_trend_bars > 0:
        pre_trend_rate = divergence_before_trend / total_trends if total_trends else 0
        non_trend_rate = divergence_no_trend / total_non_trend_bars if total_non_trend_bars else 0
        lift = pre_trend_rate / non_trend_rate if non_trend_rate > 0 else float('inf')
    else:
        lift = 0
        pre_trend_rate = 0
        non_trend_rate = 0

    print(f"\n  趋势前 30 天出现背离: {divergence_before_trend} 次")
    print(f"  非趋势时出现背离:     {divergence_no_trend} 次")
    print(f"  趋势前出现率:         {pre_trend_rate:.2%}")
    print(f"  非趋势出现率:         {non_trend_rate:.4%}")
    print(f"  Lift (预测力):        {lift:.2f}x")

    if lift > 2:
        print(f"\n  结论: 交易所 OI 背离有一定预测力 (lift={lift:.1f})")
    elif lift > 1:
        print(f"\n  结论: 交易所 OI 背离有微弱预测力 (lift={lift:.1f})")
    else:
        print(f"\n  结论: 交易所 OI 背离没有预测力 (lift={lift:.1f})")

    if details:
        print(f"\n  明细:")
        for d in details:
            print(f"    {d['symbol']:<12} 趋势{d['trends']}波, "
                  f"趋势前背离{d['diverge_pre_trend']}次, "
                  f"非趋势背离{d['diverge_no_trend']}次")

    return {
        "divergence_before_trend": divergence_before_trend,
        "divergence_no_trend": divergence_no_trend,
        "lift": round(lift, 2),
        "details": details,
    }


# ============================================================
# 主函数
# ============================================================

def main():
    os.makedirs(config.RESULTS_DIR, exist_ok=True)

    symbols = config.TRENDING_SYMBOLS

    # 检查数据
    available = []
    for s in symbols:
        path = os.path.join(config.DATA_DIR, "combined", f"{s}.csv")
        if os.path.exists(path):
            available.append(s)

    if not available:
        print("错误: data/combined/ 目录下没有数据文件")
        print("请先运行: python scripts/fetch_coinglass.py && python scripts/process_data.py")
        sys.exit(1)

    print(f"共 {len(available)} 个币种有数据\n")

    # 运行三个测试
    results = {}

    results["test_a"] = test_a_accumulation(available)
    results["test_b"] = test_b_signal_improvement(available)
    results["test_c"] = test_c_exchange_divergence(available)

    # 保存结果
    # 只保存可序列化的部分
    serializable = {
        "test_b": results["test_b"],
        "test_c": results["test_c"],
    }
    with open(os.path.join(config.RESULTS_DIR, "analysis_results.json"), "w") as f:
        json.dump(serializable, f, indent=2, default=str)

    print(f"\n\n{'=' * 60}")
    print("分析完成！结果保存在 results/analysis_results.json")
    print("=" * 60)


if __name__ == "__main__":
    main()
