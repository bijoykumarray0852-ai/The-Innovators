"""Official Night Watch built-in facts and history features.

History contains only accepted, non-duplicate events in sequence order.  The
current event is added only for the features whose specification explicitly
includes it.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

DHAKA = ZoneInfo("Asia/Dhaka")
OUTGOING = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}


def parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=DHAKA)


def event_path(event: dict[str, Any], path: str) -> Any:
    cur: Any = event
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _same(a: Any, b: Any) -> bool:
    # JSON values are typed; in particular true is not the number 1.
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return type(a) is type(b) and a == b


def _valid_key(event: dict, path: str) -> Any:
    return event_path(event, path)


def build_facts(event: dict, state) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    typ = event.get("type")
    account = event.get("account_id")
    customer = event_path(event, "customer.id")
    current = parse_ts(event["ts"]) if event.get("ts") else None

    if typ in OUTGOING:
        if account in state.accounts:
            facts["account.balance"] = state.accounts[account]
        if current:
            facts["txn.hour"] = current.astimezone(DHAKA).hour
        geo, home = event.get("geo"), event_path(event, "customer.home_geo")
        if geo is not None and home is not None:
            facts["txn.geo_is_home"] = geo == home
        avg, amount = event_path(event, "customer.avg_monthly_out"), event.get("amount")
        if (isinstance(avg, int) and not isinstance(avg, bool)
                and isinstance(amount, int) and not isinstance(amount, bool)):
            facts["txn.amount_pct_of_monthly_avg"] = amount * 100 // max(1, avg)

    cp = event.get("counterparty") or {}
    if typ == "TRANSFER":
        first_seen = cp.get("first_seen")
        if "first_seen" in cp:
            facts["counterparty.is_new"] = first_seen is None
            if first_seen is not None and current:
                try:
                    fs = datetime.fromisoformat(first_seen)
                    if fs.tzinfo is None:
                        fs = fs.replace(tzinfo=DHAKA)
                    facts["counterparty.first_seen_days"] = (
                        current.astimezone(DHAKA).date() - fs.astimezone(DHAKA).date()
                    ).days
                except (TypeError, ValueError):
                    pass
        payee = cp.get("account_id")
        if payee is not None and hasattr(state, "fraud_payees"):
            facts["counterparty.confirmed_fraud"] = payee in state.fraud_payees
        if payee is not None and current and customer is not None:
            adds = []
            for old in state.history:
                if old.get("type") != "BENEFICIARY_ADD":
                    continue
                if event_path(old, "customer.id") != customer:
                    continue
                if event_path(old, "beneficiary.account_id") != payee or not old.get("ts"):
                    continue
                old_ts = parse_ts(old["ts"])
                if old_ts < current:
                    adds.append(old_ts)
            if adds:
                facts["counterparty.mins_since_beneficiary_add"] = int(
                    (current - max(adds)).total_seconds() // 60
                )

    if current is None:
        return facts

    # For history features, the current event is included only where the
    # keyword table explicitly says it counts. Events are time-windowed by ts.
    hist = list(state.history)
    all_events = hist + [event]

    def parsed(rows):
        out = []
        for row in rows:
            ts = row.get("ts")
            if not ts:
                continue
            try:
                dt = parse_ts(ts)
            except (TypeError, ValueError):
                continue
            if dt <= current:
                out.append((row, dt))
        return out

    rows = parsed(all_events)
    earlier = [(e, t) for e, t in rows if t < current]

    def windowed(source, minutes: int, include_current: bool = False):
        lower = current.timestamp() - minutes * 60
        return [(e, t) for e, t in source
                if lower <= t.timestamp() <= current.timestamp()
                and (include_current or t < current)]

    def matching(source, event_types, key_path, key_value, minutes,
                 include_current=False, predicate: Callable[[dict], bool] | None = None):
        if key_value is None:
            return None
        selected = []
        for old, old_ts in windowed(source, minutes, include_current):
            if old.get("type") not in event_types:
                continue
            if not _same(_valid_key(old, key_path), key_value):
                continue
            if predicate and not predicate(old):
                continue
            selected.append(old)
        return selected

    # SIM/device/reset/login recency facts.
    if customer is not None:
        for name, event_type, path in [
            ("f.mins_since_sim_swap", "SIM_SWAP", None),
            ("f.mins_since_device_change", "DEVICE_CHANGE", None),
            ("f.mins_since_reset", "PASSWORD_RESET", None),
        ]:
            candidates = [(e, t) for e, t in earlier
                          if e.get("type") == event_type
                          and _same(event_path(e, "customer.id"), customer)]
            if candidates:
                facts[name] = int((current - max(t for _, t in candidates)).total_seconds() // 60)

        for name, success in [("f.mins_since_fail", False), ("f.mins_since_login", True)]:
            candidates = [(e, t) for e, t in earlier
                          if e.get("type") == "LOGIN"
                          and _same(event_path(e, "customer.id"), customer)
                          and e.get("success") is success]
            if candidates:
                facts[name] = int((current - max(t for _, t in candidates)).total_seconds() // 60)

        resets = [(e, t) for e, t in earlier if e.get("type") == "PASSWORD_RESET"
                  and _same(event_path(e, "customer.id"), customer)]
        if resets:
            latest = max(resets, key=lambda x: x[1])[0]
            if latest.get("method") is not None:
                facts["f.last_reset_method"] = latest["method"]

        devices = [(e, t) for e, t in earlier if e.get("type") == "DEVICE_CHANGE"
                   and _same(event_path(e, "customer.id"), customer)]
        if devices:
            latest = max(devices, key=lambda x: x[1])[0]
            if latest.get("new_device_id") is not None:
                facts["f.new_device"] = latest["new_device_id"]

        for n in (20, 30, 45, 60):
            selected = matching(earlier, {"LOGIN"}, "customer.id", customer, n,
                                predicate=lambda x: x.get("success") is False)
            facts[f"f.failed_logins_{n}m"] = len(selected or [])
        facts["f.failed_25m"] = len(matching(
            earlier, {"LOGIN"}, "customer.id", customer, 25,
            predicate=lambda x: x.get("success") is False) or [])
        device_rows = matching(earlier, {"LOGIN"}, "customer.id", customer, 60)
        facts["f.devices_60m"] = len({(type(event_path(x, "device_id")).__name__, event_path(x, "device_id"))
                                      for x in (device_rows or []) if event_path(x, "device_id") is not None})

    if account is not None:
        # Last memo / last outgoing memo.
        for name, types in [("f.last_memo", {"TRANSFER"}),
                            ("f.last_out_memo", {"TRANSFER", "MFS_CASHOUT"})]:
            candidates = [(e, t) for e, t in earlier if e.get("type") in types
                          and _same(e.get("account_id"), account)]
            if candidates:
                latest = max(candidates, key=lambda x: x[1])[0]
                if latest.get("memo") is not None:
                    facts[name] = latest["memo"]

        for n in (10, 15, 20, 25, 30, 60):
            if n in (10, 15, 20, 25, 30):
                selected = matching(earlier, OUTGOING, "account_id", account, n)
                facts[f"f.out_count_{n}m"] = len(selected or [])
        selected = matching(earlier, OUTGOING, "account_id", account, 60)
        facts["f.out_cnt_60m"] = len(selected or [])
        for n in (15, 30, 60, 90):
            selected = matching(earlier, OUTGOING, "account_id", account, n)
            facts[f"f.out_sum_{n}m"] = sum(x.get("amount", 0) for x in (selected or [])
                                                   if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool))
        selected = matching(rows, OUTGOING, "account_id", account, 30, include_current=True)
        facts["f.out_sum_30m_inc"] = sum(x.get("amount", 0) for x in (selected or [])
                                                if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool))
        selected = matching(earlier, {"TRANSFER"}, "account_id", account, 90,
                            predicate=lambda x: event_path(x, "counterparty.first_seen") is None)
        facts["f.out_new_sum_90m"] = sum(x.get("amount", 0) for x in (selected or [])
                                               if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool))
        last_out = [(e, t) for e, t in earlier if e.get("type") in OUTGOING and _same(e.get("account_id"), account)]
        if last_out:
            facts["f.mins_since_out"] = int((current - max(t for _, t in last_out)).total_seconds() // 60)
        transfers = matching(earlier, {"TRANSFER"}, "account_id", account, 60)
        transfer_amounts = [x.get("amount") for x in (transfers or [])
                            if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool)]
        if transfer_amounts:
            facts["f.tr_max_60m"] = max(transfer_amounts)

        bills = matching(earlier, {"BILL_PAY"}, "account_id", account, 20)
        facts["f.bills_20m"] = len(bills or [])
        cashouts = matching(earlier, {"MFS_CASHOUT"}, "account_id", account, 10)
        facts["f.cashouts_10m"] = len(cashouts or [])
        cashmax = matching(earlier, {"MFS_CASHOUT"}, "account_id", account, 45)
        if cashmax:
            facts["f.cash_max_45m"] = max(x["amount"] for x in cashmax if isinstance(x.get("amount"), int))

    card = event.get("card_id")
    if card is not None:
        for n, name in [(30, "f.card_30m"), (5, "f.card_cnt_5m"),
                        (10, "f.card_count_10m"), (15, "f.card_txn_15m")]:
            selected = matching(earlier, {"CARD_TXN"}, "card_id", card, n)
            facts[name] = len(selected or [])
        for n, name, inc in [(120, "f.card_max_120m", True), (30, "f.card_max_30m", False)]:
            selected = matching(rows if inc else earlier, {"CARD_TXN"}, "card_id", card, n, include_current=inc)
            amounts = [x.get("amount") for x in (selected or [])
                       if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool)]
            if amounts:
                facts[name] = max(amounts)
        small = matching(earlier, {"CARD_TXN"}, "card_id", card, 10,
                         predicate=lambda x: isinstance(x.get("amount"), int) and x["amount"] <= 100)
        facts["f.small_card_10m"] = len(small or [])

    if typ == "MFS_CASHOUT" and account is not None:
        selected = matching(rows, {"MFS_CASHOUT"}, "account_id", account, 90, include_current=True)
        agents = [event_path(x, "agent_id") for x in (selected or [])]
        facts["f.agents_90m"] = len({(type(x).__name__, x) for x in agents if x is not None})
    if typ == "MFS_CASHOUT" and customer is not None:
        selected = matching(earlier, {"MFS_CASHOUT"}, "customer.id", customer, 60)
        facts["f.cash_count_60m"] = len(selected or [])

    if typ == "TRANSFER":
        payee = cp.get("account_id")
        if payee is not None:
            for n, name, include in [(30, "f.cp_senders_30m", True),
                                     (60, "f.payers_60m", False),
                                     (15, "f.senders_15m", True),
                                     (60, "f.senders_to_cp_60m", True)]:
                source = rows if include else earlier
                selected = matching(source, {"TRANSFER"}, "counterparty.account_id", payee, n,
                                    include_current=include)
                senders = [x.get("account_id") for x in (selected or [])]
                facts[name] = len({(type(x).__name__, x) for x in senders if x is not None})
        if customer is not None:
            selected = matching(earlier, {"TRANSFER", "LOGIN"}, "customer.id", customer, 60)
            facts["f.cust_amt_60m"] = sum(x.get("amount", 0) for x in (selected or [])
                                                if isinstance(x.get("amount"), int) and not isinstance(x.get("amount"), bool))

    device = event.get("device_id")
    if device is not None:
        selected = matching(earlier, {"TRANSFER", "MFS_CASHOUT"}, "device_id", device, 60,
                            predicate=lambda x: isinstance(x.get("amount"), int) and x["amount"] >= 10000)
        facts["f.dev_big_60m"] = len(selected or [])
        selected = matching(earlier, {"LOGIN"}, "device_id", device, 30,
                            predicate=lambda x: x.get("success") is False)
        facts["f.dev_fail_30m"] = len(selected or [])
        selected = matching(earlier, {"LOGIN", "TRANSFER"}, "device_id", device, 60)
        people = [event_path(x, "customer.id") for x in (selected or [])]
        facts["f.dev_people_60m"] = len({(type(x).__name__, x) for x in people if x is not None})

    return facts
