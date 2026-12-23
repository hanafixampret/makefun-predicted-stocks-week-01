"""Arunika Steady Allocation — live bot for predicted-stocks-week-01.

Five NYSE sessions (2026-12-23, 24 early close 13:00 ET, 28, 29, 30).
Scoring is annualized MPPM at gamma=10 over the five daily splits, so
the bot sizes for steady compounding, not lottery variance: gross
exposure is trend-gated (24% of equity on a green tape, 16% mildly
red, 8% deeply red), spread over SPY/QQQ plus the four strongest
intraday momentum names from a liquid mega-cap universe, entered in
two tranches, guarded by a daily loss stop, trimmed into the close,
and flat every night (overnight gaps add variance the score punishes
and no intraday edge compensates).

Daily plan (America/New_York; Dec 24 times compress to the 13:00 close):
  10:00  entry A   60% of target exposure across the 6-name basket
  11:00  entry B   remaining 40%, only if the tape is not deteriorating
  12:00/14:00 guard  flatten everything if unrealized < -0.35% equity
  close-30m trim   sell half of every position
  close-8m  flatten sell everything

Momentum comes from Yahoo Finance 5-minute bars (predicted.gg serves
no quotes), ranked by day return vs previous close and 30-minute
slope, with a fixed liquid fallback basket if the feed is thin.
Every race order is tagged client_order_id=mf1.<commit8>.<n>; state
(order counter, per-day basket, finished phases) persists in BOT_STATE
so a restart never replays a tranche.

Env: CT_API_KEY, RACE_COMMIT8 (required), PREDICTED_API_URL,
     BOT_STATE (default ./bot-state.json), BOT_DRY_RUN=1 to simulate.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META"]
FALLBACK = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN"]
# session date -> regular close (ET); Dec 24 closes early at 13:00
SESSIONS = {date(2026, 12, 23): dtime(16, 0), date(2026, 12, 24): dtime(13, 0),
            date(2026, 12, 28): dtime(16, 0), date(2026, 12, 29): dtime(16, 0),
            date(2026, 12, 30): dtime(16, 0)}
RACE_END = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)
DAILY_STOP = -0.0035  # flatten if unrealized below -0.35% of equity


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def day_phases(day: date) -> list[tuple[str, datetime]]:
    close = datetime.combine(day, SESSIONS[day], tzinfo=ET)
    early = SESSIONS[day] == dtime(13, 0)
    plan = [("entry_a", dtime(10, 0)),
            ("entry_b", dtime(10, 40) if early else dtime(11, 0)),
            ("guard1", dtime(11, 30) if early else dtime(12, 0))]
    if not early:
        plan.append(("guard2", dtime(14, 0)))
    phases = [(name, datetime.combine(day, t, tzinfo=ET))
              for name, t in plan]
    phases.append(("trim", close - timedelta(minutes=30)))
    phases.append(("flatten", close - timedelta(minutes=8)))
    return phases


class Venue:
    def __init__(self) -> None:
        self.base = os.environ.get("PREDICTED_API_URL",
                                   "https://api.predicted.gg").rstrip("/")
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        assert len(self.commit8) == 8 and all(
            c in "0123456789abcdef" for c in self.commit8), "bad RACE_COMMIT8"
        self.dry = os.environ.get("BOT_DRY_RUN") == "1"
        self.state_path = os.environ.get("BOT_STATE", "./bot-state.json")
        self.state = self._load()

    def _load(self) -> dict:
        try:
            with open(self.state_path) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {"seq": 0, "days": {}}

    def save(self) -> None:
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_path)

    def day_state(self, day: date) -> dict:
        return self.state["days"].setdefault(
            day.isoformat(), {"basket": [], "done": [], "target": 0.0})

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"Accept": "application/json", "User-Agent": UA,
                     "Content-Type": "application/json",
                     "Authorization": "Bearer " + self.key})
        last: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as exc:
                body = exc.read().decode(errors="replace")[:300]
                if exc.code == 429:
                    wait = int(exc.headers.get("Retry-After", "10"))
                    log(f"429 on {path}; waiting {wait}s")
                    time.sleep(wait)
                    continue
                raise RuntimeError(f"HTTP {exc.code} {path}: {body}") from exc
            except OSError as exc:
                last = exc
                time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"{method} {path} failed: {last}")

    def equity(self) -> float:
        return float(self.call("GET", "/v1/account")["equity"])

    def positions(self) -> dict[str, dict]:
        items = self.call("GET", "/v1/positions").get("items", [])
        return {str(i["symbol"]): i for i in items
                if float(i.get("qty") or 0) > 0}

    def order(self, symbol: str, side: str,
              notional: float | None = None, qty: float | None = None) -> bool:
        self.state["seq"] += 1
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        self.save()  # persist counter before sending: ids never repeat
        payload: dict = {"client_order_id": cid, "symbol": symbol,
                         "asset_class": "stock", "side": side,
                         "type": "market", "time_in_force": "day"}
        if notional is not None:
            payload["notional"] = f"{notional:.2f}"
        else:
            payload["qty"] = f"{math.floor(qty * 1e6) / 1e6:.6f}"
        if self.dry:
            log(f"DRY {side} {symbol} {payload.get('notional') or payload['qty']} id={cid}")
            return True
        try:
            doc = self.call("POST", "/v1/orders", payload)
        except RuntimeError as exc:
            log(f"ORDER FAILED {side} {symbol} id={cid}: {exc}")
            return False
        order = doc.get("order", {})
        log(f"{side} {symbol} {payload.get('notional') or payload['qty']} "
            f"id={cid} status={order.get('status')} "
            f"filled_qty={order.get('filled_qty')}")
        return True


def momentum(symbol: str) -> tuple[float, float] | None:
    """(day return vs prev close, last-30m slope) from Yahoo 5m bars."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=5m&range=1d")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            doc = json.loads(resp.read().decode())
        result = doc["chart"]["result"][0]
        prev = float(result["meta"]["chartPreviousClose"])
        closes = [c for c in result["indicators"]["quote"][0]["close"]
                  if c is not None]
        if not closes or prev <= 0:
            return None
        day = closes[-1] / prev - 1.0
        ref = closes[-7] if len(closes) >= 7 else closes[0]
        slope = closes[-1] / ref - 1.0 if ref > 0 else 0.0
        return day, slope
    except Exception as exc:  # feed trouble must never kill the bot
        log(f"price feed {symbol}: {exc}")
        return None


def pick_basket() -> tuple[list[str], dict[str, tuple[float, float]]]:
    scores: dict[str, tuple[float, float]] = {}
    for sym in UNIVERSE:
        m = momentum(sym)
        if m is not None:
            scores[sym] = m
            log(f"momentum {sym}: day={m[0]:+.3%} slope30m={m[1]:+.3%}")
    if len(scores) < 6:
        log("feed thin; using fallback basket")
        return FALLBACK, scores
    ranked = sorted(scores, key=lambda s: 0.6 * scores[s][0]
                    + 0.4 * scores[s][1], reverse=True)
    basket = ["SPY", "QQQ"] + [s for s in ranked
                               if s not in ("SPY", "QQQ")][:4]
    return basket, scores


def target_exposure(scores: dict[str, tuple[float, float]]) -> float:
    spy_day = scores.get("SPY", (0.0, 0.0))[0]
    if spy_day >= 0:
        return 0.24
    if spy_day >= -0.003:
        return 0.16
    return 0.08


def phase_entry(venue: Venue, day: date, name: str) -> None:
    ds = venue.day_state(day)
    equity = venue.equity()
    if name == "entry_a" or not ds["basket"]:
        basket, scores = pick_basket()
        ds["basket"] = basket
        ds["target"] = target_exposure(scores)
        venue.save()
        frac = ds["target"] * 0.60
    else:
        basket = ds["basket"]
        scores = {s: m for s in basket if (m := momentum(s)) is not None}
        spy_day = scores.get("SPY", (0.0, 0.0))[0]
        if spy_day < -0.005:
            log(f"entry_b skipped: tape deteriorating SPY day={spy_day:+.3%}")
            return
        frac = ds["target"] * 0.40
        if spy_day < 0:
            frac *= 0.5
    per_name = frac / len(basket)
    log(f"{day} {name}: equity={equity:.2f} basket={basket} "
        f"target={ds['target']:.0%} tranche={frac:.2%} per_name={per_name:.2%}")
    for sym in basket:
        venue.order(sym, "buy", notional=equity * per_name)


def phase_guard(venue: Venue, day: date) -> None:
    equity = venue.equity()
    pos = venue.positions()
    unreal = sum(float(p.get("unrealized_pnl") or 0) for p in pos.values())
    log(f"{day} guard: equity={equity:.2f} unrealized={unreal:+.2f} "
        f"({unreal / equity:+.3%} of equity) positions={sorted(pos)}")
    if pos and unreal < DAILY_STOP * equity:
        log("daily stop hit; flattening")
        for sym, p in sorted(pos.items()):
            venue.order(sym, "sell", qty=float(p["qty"]))
        ds = venue.day_state(day)
        for later in ("entry_b", "trim"):
            if later not in ds["done"]:
                ds["done"].append(later)
        venue.save()


def phase_sell(venue: Venue, day: date, fraction: float) -> None:
    pos = venue.positions()
    log(f"{day} sell {fraction:.0%}: positions={sorted(pos)}")
    for sym, p in sorted(pos.items()):
        venue.order(sym, "sell", qty=float(p["qty"]) * fraction)


def run_phase(venue: Venue, day: date, name: str) -> None:
    ds = venue.day_state(day)
    if name in ds["done"]:
        return
    log(f"=== {day} phase {name} ===")
    if name in ("entry_a", "entry_b"):
        phase_entry(venue, day, name)
    elif name.startswith("guard"):
        phase_guard(venue, day)
    elif name == "trim":
        phase_sell(venue, day, 0.5)
    elif name == "flatten":
        phase_sell(venue, day, 1.0)
    ds["done"].append(name)
    venue.save()
    acct = venue.call("GET", "/v1/account")
    log(f"after {day} {name}: equity={acct['equity']} cash={acct['cash']} "
        f"realized={acct['realized_pnl']} unrealized={acct['unrealized_pnl']}")


def main() -> int:
    venue = Venue()
    log(f"bot up: commit8={venue.commit8} dry={venue.dry} state={venue.state}")
    acct = venue.call("GET", "/v1/account")
    log(f"account equity={acct['equity']} cash={acct['cash']}")
    schedule = [(day, name, when) for day in sorted(SESSIONS)
                for name, when in day_phases(day)]
    while datetime.now(timezone.utc) < RACE_END:
        now_et = datetime.now(ET)
        pending = [(day, name, when) for day, name, when in schedule
                   if name not in venue.day_state(day)["done"]]
        if not pending:
            log("all sessions done; exiting")
            return 0
        day, name, when = pending[0]
        wait = (when - now_et).total_seconds()
        if wait <= 0:
            close = datetime.combine(day, SESSIONS[day], tzinfo=ET)
            if now_et > close and name != "flatten":
                log(f"{day} session closed; skipping {name}")
                venue.day_state(day)["done"].append(name)
                venue.save()
                continue
            run_phase(venue, day, name)
        else:
            log(f"waiting {wait / 60:.1f} min for {day} {name} at {when} ET")
            time.sleep(min(wait, 600))
    log("race window over; exiting")
    return 0


if __name__ == "__main__":
    sys.exit(main())
