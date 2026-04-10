#!/bin/bash
set -e

echo "=== 多交易所 OI 分析工具包 - 环境安装 ==="

# 检测 Python3
if ! command -v python3 &> /dev/null; then
    echo "Python3 未找到，尝试通过 Homebrew 安装..."
    if ! command -v brew &> /dev/null; then
        echo "Homebrew 未找到，请先安装: https://brew.sh"
        exit 1
    fi
    brew install python3
fi

echo "Python3 版本: $(python3 --version)"

# 创建虚拟环境
if [ ! -d "venv" ]; then
    echo "创建虚拟环境..."
    python3 -m venv venv
fi

# 激活并安装依赖
echo "安装依赖..."
source venv/bin/activate
pip install -r requirements.txt

echo ""
echo "=== 安装完成 ==="
echo "使用前请先配置 config.py 中的 COINGLASS_API_KEY"
echo "然后运行: source venv/bin/activate && bash run_all.sh"
