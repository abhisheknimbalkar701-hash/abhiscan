"""
NSE Scanner v3 - settings.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
JOURNAL_DIR = BASE_DIR / "journal"

# ---- Dashboard ----
PORT = 8770
SCAN_EVERY_MIN = 5

# ---- Data ----
DATA_SOURCE = "yahoo"       # "yahoo" / "alice" (auto) / "demo"
UNIVERSE = "nifty100"       # nifty50 / nifty100 / nifty200 / watchlist
MIN_PRICE = 50
MIN_AVG_TURNOVER_CR = 20

# ---- Setups & Confluence ----
ORB_MINUTES = 15
LAST_SIGNAL_TIME = "14:45"
FRESH_BARS = 3
CONFLUENCE_WINDOW_MIN = 60
CONFLUENCE_BONUS = 5
SECTOR_BONUS = 3
CONFLICT_PENALTY = 15

# ---- Trade plan & Risk Guard ----
CAPITAL = 100000
RISK_PCT = 1.0
LEVERAGE = 5
T1_R = 1.5
T2_R = 3.0
MAX_RISK_PCT_OF_PRICE = 2.0
MIN_ROOM_R = 1.5
COST_PCT_ROUNDTRIP = 0.06

# ---- Paper Trading (Stocks) ----
PAPER_MIN_SCORE = 70
MAX_TRADES_PER_DAY = 5
MAX_OPEN_TRADES = 3
DAILY_LOSS_LIMIT_PCT = 3.0
SQUARE_OFF = "15:15"
BROKERAGE_PER_ORDER = 20.0

# ---- Index Options Paper Trading ----
EXPIRY_WEEKDAY = 1          # 0=Mon, 1=Tue (NSE weekly/monthly expiry)
OPTION_INDEX = {
    "NIFTY": {"name": "NIFTY 50", "lot": 65, "step": 50, "expiry": "weekly"},
    "BANKNIFTY": {"name": "BANK NIFTY", "lot": 30, "step": 100, "expiry": "monthly"},
}
OPT_STT_SELL = 0.0015       # 0.15% STT on option premium sold
OPT_EXCH_TXN = 0.0003503    # NSE option exchange transaction charge
OPT_MIN_RISK_PCT = 0.12     # index SL at least 0.12% away
OPT_MAX_RISK_PCT = 0.80     # index SL > 0.8% away = skip trade

# ---- Score / alerts ----
MIN_SCORE = 60
ALERT_SCORE = 70

# ---- Time Machine / Monte Carlo ----
TM_DAYS = "60d"
TM_MIN_SAMPLES = 20
MC_HISTORY_DAYS = 40
MC_MIN_DAYS = 15
MC_SIMS = 10000
