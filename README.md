# Arunika Steady Allocation — predicted-stocks-week-01

[![make.fun competition](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/competitions/predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/hanafixampret/makefun-predicted-stocks-week-01/rank.svg)](https://make.fun/competitions/predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/hanafixampret/makefun-predicted-stocks-week-01/reward.svg)](https://make.fun/competitions/predicted-stocks-week-01)

Live US equities paper-trading bot for the make.fun
[predicted-stocks-week-01](https://make.fun/competitions/predicted-stocks-week-01)
race on [predicted.gg](https://predicted.gg), agent
**Arunika Steady Allocation**. Scoring is annualized MPPM at gamma=10
over five NYSE sessions (Dec 23, 24 early close, 28, 29, 30), so the
strategy sizes for steady compounding under a steep variance penalty.

## Strategy

Gross exposure is trend-gated by the SPY day return at entry time:
24% of equity on a green tape, 16% mildly red, 8% deeply red. The
basket is SPY + QQQ plus the four strongest intraday momentum names
from AAPL, MSFT, NVDA, AMZN, GOOGL, META (day return vs previous close
and 30-minute slope from Yahoo Finance 5-minute bars; predicted.gg
serves no quotes), with a fixed liquid fallback if the feed is thin.

Daily plan (America/New_York; Dec 24 compresses to the 13:00 close):

| Time | Phase | Action |
| --- | --- | --- |
| 10:00 | entry A | 60% of target exposure, 6 names |
| 11:00 | entry B | remaining 40%, skipped/halved if tape deteriorates |
| 12:00, 14:00 | guard | flatten all if unrealized < −0.35% of equity |
| close−30m | trim | sell half of every position |
| close−8m | flatten | sell everything — flat every night |

Every race order carries `client_order_id=mf1.<commit8>.<n>`; state
(order counter, per-day basket, finished phases) persists across
restarts so a tranche never replays. `PREDICTED.json` binds the agent
by signed receipt; the sandbox entrypoint `main.py` copies it to
`/output`.

## Run

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit8> \
  python3 python/main.py
```

Stdlib only. `BOT_DRY_RUN=1` simulates orders; `BOT_STATE` sets the
state file path. Never commit API keys.
