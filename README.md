# INDRA NSE Scanner v3 (scanner + paper trading: stocks + NIFTY/BANK NIFTY options)

**Nothing is ever sent to a broker.** All trades are paper (simulated) and saved in the journal.

## Start
- `run_scanner.bat` → dashboard http://127.0.0.1:8770
- `run_demo.bat` → fake data, layout testing only (writes to `journal_demo`)

## Data source
- No key → free Yahoo data (~15 min late). Option premiums are Black-Scholes estimates (IV = India VIX).
- Alice Blue: open `alice_blue.env`, fill `ALICE_USER_ID=` and `ALICE_API_KEY=`, log in to Alice Blue
  web/app once that morning, press **Reconnect** in the Setup tab. Live stock/index candles and real option
  premiums then come from Alice Blue; 60-day history still from Yahoo. Any failure → automatic Yahoo fallback.
  The key is used only to read prices. Keep the file private.

## Entry rule (Setup tab, shared by Stocks and Options)
- Take a trade when **1 / 2 / 3 / 4** of the enabled setups (ORB, PDH, VWAP, FLAG) agree,
  same direction, within 60 minutes. Choose which setups count.
- Stocks: also need score ≥ minimum and Risk Guard PASS.
- Options: BUY → CE, SELL → PE, strike ATM / 1 ITM / 1 OTM, lots, exits on index levels
  (SL structure, T1 1.5R with 1 lot out, T2 3R, 15:15 square-off), max trades per index, daily loss stop.

## Journal
- `journal/live|backtest/paper/` stock trades · `.../options/` option trades (all 4 rules, `rule` column)
