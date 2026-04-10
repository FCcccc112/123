"""配置文件 - 使用前请填写 COINGLASS_API_KEY"""

# ============ 必填 ============
COINGLASS_API_KEY = "1aba9f906f784b3d9f1feefdc189c19d"

# ============ 币种列表 ============
# 32个已确认有趋势行情的币种
TRENDING_SYMBOLS = [
    "SIREN", "RIVER", "BULL", "PIPPIN", "ARIA", "STO", "APR", "HYPE",
    "BR", "NOM", "TAO", "PLAY", "PARTI", "KAITO", "IP", "LAYER",
    "BERA", "TST", "ANIME", "NIL", "B", "GPS", "SHELL", "BMT",
    "RED", "AST", "GUN", "FORM", "BANANAS31", "MUBARAK", "BROCCOLI714", "TUT",
]

# ============ 时间范围 ============
# 分析时间范围 (Unix timestamp in seconds)
# 2025-10-01 00:00:00 UTC
START_TIME = 1727740800
# 2026-04-10 00:00:00 UTC
END_TIME = 1744243200

# ============ 数据路径 ============
DATA_DIR = "data"
RESULTS_DIR = "results"

# ============ API 配置 ============
COINGLASS_BASE_URL = "https://open-api.coinglass.com"
API_RATE_LIMIT_SLEEP = 0.5  # 秒，每次请求间隔

# ============ 分析参数 ============
# EMA 周期
EMA_PERIODS = [7, 25, 99, 200]

# EMA 密集判定阈值（spread < 此值视为密集）
EMA_TIGHT_THRESHOLD = 0.05

# 放量判定阈值（volume / MA20_volume > 此值视为放量）
VOLUME_EXPANSION_THRESHOLD = 1.5

# 趋势定义：30% 以上涨幅
TREND_MIN_GAIN = 0.30

# 回测参数
BACKTEST_INITIAL_CAPITAL = 1000
BACKTEST_LEVERAGE = 1
BACKTEST_TRAILING_STOP = 0.15  # 追踪止盈回撤比例
BACKTEST_HARD_STOP = 0.20      # 硬止损比例
