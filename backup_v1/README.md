# NSE Day Scanner (Day Trader skill che NSE version)

**Fakta scanner.** Order pathavnyacha code yat nahi, mhanun SEBI algo / static IP niyam lagu hot nahit.
Data: Yahoo Finance (free, ~15 min ushirane).

## Chalvayla

1. Folder kuthehi theva, udaharanarth `D:\Indra Tradng Sytem\NSE_Scanner`
2. `run_scanner.bat` var double-click → packages install hotil, browser madhe dashboard ughdel
   (http://127.0.0.1:8770)
3. Market band asel / internet nasel tar `run_demo.bat` (khota data, fakta layout baghnyasathi)

Python 3.10+ lagto.

## Dashboard

| Bhag | Kay dakhavto |
|---|---|
| Header | Nifty, Bank Nifty, India VIX, Advance/Decline, market status, data chi vel |
| Live Setups | Score nusar setups: entry, SL, T1, room, RVOL, aatacha nikal (T1/SL/chalu) |
| Detail (ujvikade) | 5-min chart (VWAP, PDH/PDL, ORH/ORL, entry/SL/T1), trade plan + qty, score ka, **Time Machine** |
| Sector heatmap | Kontya sector madhe paisa yetoy. Cell var click = to sector filter |
| Pre-market | Gap, NR7, Inside Day, 52-week high/low javal stocks |
| Report | Journal madhun: setup nusar ani score nusar kharach kiti chalala |
| Alerts | Score 70+ cha navin setup. Avaaj/notification filter madhe chalu kara |

## Setups

- **ORB**: pahilya 15 min chya range cha break
- **PDH**: kalchya high var / low khali close
- **VWAP**: trend madhe VWAP paryant pullback ani bounce
- **FLAG**: zapatyane chal + lahan vishranti + break

Score 0-100 = Trend 25 + Volume 20 + RS vs Nifty 20 + Setup 20 + Room 15.

## Settings

`scanner/config.py` madhe: universe (nifty50/100/200/watchlist), capital, risk %, min score, targets.
Svatahchi yadi havi asel tar `watchlist.csv` bhara ani `UNIVERSE = "watchlist"` kara.

## Journal

Dar scan la `journal/YYYY-MM-DD.csv` madhe aajche sagle signals ani tyancha nikal save hoto.
Kahi athavde chalvun **Report** tab madhe bagha: 80+ score kharach 60-69 peksha changla chalto ka?
Nasel tar score che vajan badlayla have.

## Pudhe: Alice Blue / Groww API

`scanner/data.py` madhe `YahooProvider` sarkha navin class lihaycha (`intraday`, `daily`, `indices`).
Baki scanner, score, dashboard tasech rahtil. Fakta **data** vachaycha, order nahi.

> Ha scanner shikanyasathi ani tapasnyasathi ahe. Buy/sell salla nahi. Score jasta mhanje nafa honar ashi hami nahi.
