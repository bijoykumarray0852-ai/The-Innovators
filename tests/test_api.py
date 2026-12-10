from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def start(session="T-1", balance=1000):
    return {"session_id":session,"seq":1,"type":"SESSION_START","ts":"2026-12-10T22:00:00+06:00","received_at":"2026-12-10T22:00:00+06:00","config":{"night_start":"2026-12-10T22:00:00+06:00","night_end":"2026-12-11T06:00:00+06:00","hold_capacity_per_hour":10,"gap_timeout_ms":1500,"accounts":[{"account_id":"A-1","customer_id":"C-1","balance":balance}],"rules":{"version":"v1","default":{"decision":"APPROVE","reason":"NONE"},"rules":[]}}}

def test_health():
    assert client.get("/health").json() == {"status":"ok"}

def test_start_ack_and_duplicate():
    event = start("T-duplicate")
    first = client.post("/decide", json=event)
    second = client.post("/decide", json=event)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()

def test_incoming_money_credited():
    client.post("/decide", json=start("T-credit", 500))
    event = {"session_id":"T-credit","seq":2,"type":"SALARY_CREDIT","ts":"2026-12-10T22:10:00+06:00","received_at":"2026-12-10T22:10:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":100,"last_active_days":1,"avg_monthly_out":1000,"home_geo":"Dhaka"},"account_id":"A-1","amount":250,"source":"Employer"}
    response = client.post("/decide", json=event)
    assert response.status_code == 200
    assert response.json()["balance_after"] == 750

def test_sessions_are_isolated():
    client.post("/decide", json=start("T-iso-a", 100))
    client.post("/decide", json=start("T-iso-b", 900))
    def credit(sid):
        return {"session_id":sid,"seq":2,"type":"SALARY_CREDIT","ts":"2026-12-10T22:10:00+06:00","received_at":"2026-12-10T22:10:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":100,"last_active_days":1,"avg_monthly_out":1000,"home_geo":"Dhaka"},"account_id":"A-1","amount":1,"source":"x"}
    a = client.post("/decide", json=credit("T-iso-a")).json()["balance_after"]
    b = client.post("/decide", json=credit("T-iso-b")).json()["balance_after"]
    assert (a, b) == (101, 901)
