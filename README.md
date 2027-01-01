# NEPSE daily data

Closing prices of the Nepal Stock Exchange, and the floorsheets of days that other public copies miss. A small agent on GitHub collects them, Monday to Friday at about 5 pm and 8 pm Nepal time. GitHub can start it late. To run it by hand: **Actions, Daily prices, Run workflow**.

1. Prices and indices come from ShareSansar. Every closing price and the NEPSE index are compared with Merolagani, and a day is saved only if both agree.
2. The floorsheets of the last 20 sessions are looked up in two public copies, [yonepse](https://github.com/shubhamnpk/yonepse) and [nepse-open-data](https://github.com/socrateai-official/nepse-open-data). A day that neither holds in full is collected from Merolagani, and saved only if it agrees with the official volumes.
3. If something does not agree, nothing is saved and the run is marked as failed.

| Place | What |
| --- | --- |
| `prices/2026/2026-12-28.csv` | One file a day: open, high, low, close, previous close, volume, turnover, trades. Not adjusted for bonus shares |
| `indices/2026.csv` | NEPSE and the sector indices, one file a year |
| `app/2026-12.json` | The same days, one file a month |
| `floorsheet/2026-12-28.csv` | The trades of a day the two public copies do not hold: transaction, symbol, buyer, seller, quantity, rate, amount, date |
| `status/latest.json` | The last day saved, and how well the two sites agreed |
| `status/brokers.json` | Where the floorsheet of each of the last 20 sessions is |

The data belongs to NEPSE and to the sites it comes from. It is offered as it is, without any promise that it is right, and it is not investment advice.
