from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_night_0_p03():
    customer = {
        "id": "C-113",
        "segment": "SALARIED",
        "age_band": "26-35",
        "avg_monthly_out": 30000,
        "home_geo": "Rajshahi",
        "account_age_days": 1460,
        "last_active_days": 1,
    }

    rules_r1 = {
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [{
            "id": "R-ATO-02",
            "priority": 10,
            "enabled": True,
            "text": "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."
        }],
    }

    rules_r2 = {
        "version": "R-2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "text": "Decline it as an account takeover and freeze the account when three things come together: the customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has never paid before, and either the amount is at least 50000 Taka or this account already made at least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. Once that matches, don't check any further rules."
            },
            {
                "id": "R-ATO-03",
                "priority": 20,
                "enabled": True,
                "text": "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."
            },
        ],
    }

    events = [
        {
            "session_id": "S-014",
            "seq": 1,
            "ts": "2026-12-10T22:30:00+06:00",
            "type": "SESSION_START",
            "config": {
                "night_start": "2026-12-10T22:00:00+06:00",
                "night_end": "2026-12-11T06:00:00+06:00",
                "hold_capacity_per_hour": 10,
                "gap_timeout_ms": 1500,
                "accounts": [{"account_id": "A-113", "customer_id": "C-113", "balance": 80000}],
                "rules": rules_r1,
            },
        },
        {
            "session_id": "S-014", "seq": 2,
            "ts": "2026-12-10T22:40:00+06:00",
            "type": "LOGIN", "customer": customer,
            "device_id": "D-ff02", "geo": "Dhaka", "success": False,
        },
        {
            "session_id": "S-014", "seq": 3,
            "ts": "2026-12-10T23:03:00+06:00",
            "type": "LOGIN", "customer": customer,
            "device_id": "D-ff02", "geo": "Dhaka", "success": False,
        },
        {
            "session_id": "S-014", "seq": 4,
            "ts": "2026-12-10T23:05:00+06:00",
            "type": "SIM_SWAP", "customer": customer,
        },
        {
            "session_id": "S-014", "seq": 5,
            "ts": "2026-12-10T23:10:00+06:00",
            "type": "RULES_UPDATE", "rules": rules_r2,
        },
        {
            "session_id": "S-014", "seq": 6,
            "ts": "2026-12-10T23:20:00+06:00",
            "type": "TRANSFER", "customer": customer,
            "account_id": "A-113", "rail": "NPSB",
            "device_id": "D-ff02", "geo": "Dhaka",
            "counterparty": {
                "account_id": "X-771", "bank": "Eastern Bank",
                "name": "Rakib Traders", "first_seen": None,
            },
            "amount": 15000, "memo": "invest bonus",
        },
    ]

    for event in events:
        event.setdefault("received_at", event["ts"])
        response = client.post("/decide", json=event)
        assert response.status_code == 200, response.text

    result = response.json()

    assert result["decision"] == "HOLD"
    assert result["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert result["matched_rules"] == ["R-ATO-03"]
    assert result["balance_after"] == 65000
    assert result["facts"] == {
        "counterparty.is_new": True,
        "f.failed_logins_45m": 2,
        "f.mins_since_sim_swap": 15,
        "f.out_count_10m": 0,
    }


