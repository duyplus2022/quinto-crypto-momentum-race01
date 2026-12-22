"""Quinto Crypto Momentum - live paper-trading bot for predicted-crypto-race-01.

Runs on the entrant's own machine against https://api.predicted.gg (paper
money only).  Strategy, tuned for the annualized MPPM(gamma=10) score whose
variance penalty punishes lottery-style sizing:

* Universe: BTC-USD, ETH-USD, SOL-USD (asset_class "crypto" only).
* Signal: EMA(5) vs EMA(15) on 1-minute closes from the public Coinbase
  Exchange candles endpoint (predicted.gg serves no market quotes).
* Sizing: at most 12% of equity per symbol while the trend is up, flat
  while it is down; total exposure therefore stays under ~36% of equity.
* Risk: a -2% stop-loss on each open position, then a 30-minute cooldown
  for that symbol before it may re-enter.
* Activity floor: the race needs >= 10 in-window fills, so until 20 fills
  are banked the bot also runs a small alternating buy/sell rotation on
  SOL-USD every 15 minutes (about $600 a leg, near-flat on net).
* Every order is tagged client_order_id = "mf1.<commit8>.<n>" with a
  monotonically increasing counter persisted across restarts.
* Positions are flattened five minutes before the race deadline.

Environment: CT_API_KEY (required), RACE_COMMIT8 (required, first 8 hex
chars of the submitted commit), PREDICTED_API_URL or CT_API_URL (optional
API base override), POLL_SECONDS (default 60), RUN_UNTIL_UTC (default the
race deadline 2026-12-23T12:00:00Z), BOT_STATE (state file path).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_BASE = (
    os.environ.get("PREDICTED_API_URL", "").strip()
    or os.environ.get("CT_API_URL", "").strip()
    or "https://api.predicted.gg"
).rstrip("/")
API_KEY = os.environ.get("CT_API_KEY", "").strip()
COMMIT8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
POLL_SECONDS = max(20, int(os.environ.get("POLL_SECONDS", "60")))
RUN_UNTIL = os.environ.get("RUN_UNTIL_UTC", "2026-12-23T12:00:00Z").strip()
STATE_PATH = Path(
    os.environ.get(
        "BOT_STATE",
        str(Path(__file__).resolve().parent / ".bot-state.json"),
    )
)

SYMBOLS = ["BTC-USD", "ETH-USD", "SOL-USD"]
MAX_FRAC_PER_SYMBOL = 0.12
TREND_BAND = 0.0002          # EMA gap must exceed 0.02% to call a trend
REBALANCE_MIN_USD = 300.0    # ignore dust-sized target changes
STOP_LOSS_FRAC = 0.02
COOLDOWN_SECONDS = 30 * 60
ROTATION_SYMBOL = "SOL-USD"
ROTATION_USD = 600.0
ROTATION_EVERY_SECONDS = 15 * 60
FILLS_TARGET = 20
USER_AGENT = "quinto-crypto-momentum/1.0"


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def http_json(url: str, payload: dict | None = None, auth: bool = False) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if auth:
        headers["Authorization"] = f"Bearer {API_KEY}"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode())


def api(path: str, payload: dict | None = None) -> dict:
    return http_json(API_BASE + path, payload=payload, auth=True)


def ema(values: list[float], span: int) -> float:
    alpha = 2.0 / (span + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def fetch_closes(symbol: str) -> list[float]:
    """Last ~60 one-minute closes from Coinbase Exchange, oldest first."""
    url = (
        f"https://api.exchange.coinbase.com/products/{symbol}/candles"
        "?granularity=60"
    )
    rows = http_json(url)
    closes = [float(row[4]) for row in rows if len(row) >= 5]
    closes.reverse()
    return closes[-60:]


def fetch_spot(symbol: str) -> float:
    doc = http_json(f"https://api.coinbase.com/v2/prices/{symbol}/spot")
    return float(doc["data"]["amount"])


class Bot:
    def __init__(self) -> None:
        self.seq = 1
        self.fills = 0
        self.entries: dict[str, float] = {}
        self.cooldown_until: dict[str, float] = {}
        self.rotation_long = False
        self.last_rotation = 0.0
        self.peak_equity = 0.0
        self.halted = False
        self.started = time.time()
        self.load_state()

    def load_state(self) -> None:
        try:
            saved = json.loads(STATE_PATH.read_text())
        except (OSError, ValueError):
            return
        self.seq = int(saved.get("seq", 1))
        self.fills = int(saved.get("fills", 0))
        self.entries = {k: float(v) for k, v in saved.get("entries", {}).items()}
        self.rotation_long = bool(saved.get("rotation_long", False))
        log(f"state restored: seq={self.seq} fills={self.fills}")

    def save_state(self) -> None:
        try:
            STATE_PATH.write_text(
                json.dumps(
                    {
                        "seq": self.seq,
                        "fills": self.fills,
                        "entries": self.entries,
                        "rotation_long": self.rotation_long,
                    }
                )
            )
        except OSError as exc:
            log(f"state save failed: {exc}")

    def place(self, symbol: str, side: str, qty: float, why: str) -> bool:
        if qty <= 0:
            return False
        client_id = f"mf1.{COMMIT8}.{self.seq}"
        self.seq += 1
        order = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": f"{qty:.6f}",
            "time_in_force": "gtc",
        }
        try:
            accepted = api("/v1/orders", payload=order)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:300]
            log(f"order rejected {client_id} {side} {qty:.6f} {symbol}: "
                f"HTTP {exc.code} {body}")
            self.save_state()
            return False
        record = accepted.get("order", accepted)
        status = str(record.get("status", "?"))
        filled = float(record.get("filled_qty") or 0)
        # Market fills land asynchronously (~0.3s), so the acceptance
        # response usually shows filled_qty 0; poll the order once to
        # learn the real fill before counting it toward the gate.
        order_id = record.get("id")
        if filled <= 0 and order_id:
            time.sleep(1.5)
            try:
                settled = api(f"/v1/orders/{order_id}")
                settled = settled.get("order", settled)
                status = str(settled.get("status", status))
                filled = float(settled.get("filled_qty") or 0)
            except Exception as exc:
                log(f"fill check failed for {client_id}: {exc}")
        if filled > 0:
            self.fills += 1
        log(f"{side} {qty:.6f} {symbol} id={client_id} status={status} "
            f"filled={filled} fills_total={self.fills} ({why})")
        self.save_state()
        return True

    def positions(self) -> dict[str, float]:
        doc = api("/v1/positions")
        held: dict[str, float] = {}
        for item in doc.get("items", []):
            held[str(item["symbol"])] = float(item.get("qty") or 0)
        return held

    def equity(self) -> float:
        return float(api("/v1/account").get("equity") or 0)

    def step(self) -> None:
        equity = self.equity()
        held = self.positions()
        now = time.time()
        # Drawdown guard: MPPM(gamma=10) punishes deep left tails, so a 3%
        # fall from peak equity flattens everything and stops new entries
        # (the small rotation may still run to bank the fills gate).
        self.peak_equity = max(self.peak_equity, equity)
        if not self.halted and equity < self.peak_equity * 0.97:
            self.halted = True
            log(f"drawdown guard tripped: equity={equity:.2f} "
                f"peak={self.peak_equity:.2f}; flattening")
            for symbol, qty in held.items():
                if qty > 0:
                    self.place(symbol, "sell", qty, "drawdown guard")
            self.entries.clear()
            held = self.positions()
        log(f"equity={equity:.2f} positions="
            f"{ {s: round(q, 6) for s, q in held.items() if q} } "
            f"fills={self.fills}")
        for symbol in SYMBOLS:
            try:
                closes = fetch_closes(symbol)
                price = closes[-1] if closes else fetch_spot(symbol)
            except Exception as exc:  # feed hiccup: skip symbol this cycle
                log(f"price feed failed for {symbol}: {exc}")
                continue
            qty_held = held.get(symbol, 0.0)
            # Stop-loss first: protect the variance budget above all.
            entry = self.entries.get(symbol)
            if qty_held > 0 and entry and price <= entry * (1 - STOP_LOSS_FRAC):
                if self.place(symbol, "sell", qty_held, "stop-loss -2%"):
                    self.entries.pop(symbol, None)
                    self.cooldown_until[symbol] = now + COOLDOWN_SECONDS
                continue
            if len(closes) < 20:
                continue
            fast, slow = ema(closes, 5), ema(closes, 15)
            trend_up = fast > slow * (1 + TREND_BAND)
            trend_down = fast < slow * (1 - TREND_BAND)
            target_usd = equity * MAX_FRAC_PER_SYMBOL if trend_up else 0.0
            # The rotation leg on SOL-USD is held until its own sell leg;
            # the trend logic must not dump it the very next cycle.
            if symbol == ROTATION_SYMBOL and self.rotation_long:
                target_usd = max(target_usd, ROTATION_USD)
            if self.halted or now < self.cooldown_until.get(symbol, 0):
                target_usd = 0.0
            delta_usd = target_usd - qty_held * price
            log(f"{symbol} price={price:.2f} ema5={fast:.2f} ema15={slow:.2f} "
                f"trend={'up' if trend_up else 'down' if trend_down else 'flat'} "
                f"held_usd={qty_held * price:.0f} target_usd={target_usd:.0f}")
            if delta_usd > REBALANCE_MIN_USD:
                if self.place(symbol, "buy", delta_usd / price, "trend entry"):
                    # Weighted entry price for the stop-loss.
                    old_usd = qty_held * (entry or price)
                    self.entries[symbol] = (old_usd + delta_usd) / (
                        qty_held + delta_usd / price
                    )
            elif delta_usd < -REBALANCE_MIN_USD and qty_held > 0:
                sell_qty = min(qty_held, -delta_usd / price)
                if self.place(symbol, "sell", sell_qty, "trend exit"):
                    if sell_qty >= qty_held * 0.999:
                        self.entries.pop(symbol, None)
        self.rotation(held)

    def rotation(self, held: dict[str, float]) -> None:
        """Bank the >=10-fills gate with small near-flat rotation legs."""
        if self.fills >= FILLS_TARGET:
            return
        now = time.time()
        if now - self.last_rotation < ROTATION_EVERY_SECONDS and self.fills > 0:
            return
        try:
            price = fetch_spot(ROTATION_SYMBOL)
        except Exception as exc:
            log(f"rotation price failed: {exc}")
            return
        self.last_rotation = now
        if self.rotation_long:
            qty = min(held.get(ROTATION_SYMBOL, 0.0), ROTATION_USD / price)
            if qty > 0 and self.place(ROTATION_SYMBOL, "sell", qty, "rotation"):
                self.rotation_long = False
        else:
            if self.place(ROTATION_SYMBOL, "buy", ROTATION_USD / price,
                          "rotation"):
                self.rotation_long = True
        self.save_state()

    def flatten(self) -> None:
        for symbol, qty in self.positions().items():
            if qty > 0:
                self.place(symbol, "sell", qty, "deadline flatten")


def main() -> int:
    if not API_KEY:
        print("CT_API_KEY is required", file=sys.stderr)
        return 2
    if len(COMMIT8) != 8:
        print("RACE_COMMIT8 must be the 8-char submitted commit prefix",
              file=sys.stderr)
        return 2
    deadline = datetime.strptime(
        RUN_UNTIL, "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=timezone.utc).timestamp()
    bot = Bot()
    log(f"starting commit8={COMMIT8} poll={POLL_SECONDS}s until={RUN_UNTIL}")
    flattened = False
    while time.time() < deadline:
        try:
            if not flattened and time.time() > deadline - 300:
                bot.flatten()
                flattened = True
            else:
                bot.step()
        except urllib.error.HTTPError as exc:
            wait = 300 if exc.code == 429 else POLL_SECONDS
            log(f"HTTP {exc.code} in cycle; backing off {wait}s")
            time.sleep(wait)
            continue
        except Exception as exc:
            log(f"cycle error: {exc!r}")
        time.sleep(POLL_SECONDS)
    log("race window over; bot exiting")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
