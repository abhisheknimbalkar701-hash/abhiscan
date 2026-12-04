# INDRA NSE Scanner v2 (scanner + paper trading)

**Broker la koni-hi order jat nahi.** Calls var fakta kagdavar (paper) trading hote ani tyacha journal banto.
Data: Yahoo Finance (free, ~15 min ushirane).

## Chalvayla

- `run_scanner.bat` → khara (Yahoo) data, dashboard http://127.0.0.1:8770
- `run_demo.bat` → khota data, fakta layout baghnyasathi (`journal_demo` folder madhe lihito, kharya journal la haat lavat nahi)

Pahilya scan nantar app gelya ~60 divasancha 5-min data aanun **tya sagalya divsanvar paper trading** chalavto
(Backtest). 1-3 minitat Performance Lab bharto. Nantar roj live paper trading.

## Navin kay

1. **Ekatrit call:** ekach stock + disha che ORB / PDH / VWAP / FLAG (60 min chya aat) = ekach call.
   Entry pahilya trigger la, SL sarvat surakshit structure, score la confluence + sector bonus, conflict la penalty.
2. **Time Machine 2.0:** 10,000 Monte Carlo simulations (T1 aadhi / SL aadhi / donhi nahi) + juna replay.
3. **Risk Guard:** SL %, Room (RR), vel, qty, conflict → PASS / BLOCK.
4. **Paper trading:** score 70+ ani PASS → pudhchya candle chya open la entry, T1 la ardhe bahir + SL breakeven,
   T2 la urlele, 15:15 square-off, divsala max 5 / ekach veli 3, 3% daily loss band, sagla Indian kharch vajaa.
5. **Journal:** `journal/live/paper/` ani `journal/backtest/paper/` (roj ek CSV), `journal/*/calls/` (sagle calls).
   Dashboard varun "Journal CSV" ne sagle ekach file madhe (Excel).
6. **Performance Lab:** equity curve, drawdown, roj cha P&L, ani setup / confluence / score / vel / Monte Carlo /
   RVOL / sector / var nusar analysis. "Ka trade zala nahi?" madhe block karane.

## Settings

`scanner/config.py`: capital, risk %, paper min score, daily limits, square-off vel, brokerage...
Config badallyavar Performance Lab madhe "Backtest punha chalva" daba.

## Lakshat theva

- Backtest = gelya 60 divsancha **ekach** market phase. Te bhavishyachi hami nahi.
- Universe aajchi Nifty yadi ahe (juna divasat vegli asu shakte).
- Yahoo data ushirane ani kadhi chukicha asu shakto. Khare fills vegle astil.
- Ha shikanyasathi ani tapasnyasathi ahe, buy/sell salla nahi.
