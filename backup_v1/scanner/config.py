"""
NSE Scanner - settings.
Hya file madhle aakde badlun scanner tumchya paddhatine chalva.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
JOURNAL_DIR = BASE_DIR / "journal"

# ---- Dashboard ----
PORT = 8770                 # HERCULES 8765 vaparto, mhanun 8770
SCAN_EVERY_MIN = 5          # dar kiti minitani scan

# ---- Data ----
# "yahoo" = free, ~15 min late.  "demo" = khota data (fakta layout baghnyasathi)
DATA_SOURCE = "yahoo"
UNIVERSE = "nifty100"       # nifty50 / nifty100 / nifty200 / watchlist (watchlist.csv)
MIN_PRICE = 50              # yapeksha swasta stock scan nahi
MIN_AVG_TURNOVER_CR = 20    # 20-divsachi sarasari ulaadhal (crore) kami asel tar skip

# ---- Setups ----
ORB_MINUTES = 15            # Opening range (pahile 15 min)
LAST_SIGNAL_TIME = "14:45"  # tyananter navin setup nahi
FRESH_BARS = 3              # shevatchya 3 candles (15 min) madhla signal = "FRESH"

# ---- Trade plan (fakta ganit, order nahi) ----
CAPITAL = 100000            # ₹
RISK_PCT = 1.0              # ek trade var kiti % risk
T1_R = 1.5                  # Target 1 = 1.5 x risk
T2_R = 3.0                  # Target 2 = 3 x risk
MAX_RISK_PCT_OF_PRICE = 2.0 # SL yapeksha lamb asel tar setup reject
COST_PCT_ROUNDTRIP = 0.06   # brokerage + taxes + slippage (Time Machine madhe vajaa)

# ---- Score / alerts ----
MIN_SCORE = 60              # yapeksha kami score table madhe dakhvat nahi
ALERT_SCORE = 70            # yapeksha jasta score = alert

# ---- Time Machine ----
TM_DAYS = "60d"             # Yahoo 5-min data fakta ~60 divas deto
TM_MIN_SAMPLES = 20         # yapeksha kami udaharane = "data kami"
