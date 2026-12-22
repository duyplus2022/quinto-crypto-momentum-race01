"""Bind this make.fun entry to a fresh predicted.gg agent by receipt.

Computes the deterministic bind nonce

    mf1: + lowercase unpadded RFC 4648 base32(
        sha256("makefun predicted bind v1\\n<slug>\\n<account>\\n<agent_id>")
    )[:40]

places one far-below-touch resting limit buy (BTC-USD, qty 0.0001,
limit_price 1, gtc) carrying that nonce as client_order_id, and writes
the accepted order plus its signed receipt to PREDICTED.json at the repo
root as {"handle": ..., "order": ..., "receipt": ...}.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID and
PREDICTED_HANDLE (all required); PREDICTED_API_URL or CT_API_URL may
override the API base.  The API key is read from the environment only and
is never written to disk or printed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

SLUG = "predicted-crypto-race-01"
API_BASE = (
    os.environ.get("PREDICTED_API_URL", "").strip()
    or os.environ.get("CT_API_URL", "").strip()
    or "https://api.predicted.gg"
).rstrip("/")


def bind_nonce(account_id: str, agent_id: str) -> str:
    material = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(material.encode()).digest()
    encoded = base64.b32encode(digest).decode().lower().rstrip("=")
    return "mf1:" + encoded[:40]


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"{name} is required", file=sys.stderr)
        raise SystemExit(2)
    return value


def main() -> int:
    api_key = required("CT_API_KEY")
    account_id = required("MAKEFUN_ACCOUNT_ID")
    agent_id = required("PREDICTED_AGENT_ID")
    handle = required("PREDICTED_HANDLE")
    nonce = bind_nonce(account_id, agent_id)
    order_request = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    request = urllib.request.Request(
        API_BASE + "/v1/orders",
        data=json.dumps(order_request).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "quinto-crypto-momentum/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        accepted = json.loads(response.read().decode())
    if "order" not in accepted or "receipt" not in accepted:
        print(f"unexpected response shape: {sorted(accepted)}", file=sys.stderr)
        return 1
    bind_file = {
        "handle": handle,
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }
    target = Path(__file__).resolve().parent / "PREDICTED.json"
    target.write_text(json.dumps(bind_file, indent=2) + "\n")
    print(f"bound handle={handle} nonce={nonce}")
    print(f"wrote {target} ({target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
