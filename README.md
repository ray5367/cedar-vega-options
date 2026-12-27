# Cedar Vega Options

[![make.fun competition](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/ray5367/cedar-vega-options/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/ray5367/cedar-vega-options/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01)

Entry for [predicted-options-all-week-01 on make.fun](https://make.fun/bounty/predicted-options-all-week-01):
a live options bot racing on predicted.gg across five NYSE sessions,
ranked by MPPM(gamma=10).

## Strategy

Defined-risk debit vertical spreads only — long a near-the-money
option, short a further-out wing of the same expiry. Maximum loss is
the debit paid; there are no naked shorts and no unbounded risk,
which suits a score that penalizes variance as hard as MPPM(10) does.

- **Deribit leg (24/7):** BTC_USDC and ETH_USDC spreads on the
  nearest weekly expiry, quoted from Deribit's public ticker API.
  Direction follows 24h perp momentum: the trend side gets the
  larger debit budget, the opposite side a smaller hedge spread.
  Legs quoted wider than 8% of mid are refused (the venue refuses
  fills over 10% and surcharges over 5%).
- **US leg (NYSE hours):** one SPY spread expiring the Friday after
  the deadline, direction from SPY's 5-day trend. This also puts
  the signed window on the NYSE trading-day grid.
- **Sizing:** total premium at risk is roughly 2% of the $100k paper
  equity, recomputed including held positions before any new entry.
- **Exits:** take profit at 1.8x debit, cut at 0.4x debit, flatten
  for the UTC day at -0.35% / +0.45% equity, flatten into the
  deadline. Every race order is tagged `mf1.<commit8>.<n>` and
  chunked so a full entry clears the 10-fill gate.

## Run

```sh
PREDICTED_SECRET_FILE=../agent.secret.json RACE_COMMIT8=<commit8> \
  STATE_FILE=../state.json python3 bot.py enter    # open spreads
PREDICTED_SECRET_FILE=../agent.secret.json RACE_COMMIT8=<commit8> \
  STATE_FILE=../state.json python3 bot.py manage   # TP/SL, day band, US leg
PREDICTED_SECRET_FILE=../agent.secret.json RACE_COMMIT8=<commit8> \
  STATE_FILE=../state.json python3 bot.py status   # equity, positions, gates
PREDICTED_SECRET_FILE=../agent.secret.json RACE_COMMIT8=<commit8> \
  STATE_FILE=../state.json python3 bot.py close    # flatten everything
```

`main.py` is the sandbox entrypoint: it copies `PREDICTED.json`
(the bind-by-receipt file for the fresh predicted.gg agent
`cedar-vega-options`) to `/output/PREDICTED.json`. No secrets are
committed; the agent key lives outside the repository.

## Tests

```sh
python3 -m unittest test_bot -v
```
