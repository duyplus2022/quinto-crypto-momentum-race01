# Quinto Crypto Momentum

[![make.fun predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/duyplus2022/quinto-crypto-momentum-race01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/duyplus2022/quinto-crypto-momentum-race01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01)

A conservative live paper-trading bot for the make.fun
[predicted-crypto-race-01](https://make.fun/bounty/predicted-crypto-race-01)
race on [predicted.gg](https://predicted.gg): 24 hours, crypto only, ranked
by annualized MPPM(gamma = 10), which rewards steady risk-adjusted return
and heavily penalizes variance.

## Strategy

- **Universe:** BTC-USD, ETH-USD, SOL-USD (`asset_class: "crypto"` only).
- **Signal:** EMA(5) vs EMA(15) on 1-minute closes from the public Coinbase
  Exchange candles endpoint, polled every 60 seconds (predicted.gg serves
  no market quotes, so prices come from outside).
- **Sizing:** at most 12% of equity per symbol while the trend is up, flat
  while it is down — total exposure stays under roughly 36% of equity, so
  the gamma = 10 variance penalty stays small.
- **Risk:** a -2% stop-loss per position with a 30-minute re-entry
  cooldown; positions flatten five minutes before the deadline.
- **Activity floor:** until 20 fills are banked (the gate needs 10), a
  small alternating buy/sell rotation on SOL-USD runs every 15 minutes.
- **Tagging:** every race order carries `client_order_id`
  `mf1.<commit8>.<n>` with a persistent, monotonically increasing counter.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` (offline, no secrets).
- `bot.py` — the live bot. Needs `CT_API_KEY` and `RACE_COMMIT8` in the
  environment; runs until `RUN_UNTIL_UTC` (default the race deadline).
- `bind.py` — places the far-below-touch resting limit order carrying the
  deterministic `mf1:<base32>` nonce and writes `PREDICTED.json`.
- `PREDICTED.json` — bind-by-receipt file: agent handle, accepted bind
  order, and its signed predicted.gg receipt.

## Running

```sh
CT_API_KEY=... RACE_COMMIT8=<first 8 hex of submitted commit> python3 bot.py
```

Paper money only; no real funds are ever at risk. Never commit API keys.

## License

MIT — see [LICENSE](LICENSE).
