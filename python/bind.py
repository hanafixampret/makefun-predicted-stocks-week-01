"""Bind-by-receipt for predicted-stocks-week-01.

Computes mf1:<40-char base32> from slug, make.fun account id and
predicted.gg agent id, places one far-below-touch resting BTC-USD
limit buy (crypto, qty 0.0001, limit $1, gtc; never fills, so the
stock race keeps out_of_class_fills=0), writes PREDICTED.json
{"handle", "order", "receipt"} at the repository root.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
     PREDICTED_AGENT_HANDLE, PREDICTED_API_URL (optional).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
SLUG = "predicted-stocks-week-01"


def nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL",
                          "https://api.predicted.gg").rstrip("/")
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    cid = nonce(os.environ["MAKEFUN_ACCOUNT_ID"],
                os.environ["PREDICTED_AGENT_ID"])
    payload = {"client_order_id": cid, "symbol": "BTC-USD",
               "asset_class": "crypto", "side": "buy", "type": "limit",
               "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    req = urllib.request.Request(
        base + "/v1/orders", data=json.dumps(payload).encode(),
        method="POST",
        headers={"Accept": "application/json", "User-Agent": UA,
                 "Content-Type": "application/json",
                 "Authorization": "Bearer " + os.environ["CT_API_KEY"]})
    with urllib.request.urlopen(req, timeout=60) as resp:
        doc = json.loads(resp.read().decode())
    out = {"handle": handle, "order": doc["order"],
           "receipt": doc["receipt"]}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "PREDICTED.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2)
        fh.write("\n")
    print(f"bind nonce {cid}")
    print(f"order status={doc['order'].get('status')} "
          f"receipt signature present={'signature' in doc['receipt']}")
    print(f"wrote {os.path.normpath(path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
