from types import SimpleNamespace

from app.features import build_facts


def state(history=None, accounts=None):
    return SimpleNamespace(
        history=history or [],
        accounts=accounts or {"A1": 100000},
        fraud_payees=set(),
    )


def ev(seq, typ, ts, **fields):
    return {"session_id": "S", "seq": seq, "type": typ,
            "ts": ts, "customer": {"id": "C1", "avg_monthly_out": 10000}, **fields}


def test_feature_windows_current_event_and_keys():
    history = [
        ev(1, "LOGIN", "2026-12-10T10:00:00+06:00", device_id="D1", success=False),
        ev(2, "TRANSFER", "2026-12-10T10:05:00+06:00", account_id="A1",
           device_id="D1", amount=5000,
           counterparty={"account_id": "P1", "first_seen": None}),
        ev(3, "MFS_CASHOUT", "2026-12-10T10:08:00+06:00", account_id="A1",
           device_id="D1", agent_id="AG1", amount=2000),
        ev(4, "TRANSFER", "2026-12-10T10:09:00+06:00", account_id="A2",
           device_id="D2", amount=3000,
           counterparty={"account_id": "P1", "first_seen": None}),
    ]
    current = ev(5, "TRANSFER", "2026-12-10T10:10:00+06:00", account_id="A1",
                 device_id="D1", amount=7000,
                 counterparty={"account_id": "P1", "first_seen": None})
    facts = build_facts(current, state(history))

    assert facts["f.out_count_10m"] == 2
    assert facts["f.out_sum_30m_inc"] == 14000
    assert facts["f.out_new_sum_90m"] == 5000
    assert facts["f.cp_senders_30m"] == 2  # A1 current + A2 earlier
    assert facts["f.payers_60m"] == 2       # earlier senders only
    assert facts["f.senders_to_cp_60m"] == 2
    assert facts["f.dev_big_60m"] == 0      # current event is excluded
    assert facts["txn.amount_pct_of_monthly_avg"] == 70


def test_latest_event_and_missing_feature_values():
    history = [
        ev(1, "SIM_SWAP", "2026-12-10T09:00:00+06:00"),
        ev(2, "DEVICE_CHANGE", "2026-12-10T09:20:00+06:00",
           old_device_id="D0", new_device_id="D1"),
        ev(3, "LOGIN", "2026-12-10T09:40:00+06:00", device_id="D1", success=True),
        ev(4, "PASSWORD_RESET", "2026-12-10T09:45:00+06:00", device_id="D1", method="SMS_OTP"),
    ]
    current = ev(5, "BILL_PAY", "2026-12-10T10:00:00+06:00", account_id="A1",
                 amount=100, biller_category="ELECTRICITY")
    facts = build_facts(current, state(history))
    assert facts["f.mins_since_sim_swap"] == 60
    assert facts["f.mins_since_device_change"] == 40
    assert facts["f.mins_since_login"] == 20
    assert facts["f.mins_since_reset"] == 15
    assert facts["f.last_reset_method"] == "SMS_OTP"
    assert facts["f.new_device"] == "D1"
    assert "f.card_30m" not in facts
    assert "counterparty.is_new" not in facts
