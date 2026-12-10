import time
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_out_of_order_events_are_processed_in_sequence():
    sid = "T-OOO-01"

    start = {
        "session_id": sid,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 1500,
            "accounts": [
                {"account_id": "A-1", "customer_id": "C-1", "balance": 1000}
            ],
            "rules": {
                "version": "v1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }

    assert client.post("/decide", json=start).status_code == 200

    def credit(seq, amount):
        return {
            "session_id": sid,
            "seq": seq,
            "type": "SALARY_CREDIT",
            "ts": f"2026-12-10T22:{seq:02d}:00+06:00",
            "received_at": f"2026-12-10T22:{seq:02d}:00+06:00",
            "customer": {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"},
            "account_id": "A-1",
            "amount": amount,
            "source": "Employer",
        }

    # Process sequence 2 first: balance becomes 1010.
    assert client.post("/decide", json=credit(2, 10)).json()["balance_after"] == 1010

    with ThreadPoolExecutor(max_workers=2) as pool:
        # Send sequence 4 first.
        future4 = pool.submit(client.post, "/decide", json=credit(4, 300))
        time.sleep(0.05)

        # Send sequence 3 while sequence 4 is waiting.
        response3 = client.post("/decide", json=credit(3, 200))
        response4 = future4.result(timeout=5)

    assert response3.status_code == 200, response3.text
    assert response4.status_code == 200, response4.text

    assert response3.json()["balance_after"] == 1210
    assert response4.json()["balance_after"] == 1510


def test_missing_sequence_times_out_and_late_event_is_stale():
    sid = "T-OOO-TIMEOUT"

    start = {
        "session_id": sid,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "gap_timeout_ms": 100,
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 1500,
            "accounts": [
                {"account_id": "A-1", "customer_id": "C-1", "balance": 1000}
            ],
            "rules": {
                "version": "v1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }

    assert client.post("/decide", json=start).status_code == 200

    event4 = {
        "session_id": sid,
        "seq": 4,
        "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:04:00+06:00",
        "received_at": "2026-12-10T22:04:00+06:00",
        "customer": {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"},
        "account_id": "A-1",
        "amount": 300,
        "source": "Employer",
    }

    response4 = client.post("/decide", json=event4)
    assert response4.status_code == 200
    assert response4.json()["balance_after"] == 1300

    late_event3 = {
        "session_id": sid,
        "seq": 3,
        "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:03:00+06:00",
        "received_at": "2026-12-10T22:03:00+06:00",
        "customer": {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"},
        "account_id": "A-1",
        "amount": 200,
        "source": "Employer",
    }

    late_response = client.post("/decide", json=late_event3)
    assert late_response.status_code == 409
    assert late_response.json()["error"] == "STALE_SEQ"


def test_duplicate_event_replays_identical_response():
    sid = "T-OOO-DUP"

    start = {
        "session_id": sid,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 1500,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
            "rules": {"version": "v1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }

    assert client.post("/decide", json=start).status_code == 200

    event = {
        "session_id": sid,
        "seq": 2,
        "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:02:00+06:00",
        "received_at": "2026-12-10T22:02:00+06:00",
        "customer": {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"},
        "account_id": "A-1",
        "amount": 100,
        "source": "Employer",
    }

    first = client.post("/decide", json=event)
    second = client.post("/decide", json=event)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert second.json()["balance_after"] == 1100


def test_same_sequence_different_payload_returns_mismatch():
    sid = "T-OOO-MISMATCH"

    start = {
        "session_id": sid,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 1500,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
            "rules": {"version": "v1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
        },
    }

    assert client.post("/decide", json=start).status_code == 200

    event = {
        "session_id": sid,
        "seq": 2,
        "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:02:00+06:00",
        "received_at": "2026-12-10T22:02:00+06:00",
        "customer": {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100, "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"},
        "account_id": "A-1",
        "amount": 100,
        "source": "Employer",
    }

    assert client.post("/decide", json=event).status_code == 200

    changed = {**event, "amount": 200}
    response = client.post("/decide", json=changed)

    assert response.status_code == 409
    assert response.json()["error"] == "PAYLOAD_MISMATCH"
