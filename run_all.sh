#!/bin/bash
set -e

echo "=========================================="
echo "  多交易所 OI 分析 - 完整流程"
echo "=========================================="

# 确保在项目根目录
cd "$(dirname "$0")"

# 创建数据目录
mkdir -p data/combined results

echo ""
echo "[Step 1/4] 拉取数据 (Coinglass API)..."
echo "------------------------------------------"
python3 scripts/fetch_coinglass.py

echo ""
echo "[Step 2/4] 处理数据 (计算指标)..."
echo "------------------------------------------"
python3 scripts/process_data.py

echo ""
echo "[Step 3/4] 核心分析 (三个测试)..."
echo "------------------------------------------"
python3 scripts/analyze_multi_oi.py

echo ""
echo "[Step 4/4] 回测验证..."
echo "------------------------------------------"
python3 scripts/backtest_combined.py

echo ""
echo "=========================================="
echo "  全部完成！"
echo "  分析结果: results/analysis_results.json"
echo "  回测结果: results/backtest_results.json"
echo "=========================================="
