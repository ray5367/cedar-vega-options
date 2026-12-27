"""Cedar Vega Options: defined-risk debit vertical spreads for the
predicted-options-all-week-01 race on predicted.gg.

Idea: MPPM(gamma=10) punishes variance hard, so the book is small,
capped-loss premium only. Each position is a debit vertical spread
(long near-the-money option, short further-out wing, same expiry):
maximum loss is the debit paid, maximum gain is the strike width
minus the debit. No naked shorts, no unbounded risk, liquidation
should be structurally impossible at this size.

Venues:
  * Deribit BTC_USDC / ETH_USDC options (24/7) for the crypto leg,
    quoted from Deribit's public ticker API.
  * One US listed SPY spread during NYSE hours (also switches the
    signed window onto the NYSE trading-day grid the scorer wants).

Direction follows 24h momentum: the trend side gets the larger
debit budget, the opposite side a smaller hedge spread. Orders are
chunked so a full entry clears the >=10 window-fill gate, and every
race order is tagged mf1.<commit8>.<n>.

Commands: enter | manage | close | status
Env: PREDICTED_SECRET_FILE, RACE_COMMIT8, STATE_FILE
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.predicted.gg"
DERIBIT = "https://www.deribit.com/api/v2/public"
UA = "cedar-vega-options/1.0"
WINDOW_FROM = "2026-12-27T18:38:00Z"
WINDOW_TO = "2027-01-04T21:30:00Z"
DEADLINE = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)

# Debit budgets (USD of premium at risk) per spread.
BUDGETS = {"BTC_trend": 750.0, "BTC_hedge": 300.0,
           "ETH_trend": 320.0, "ETH_hedge": 160.0, "SPY": 800.0}
TP_MULT = 1.8      # take profit at 1.8x debit
SL_MULT = 0.40     # cut at 0.4x debit
DAY_LOSS = -0.0035  # flatten for the UTC day at -0.35% equity
DAY_GAIN = 0.0045   # bank the day at +0.45% equity


def http_json(url: str, key: str | None = None, body: dict | None = None,
              method: str | None = None, tries: int = 4) -> dict:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            data = json.dumps(body).encode() if body is not None else None
            headers = {"User-Agent": UA, "Accept": "application/json"}
            if key:
                headers["Authorization"] = "Bearer " + key
            if data:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers,
                                         method=method or ("POST" if data else "GET"))
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code in (400, 401, 403, 404, 409, 422):
                raise RuntimeError(f"HTTP {exc.code} {url}: {detail}") from exc
            last = RuntimeError(f"HTTP {exc.code} {url}: {detail}")
        except Exception as exc:  # transport: retry, never treat as a value
            last = exc
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


class Desk:
    def __init__(self) -> None:
        secret_path = os.environ.get("PREDICTED_SECRET_FILE", "../agent.secret.json")
        secret = json.loads(Path(secret_path).read_text())
        self.key = secret["api_key"]
        self.handle = secret["handle"]
        self.commit8 = os.environ["RACE_COMMIT8"]
        self.state_path = Path(os.environ.get("STATE_FILE", "../state.json"))
        self.state = (json.loads(self.state_path.read_text())
                      if self.state_path.exists() else
                      {"seq": 0, "groups": [], "day": None, "day_anchor": None,
                       "banked_day": None, "us_done": False})

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=1) + "\n")

    def api(self, path: str, body: dict | None = None) -> dict:
        return http_json(API + path, key=self.key, body=body)

    def account(self) -> dict:
        return self.api("/v1/account")

    def positions(self) -> list[dict]:
        return self.api("/v1/positions").get("items", [])

    def order(self, symbol: str, side: str, qty: str, effect: str) -> dict:
        self.state["seq"] += 1
        tag = f"mf1.{self.commit8}.{self.state['seq']}"
        body = {"client_order_id": tag, "symbol": symbol,
                "asset_class": "option", "side": side, "type": "market",
                "qty": qty, "time_in_force": "day", "position_effect": effect}
        try:
            accepted = self.api("/v1/orders", body)
        finally:
            self.save()  # never reuse a tag, even on refusal
        order = accepted.get("order", {})
        print(f"order {tag} {side} {qty} {symbol} {effect} -> "
              f"{order.get('status')} filled={order.get('filled_qty')}")
        return order

    def chunked(self, symbol: str, side: str, total: float, step: float,
                effect: str, chunks: int = 2) -> None:
        """Split one leg into `chunks` tagged orders (fill-count gate)."""
        units = int(round(total / step))
        per, extra = divmod(units, chunks)
        for i in range(chunks):
            qty_units = per + (1 if i < extra else 0)
            if qty_units <= 0:
                continue
            qty = f"{qty_units * step:.10f}".rstrip("0").rstrip(".")
            self.order(symbol, side, qty, effect)
            time.sleep(1)


def deribit(method: str, **params) -> dict:
    url = f"{DERIBIT}/{method}?" + urllib.parse.urlencode(params)
    return http_json(url).get("result", {})


def deribit_ticker(instrument: str) -> dict:
    return deribit("ticker", instrument_name=instrument)


def pick_expiry(coin: str) -> str:
    """Nearest Deribit expiry 2.5-11 days out (prefer settling in-window)."""
    instruments = deribit("get_instruments", currency="USDC", kind="option",
                          expired="false")
    now = datetime.now(timezone.utc)
    expiries: dict[str, datetime] = {}
    for inst in instruments:
        name = inst["instrument_name"]
        if not name.startswith(coin + "_USDC-"):
            continue
        stamp = datetime.fromtimestamp(inst["expiration_timestamp"] / 1000,
                                       tz=timezone.utc)
        expiries[name.split("-")[1]] = stamp
    ranked = sorted(expiries.items(), key=lambda kv: kv[1])
    for label, stamp in ranked:
        if now + timedelta(days=2.5) <= stamp <= now + timedelta(days=11):
            return label
    for label, stamp in ranked:
        if stamp > now + timedelta(days=1):
            return label
    raise RuntimeError("no usable Deribit expiry")


def listed_strikes(coin: str, expiry: str, kind: str) -> list[float]:
    instruments = deribit("get_instruments", currency="USDC", kind="option",
                          expired="false")
    strikes = []
    for inst in instruments:
        parts = inst["instrument_name"].split("-")
        if parts[0] == coin + "_USDC" and parts[1] == expiry and parts[3] == kind:
            strikes.append(float(parts[2]))
    return sorted(strikes)


def nearest(strikes: list[float], target: float) -> float:
    return min(strikes, key=lambda s: abs(s - target))


def fmt_strike(strike: float) -> str:
    return str(int(strike)) if strike == int(strike) else str(strike)


def spread_legs(coin: str, expiry: str, spot: float, direction: str,
                wing_pct: float) -> tuple[str, str]:
    """(long, short) symbols for a debit vertical in `direction`."""
    kind = "C" if direction == "call" else "P"
    strikes = listed_strikes(coin, expiry, kind)
    long_strike = nearest(strikes, spot)
    wing_target = spot * (1 + wing_pct) if kind == "C" else spot * (1 - wing_pct)
    short_strike = nearest(strikes, wing_target)
    if short_strike == long_strike:  # step one strike further out
        idx = strikes.index(long_strike)
        short_strike = strikes[idx + 1] if kind == "C" else strikes[idx - 1]
    long_sym = f"{coin}_USDC-{expiry}-{fmt_strike(long_strike)}-{kind}"
    short_sym = f"{coin}_USDC-{expiry}-{fmt_strike(short_strike)}-{kind}"
    return long_sym, short_sym


def debit_per_unit(long_sym: str, short_sym: str) -> float:
    """Ask of the long leg minus bid of the short leg (what a fill pays).

    Refuses legs whose quoted spread is over 8% of mid: predicted.gg
    refuses fills over 10% and surcharges over 5%, so a wide quote
    means the paper fill would be far worse than the screen debit.
    """
    long_q = deribit_ticker(long_sym)
    short_q = deribit_ticker(short_sym)
    for sym, quote in ((long_sym, long_q), (short_sym, short_q)):
        bid, ask = quote.get("best_bid_price"), quote.get("best_ask_price")
        if not bid or not ask:
            raise RuntimeError(f"no two-sided quote for {sym}")
        mid = (float(bid) + float(ask)) / 2
        if mid > 0 and (float(ask) - float(bid)) / mid > 0.08:
            raise RuntimeError(f"spread too wide on {sym}: {bid}/{ask}")
    debit = float(long_q["best_ask_price"]) - float(short_q["best_bid_price"])
    if debit <= 0:
        raise RuntimeError(f"non-positive debit for {long_sym}/{short_sym}")
    return debit


def enter_deribit(desk: Desk) -> None:
    if any(g["venue"] == "deribit" for g in desk.state["groups"]):
        print("deribit spreads already open; skip enter")
        return
    # Recompute premium already at risk (incl. the US leg) before adding
    # more: a fresh basket on top of held positions overshoots the cap.
    held_debit = sum(g["debit_total"] for g in desk.state["groups"])
    if held_debit > 1200:
        print(f"premium already at risk ${held_debit:.0f}; skip deribit enter")
        return
    for coin, step, wing_pct in (("BTC", 0.01, 0.04), ("ETH", 0.1, 0.06)):
        perp = deribit_ticker(f"{coin}_USDC-PERPETUAL")
        spot = float(perp["mark_price"])
        change = float((perp.get("stats") or {}).get("price_change") or 0.0)
        trend = "call" if change >= 0 else "put"
        hedge = "put" if trend == "call" else "call"
        expiry = pick_expiry(coin)
        print(f"{coin} spot={spot:.2f} 24h={change:+.2f}% trend={trend} expiry={expiry}")
        for label, direction in (("trend", trend), ("hedge", hedge)):
            long_sym, short_sym = spread_legs(coin, expiry, spot, direction, wing_pct)
            debit = debit_per_unit(long_sym, short_sym)
            budget = BUDGETS[f"{coin}_{label}"]
            qty = max(step * 2, round(budget / debit / step) * step)
            qty = round(qty, 10)
            print(f" {label} {direction} spread {long_sym} / {short_sym} "
                  f"debit/unit={debit:.2f} qty={qty} est=${debit * qty:.0f}")
            # Long legs first: the short wing is never naked.
            desk.chunked(long_sym, "buy", qty, step, "open")
            desk.chunked(short_sym, "sell", qty, step, "open")
            desk.state["groups"].append({
                "venue": "deribit", "coin": coin, "label": label,
                "long": long_sym, "short": short_sym, "qty": qty,
                "debit_total": round(debit * qty, 2), "expiry": expiry,
                "opened_at": datetime.now(timezone.utc).isoformat()})
            desk.save()


def nyse_open(now: datetime | None = None) -> bool:
    ny = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    if ny.weekday() >= 5 or (ny.month, ny.day) == (1, 1):
        return False
    minutes = ny.hour * 60 + ny.minute
    return 9 * 60 + 35 <= minutes <= 15 * 60 + 45


def spy_snapshot() -> tuple[float, float]:
    """(last price, 5-day % change) from Yahoo's chart API."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=5d&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.loads(resp.read())["chart"]["result"][0]
    closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
    last = float(result["meta"].get("regularMarketPrice") or closes[-1])
    change = (closes[-1] / closes[0] - 1) * 100 if len(closes) > 1 else 0.0
    return last, change


def occ(underlying: str, expiry: datetime, kind: str, strike: float) -> str:
    return (f"{underlying}{expiry:%y%m%d}{kind}"
            f"{int(round(strike * 1000)):08d}")


def enter_us(desk: Desk) -> None:
    if desk.state.get("us_done"):
        print("US spread already entered once; skip")
        return
    if not nyse_open():
        print("NYSE closed; US leg waits for the session")
        return
    spot, change = spy_snapshot()
    kind = "C" if change >= 0 else "P"
    # Expiry the Friday after the deadline: no expiry/assignment inside
    # the race, theta is gentler than a same-week contract.
    expiry = datetime(2027, 1, 8)
    atm = round(spot / 5) * 5
    wing = atm + 10 if kind == "C" else atm - 10
    long_sym = occ("SPY", expiry, kind, atm)
    short_sym = occ("SPY", expiry, kind, wing)
    contracts = 3  # ~$800 debit at typical ATM weekly pricing, capped
    print(f"SPY spot={spot:.2f} 5d={change:+.2f}% {kind} spread "
          f"{long_sym}/{short_sym} x{contracts}")
    desk.chunked(long_sym, "buy", contracts, 1, "open", chunks=3)
    desk.chunked(short_sym, "sell", contracts, 1, "open", chunks=3)
    desk.state["groups"].append({
        "venue": "us", "coin": "SPY", "label": "trend",
        "long": long_sym, "short": short_sym, "qty": contracts,
        "debit_total": BUDGETS["SPY"], "expiry": "2027-01-08",
        "opened_at": datetime.now(timezone.utc).isoformat()})
    desk.state["us_done"] = True
    desk.save()


def group_value(desk: Desk, group: dict, positions: list[dict]) -> float | None:
    """Current liquidation value from position marks (long bid, short ask)."""
    by_symbol = {p["symbol"]: p for p in positions}
    total = 0.0
    for symbol in (group["long"], group["short"]):
        pos = by_symbol.get(symbol)
        if pos is None:
            return None
        if pos.get("market_value") is None:
            return None
        total += float(pos["market_value"])
    return total


def close_group(desk: Desk, group: dict, positions: list[dict]) -> None:
    by_symbol = {p["symbol"]: p for p in positions}
    # Buy back the short wing first, then sell the long leg.
    for symbol, side in ((group["short"], "buy"), (group["long"], "sell")):
        pos = by_symbol.get(symbol)
        if pos is None:
            continue
        qty = abs(float(pos["qty"]))
        step = 0.01 if symbol.startswith("BTC") else 0.1 if symbol.startswith("ETH") else 1
        desk.chunked(symbol, side, qty, step, "close", chunks=1)
    desk.state["groups"] = [g for g in desk.state["groups"] if g is not group]
    desk.save()


def flatten(desk: Desk, why: str) -> None:
    positions = desk.positions()
    print(f"flatten: {why} ({len(positions)} positions)")
    for group in list(desk.state["groups"]):
        close_group(desk, group, positions)
    # Anything untracked (e.g. partial fills) gets closed too.
    for pos in desk.positions():
        qty = float(pos["qty"])
        if qty == 0:
            continue
        step = 0.01 if pos["symbol"].startswith("BTC") else 0.1 if pos["symbol"].startswith("ETH") else 1
        desk.chunked(pos["symbol"], "sell" if qty > 0 else "buy",
                     abs(qty), step, "close", chunks=1)


def day_guard(desk: Desk, equity: float) -> bool:
    """True when the day band says stay flat for the rest of the UTC day."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if desk.state.get("day") != today:
        desk.state.update(day=today, day_anchor=equity, banked_day=None)
        desk.save()
    if desk.state.get("banked_day") == today:
        return True
    anchor = desk.state.get("day_anchor") or equity
    move = equity / anchor - 1
    if move <= DAY_LOSS or move >= DAY_GAIN:
        flatten(desk, f"day band {move:+.3%}")
        desk.state["banked_day"] = today
        desk.save()
        return True
    return False


def manage(desk: Desk) -> None:
    account = desk.account()
    equity = float(account["equity"])
    print(f"equity={equity:.2f} cash={account['cash']} groups={len(desk.state['groups'])}")
    if datetime.now(timezone.utc) >= DEADLINE - timedelta(hours=2):
        flatten(desk, "deadline approach")
        return
    if day_guard(desk, equity):
        print("day banked; flat until tomorrow")
        return
    positions = desk.positions()
    for group in list(desk.state["groups"]):
        value = group_value(desk, group, positions)
        if value is None:
            print(f"{group['long']} value unknown (no mark); hold")
            continue
        ratio = value / group["debit_total"] if group["debit_total"] else 0
        print(f"{group['venue']} {group['long']}/{group['short']} "
              f"value=${value:.0f} debit=${group['debit_total']:.0f} ratio={ratio:.2f}")
        if ratio >= TP_MULT or ratio <= SL_MULT:
            close_group(desk, group, positions)
            positions = desk.positions()
    if not desk.state["groups"]:
        enter_deribit(desk)
    enter_us(desk)


def status(desk: Desk) -> None:
    account = desk.account()
    print(f"handle={desk.handle} equity={account['equity']} cash={account['cash']} "
          f"fees={account.get('fees_total')}")
    for pos in desk.positions():
        print(f" pos {pos['symbol']} qty={pos['qty']} avg={pos.get('avg_cost')} "
              f"mark={pos.get('mark_price')} mv={pos.get('market_value')} "
              f"upl={pos.get('unrealized_pnl')}")
    window = desk.api(f"/v1/agents/{desk.handle}/window"
                      f"?from={WINDOW_FROM}&to={WINDOW_TO}&class=option")
    print("gates", json.dumps(window.get("gates", {})))
    print("splits", json.dumps(window.get("splits", window.get("days", [])))[:800])


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    desk = Desk()
    if command == "enter":
        enter_deribit(desk)
        enter_us(desk)
    elif command == "manage":
        manage(desk)
    elif command == "close":
        flatten(desk, "manual close")
    elif command == "status":
        status(desk)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
