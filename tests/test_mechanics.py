from app.engine import NightWatch
from app.state import SessionState


def make_engine(capacity=1):
    engine = NightWatch()
    state = SessionState(session_id="M-1")
    state.accounts["A-1"] = 1000
    state.accounts["A-2"] = 100
    state.hold_capacity_per_hour = capacity
    state.ruleset = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [{
            "id": "R-HOLD",
            "when": {"fact": "event.amount", "op": "gte", "value": 1},
            "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"},
            "stop": True,
        }],
    }
    state.next_seq = 2
    engine.sessions["M-1"] = state
    return engine, state


def transfer(seq=2):
    return {
        "session_id": "M-1", "seq": seq, "type": "TRANSFER",
        "ts": "2026-12-10T22:10:00+06:00",
        "customer": {"id": "C-1", "home_geo": "Dhaka", "avg_monthly_out": 1000},
        "account_id": "A-1", "amount": 200, "rail": "INTERNAL",
        "device_id": "D-1", "geo": "Dhaka",
        "counterparty": {"account_id": "A-2", "first_seen": None},
    }


def test_hold_reserves_and_fraud_verdict_releases_once():
    engine, state = make_engine(1)
    status, response = engine._process_ordered(transfer())
    assert status == 200
    assert response["decision"] == "HOLD"
    assert response["balance_after"] == 800
    assert state.accounts["A-2"] == 100

    verdict = {"session_id": "M-1", "seq": 3, "type": "ANALYST_VERDICT",
               "ref_seq": 2, "verdict": "FRAUD"}
    engine._process_ordered(verdict)
    assert state.accounts["A-1"] == 1000
    assert state.accounts["A-2"] == 100

    verdict2 = {**verdict, "seq": 4}
    engine._process_ordered(verdict2)
    assert state.accounts["A-1"] == 1000


def test_legit_verdict_captures_hold_and_credits_internal_payee():
    engine, state = make_engine(1)
    engine._process_ordered(transfer())
    verdict = {"session_id": "M-1", "seq": 3, "type": "ANALYST_VERDICT",
               "ref_seq": 2, "verdict": "LEGIT"}
    engine._process_ordered(verdict)
    assert state.accounts["A-1"] == 800
    assert state.accounts["A-2"] == 300


def test_hold_capacity_exceeded_converts_to_approve():
    engine, state = make_engine(0)
    status, response = engine._process_ordered(transfer())
    assert status == 200
    assert response["decision"] == "APPROVE"
    assert response["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert response["matched_rules"] == ["R-HOLD"]
    assert state.accounts["A-1"] == 800
    assert 2 not in state.holds


def test_fraud_verdict_marks_transfer_payee_as_confirmed_fraud():
    engine, state = make_engine(1)
    engine._process_ordered(transfer())
    engine._process_ordered({"session_id": "M-1", "seq": 3,
                             "type": "ANALYST_VERDICT", "ref_seq": 2,
                             "verdict": "FRAUD"})
    assert "A-2" in state.fraud_payees
