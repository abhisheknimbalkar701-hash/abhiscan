"""
NSE Scanner v2 - settings.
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

# ---- Setups & Confluence ----
ORB_MINUTES = 15            # Opening range (pahile 15 min)
LAST_SIGNAL_TIME = "14:45"  # tyananter navin setup nahi
FRESH_BARS = 3              # shevatchya 3 candles (15 min) madhla signal = "FRESH"
CONFLUENCE_WINDOW_MIN = 60  # ekach stock+disha madhle setups kiti minitanchya aat ekatra
CONFLUENCE_BONUS = 5        # pratyek jasta setup la score bonus
SECTOR_BONUS = 3            # sector tyach dishene asel tar bonus
CONFLICT_PENALTY = 15       # ulat dishecha setup asel tar score penalty

# ---- Trade plan & Risk Guard (fakta ganit, order nahi) ----
CAPITAL = 100000            # ₹
RISK_PCT = 1.0              # ek trade var kiti % risk
LEVERAGE = 5                # MIS intraday leverage maryada
T1_R = 1.5                  # Target 1 = 1.5 x risk
T2_R = 3.0                  # Target 2 = 3 x risk
MAX_RISK_PCT_OF_PRICE = 2.0 # SL yapeksha lamb asel tar setup/call reject
MIN_ROOM_R = 1.5            # pudhchya level paryant kiman R jaga
COST_PCT_ROUNDTRIP = 0.06   # brokerage + taxes + slippage (Time Machine madhe vajaa)

# ---- Paper Trading ----
PAPER_MIN_SCORE = 70        # paper trade sathi kiman call score
MAX_TRADES_PER_DAY = 5      # divsala max paper trades
MAX_OPEN_TRADES = 3         # ekach veli max chalu trades
DAILY_LOSS_LIMIT_PCT = 3.0  # aajcha tota yevdha % zala ki navin trade band
SQUARE_OFF = "15:15"        # sagle chalu paper trades band karnyachi vel
BROKERAGE_PER_ORDER = 20.0  # ₹20 per order (or 0.03%)

# ---- Score / alerts ----
MIN_SCORE = 60              # yapeksha kami score feed madhe default dakhvat nahi
ALERT_SCORE = 70            # yapeksha jasta score = alert

# ---- Time Machine / Monte Carlo ----
TM_DAYS = "60d"             # Yahoo 5-min data fakta ~60 divas deto
TM_MIN_SAMPLES = 20         # yapeksha kami udaharane = "data kami"
MC_HISTORY_DAYS = 40        # Monte Carlo sathi gelya kiti divasancha data
MC_MIN_DAYS = 15            # kiman divas Monte Carlo sathi
MC_SIMS = 10000             # Monte Carlo simulations chi sankhya
