"""
回测：对比基准(EMA+量) vs 增强(EMA+量+多交易所OI)

用法:
    python scripts/backtest_combined.py
"""

import os
import sys
import json
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from scripts.utils import identify_trends


def simulate_trade(df: pd.DataFrame, entry_idx: int,
                   hard_stop: float = 0.20,
                   trailing_stop: float = 0.15,
                   max_bars: int = 90) -> dict:
    """
    模拟单笔交易

    Args:
        entry_idx: 入场K线的整数位置
        hard_stop: 硬止损比例 (0.20 = 亏20%平仓)
        trailing_stop: 追踪止盈回撤比例
        max_bars: 最大持仓根数

    Returns:
        dict with entry_price, exit_price, return_pct, exit_reason, bars_held
    """
    entry_price = df["close"].iloc[entry_idx]
    peak_price = entry_price
    exit_price = entry_price
    exit_reason = "timeout"
    bars_held = 0

    for i in range(entry_idx + 1, min(entry_idx + max_bars, len(df))):
        bars_held += 1
        high = df["high"].iloc[i]
        low = df["low"].iloc[i]
        close = df["close"].iloc[i]

        peak_price = max(peak_price, high)

        # 硬止损
        if low <= entry_price * (1 - hard_stop):
            exit_price = entry_price * (1 - hard_stop)
            exit_reason = "hard_stop"
            break

        # 追踪止盈（只在有利润时激活）
        if peak_price > entry_price * 1.05:  # 至少 5% 利润才激活
            trail_level = peak_price * (1 - trailing_stop)
            if low <= trail_level:
                exit_price = trail_level
                exit_reason = "trailing_stop"
                break

        exit_price = close

    return_pct = (exit_price / entry_price - 1) * 100
    return {
        "entry_price": round(entry_price, 6),
        "exit_price": round(exit_price, 6),
        "return_pct": round(return_pct, 2),
        "exit_reason": exit_reason,
        "bars_held": bars_held,
        "peak_price": round(peak_price, 6),
    }


def run_backtest(strategy_name: str, signals: list[dict],
                 leverage: float = 1.0,
                 initial_capital: float = 1000) -> dict:
    """
    运行回测

    Args:
        strategy_name: 策略名
        signals: list of {symbol, time, df_idx} 信号列表
        leverage: 杠杆倍数
        initial_capital: 初始资金

    Returns:
        回测结果字典
    """
    capital = initial_capital
    trades = []
    equity_curve = [capital]

    # 按时间排序信号
    signals_sorted = sorted(signals, key=lambda x: x["time"])

    for sig in signals_sorted:
        if capital <= 0:
            break

        symbol = sig["symbol"]
        df = sig["df"]
        entry_idx = sig["entry_idx"]

        # 每笔固定投入当前资金的 20%（分散风险）
        position_size = capital * 0.2

        trade = simulate_trade(
            df, entry_idx,
            hard_stop=config.BACKTEST_HARD_STOP,
            trailing_stop=config.BACKTEST_TRAILING_STOP,
        )

        # 计算盈亏（含杠杆）
        pnl = position_size * (trade["return_pct"] / 100) * leverage
        capital += pnl
        equity_curve.append(capital)

        trade.update({
            "symbol": symbol,
            "entry_time": str(sig["time"]),
            "position_size": round(position_size, 2),
            "pnl": round(pnl, 2),
            "capital_after": round(capital, 2),
        })
        trades.append(trade)

    # 统计
    if not trades:
        return {"strategy": strategy_name, "error": "no trades"}

    returns = [t["return_pct"] for t in trades]
    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r <= 0]

    # 最大回撤
    equity = pd.Series(equity_curve)
    peak = equity.cummax()
    drawdown = (equity - peak) / peak
    max_drawdown = drawdown.min() * 100

    # 按月统计
    monthly = {}
    for t in trades:
        month = t["entry_time"][:7]
        if month not in monthly:
            monthly[month] = {"trades": 0, "pnl": 0, "wins": 0}
        monthly[month]["trades"] += 1
        monthly[month]["pnl"] += t["pnl"]
        if t["return_pct"] > 0:
            monthly[month]["wins"] += 1

    # 按出场原因统计
    exit_stats = {}
    for t in trades:
        reason = t["exit_reason"]
        if reason not in exit_stats:
            exit_stats[reason] = {"count": 0, "avg_return": 0, "returns": []}
        exit_stats[reason]["count"] += 1
        exit_stats[reason]["returns"].append(t["return_pct"])
    for reason in exit_stats:
        rets = exit_stats[reason]["returns"]
        exit_stats[reason]["avg_return"] = round(np.mean(rets), 2)
        exit_stats[reason]["win_rate"] = round(sum(1 for r in rets if r > 0) / len(rets) * 100, 1)
        del exit_stats[reason]["returns"]

    gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    pf = gross_profit / gross_loss if gross_loss > 0 else float('inf')

    result = {
        "strategy": strategy_name,
        "total_trades": len(trades),
        "win_rate": round(len(wins) / len(trades) * 100, 1),
        "avg_return": round(np.mean(returns), 2),
        "total_pnl": round(capital - initial_capital, 2),
        "total_return_pct": round((capital / initial_capital - 1) * 100, 1),
        "profit_factor": round(pf, 2),
        "max_drawdown": round(max_drawdown, 1),
        "final_capital": round(capital, 2),
        "avg_bars_held": round(np.mean([t["bars_held"] for t in trades]), 1),
        "exit_stats": exit_stats,
        "monthly": monthly,
        "trades": trades,
    }

    return result


def collect_signals(symbols: list[str], strategy: str = "base") -> list[dict]:
    """收集指定策略的信号"""
    signals = []

    for symbol in symbols:
        path = os.path.join(config.DATA_DIR, "combined", f"{symbol}.csv")
        if not os.path.exists(path):
            continue

        df = pd.read_csv(path, index_col=0, parse_dates=True)

        if "breakout_signal" not in df.columns:
            continue

        if strategy == "base":
            mask = df["breakout_signal"]
        elif strategy == "binance_oi":
            mask = df["breakout_signal"] & (df.get("oi_binance_chg_24h", pd.Series(0, index=df.index)) > 0)
        elif strategy == "total_oi":
            mask = df["breakout_signal"] & (df.get("oi_total_chg_24h", pd.Series(0, index=df.index)) > 0)
        elif strategy == "bybit_oi":
            mask = df["breakout_signal"] & (df.get("oi_bybit_chg_24h", pd.Series(0, index=df.index)) > 0)
        elif strategy == "divergence":
            # 背离：Bybit 涨 + Binance 跌
            mask = (df["breakout_signal"] &
                    (df.get("oi_bybit_chg_24h", pd.Series(0, index=df.index)) > 0.03) &
                    (df.get("oi_binance_chg_24h", pd.Series(0, index=df.index)) < -0.03))
        else:
            continue

        for idx_label in df.index[mask]:
            idx_pos = df.index.get_loc(idx_label)
            signals.append({
                "symbol": symbol,
                "time": idx_label,
                "entry_idx": idx_pos,
                "df": df,
            })

    return signals


def print_result(result: dict):
    """打印回测结果"""
    if "error" in result:
        print(f"\n  {result['strategy']}: {result['error']}")
        return

    print(f"\n  {'─' * 50}")
    print(f"  策略: {result['strategy']}")
    print(f"  {'─' * 50}")
    print(f"  交易数: {result['total_trades']}")
    print(f"  胜率:   {result['win_rate']}%")
    print(f"  PF:     {result['profit_factor']}")
    print(f"  总收益: ${result['total_pnl']:+.0f} ({result['total_return_pct']:+.1f}%)")
    print(f"  最大回撤: {result['max_drawdown']:.1f}%")
    print(f"  平均持仓: {result['avg_bars_held']:.0f} 根 ({result['avg_bars_held'] * 4:.0f}h)")

    print(f"\n  出场方式:")
    for reason, stats in result["exit_stats"].items():
        print(f"    {reason:<16} {stats['count']}笔, "
              f"胜率{stats['win_rate']}%, 平均{stats['avg_return']:+.1f}%")

    print(f"\n  月度表现:")
    for month, stats in sorted(result["monthly"].items()):
        wr = stats["wins"] / stats["trades"] * 100 if stats["trades"] else 0
        print(f"    {month}: {stats['trades']}笔, "
              f"${stats['pnl']:+.0f}, 胜率{wr:.0f}%")


def main():
    os.makedirs(config.RESULTS_DIR, exist_ok=True)

    symbols = config.TRENDING_SYMBOLS

    print("=" * 60)
    print("回测对比：基准 vs OI 增强策略")
    print(f"配置: ${config.BACKTEST_INITIAL_CAPITAL}, "
          f"{config.BACKTEST_LEVERAGE}x 杠杆, "
          f"止损{config.BACKTEST_HARD_STOP:.0%}, "
          f"追踪{config.BACKTEST_TRAILING_STOP:.0%}")
    print("=" * 60)

    strategies = ["base", "binance_oi", "total_oi", "bybit_oi", "divergence"]
    results = {}

    for strategy in strategies:
        print(f"\n收集 {strategy} 信号...")
        signals = collect_signals(symbols, strategy)
        print(f"  {len(signals)} 个信号")

        if signals:
            result = run_backtest(
                strategy,
                signals,
                leverage=config.BACKTEST_LEVERAGE,
                initial_capital=config.BACKTEST_INITIAL_CAPITAL,
            )
            results[strategy] = result
            print_result(result)
        else:
            results[strategy] = {"strategy": strategy, "error": "no signals"}
            print(f"  无信号，跳过")

    # 对比表格
    print(f"\n\n{'=' * 60}")
    print("策略对比汇总")
    print(f"{'=' * 60}")
    print(f"  {'策略':<16} {'交易数':>6} {'胜率':>6} {'PF':>6} {'收益':>10} {'回撤':>8}")
    print(f"  {'─' * 54}")

    for name, r in results.items():
        if "error" in r:
            print(f"  {name:<16} {'N/A':>6}")
        else:
            print(f"  {name:<16} {r['total_trades']:>6} "
                  f"{r['win_rate']:>5.1f}% {r['profit_factor']:>5.2f} "
                  f"${r['total_pnl']:>+8.0f} {r['max_drawdown']:>7.1f}%")

    # 保存结果（去掉 df 引用）
    save_results = {}
    for name, r in results.items():
        save_r = {k: v for k, v in r.items() if k != "trades"}
        if "trades" in r:
            save_r["trades"] = [{k: v for k, v in t.items() if k != "df"} for t in r["trades"]]
        save_results[name] = save_r

    with open(os.path.join(config.RESULTS_DIR, "backtest_results.json"), "w") as f:
        json.dump(save_results, f, indent=2, default=str)

    print(f"\n结果保存在 results/backtest_results.json")


if __name__ == "__main__":
    main()
