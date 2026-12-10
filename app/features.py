"""Feature calculation for Night Watch."""

from datetime import datetime
from typing import Any


OUTGOING_TYPES = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def event_path(event: dict[str, Any], path: str) -> Any:
    cur: Any = event
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def build_facts(event: dict, state) -> dict[str, Any]:
    facts: dict[str, Any] = {}

    event_type = event.get("type")
    account_id = event.get("account_id")
    customer_id = event_path(event, "customer.id")
    current_ts = parse_ts(event["ts"]) if event.get("ts") else None

    # Built-in facts
    if event_type in OUTGOING_TYPES:
        if account_id in state.accounts:
            facts["account.balance"] = state.accounts[account_id]

        if current_ts:
            facts["txn.hour"] = current_ts.hour

        geo = event.get("geo")
        home = event_path(event, "customer.home_geo")

        if geo is not None and home is not None:
            facts["txn.geo_is_home"] = geo == home

        avg = event_path(event, "customer.avg_monthly_out")
        amount = event.get("amount")

        if (
            isinstance(avg, int) and not isinstance(avg, bool)
            and isinstance(amount, int) and not isinstance(amount, bool)
        ):
            facts["txn.amount_pct_of_monthly_avg"] = (
                amount * 100 // max(1, avg)
            )

    if event_type == "TRANSFER":
        cp = event.get("counterparty") or {}
        if "first_seen" in cp:
            facts["counterparty.is_new"] = cp["first_seen"] is None

    # P-03 historical features
    if current_ts is None or customer_id is None:
        return facts

    customer_events = []

    for previous in state.history:
        previous_ts_value = previous.get("ts")
        if not previous_ts_value:
            continue

        previous_customer = event_path(previous, "customer.id")
        if previous_customer != customer_id:
            continue

        previous_ts = parse_ts(previous_ts_value)

        # Only events strictly before the current event are considered.
        if previous_ts >= current_ts:
            continue

        customer_events.append((previous, previous_ts))

    # Minutes since the latest SIM swap
    sim_swaps = [
        previous_ts
        for previous, previous_ts in customer_events
        if previous.get("type") == "SIM_SWAP"
    ]

    if sim_swaps:
        latest_swap = max(sim_swaps)
        facts["f.mins_since_sim_swap"] = int(
            (current_ts - latest_swap).total_seconds() // 60
        )

    # Failed login attempts during the preceding 45 minutes
    window_start = current_ts.timestamp() - 45 * 60

    facts["f.failed_logins_45m"] = sum(
        1
        for previous, previous_ts in customer_events
        if previous.get("type") == "LOGIN"
        and previous.get("success") is False
        and previous_ts.timestamp() >= window_start
    )

    # Previous outgoing transactions from the same account in 10 minutes
    if account_id is not None:
        window_start = current_ts.timestamp() - 10 * 60

        facts["f.out_count_10m"] = sum(
            1
            for previous in state.history
            if previous.get("type") in OUTGOING_TYPES
            and previous.get("account_id") == account_id
            and previous.get("ts")
            and current_ts > parse_ts(previous["ts"])
            and parse_ts(previous["ts"]).timestamp() >= window_start
        )

    return facts
