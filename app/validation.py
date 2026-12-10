"""Request validation against Night Watch Problem Statement §7 and §8.4."""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

from .errors import ApiError

EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE",
    "LOGIN", "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE",
    "SALARY_CREDIT", "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
OUTGOING = MONEY_OUT

REQUIRED = {
    "SESSION_START": ["config"], "RULES_UPDATE": ["rules"],
    "LOGIN": ["customer", "device_id", "geo", "success"],
    "SIM_SWAP": ["customer"],
    "DEVICE_CHANGE": ["customer", "old_device_id", "new_device_id"],
    "PASSWORD_RESET": ["customer", "device_id", "method"],
    "BENEFICIARY_ADD": ["customer", "beneficiary"],
    "TRANSFER": ["customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty"],
    "MFS_CASHOUT": ["customer", "account_id", "amount", "agent_id", "geo"],
    "CARD_TXN": ["customer", "account_id", "amount", "card_id", "merchant", "entry_mode"],
    "BILL_PAY": ["customer", "account_id", "amount", "biller_category"],
    "SALARY_CREDIT": ["customer", "account_id", "amount", "source"],
    "REMITTANCE_IN": ["customer", "account_id", "amount", "source_country"],
    "ANALYST_VERDICT": ["ref_seq", "verdict"],
    "SESSION_END": [],
}

TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
CUSTOMER_SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}


def _bad():
    raise ApiError(400, "INVALID_FIELD")


def _string(value: Any) -> bool:
    return isinstance(value, str)


def _integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value):
        _bad()
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        _bad()


def _customer(value: Any):
    if not isinstance(value, dict):
        _bad()
    required = ("id", "segment", "age_band", "account_age_days", "last_active_days",
                "avg_monthly_out", "home_geo")
    if any(k not in value or value[k] is None for k in required):
        raise ApiError(400, "MISSING_FIELD")
    if (not _string(value["id"]) or value["segment"] not in CUSTOMER_SEGMENTS
            or value["age_band"] not in AGE_BANDS
            or any(not _integer(value[k]) or value[k] < 0
                   for k in ("account_age_days", "last_active_days", "avg_monthly_out"))
            or not _string(value["home_geo"])):
        _bad()


def _object_fields(obj: Any, fields: tuple[str, ...], nullable: set[str] | None = None):
    nullable = nullable or set()
    if not isinstance(obj, dict):
        _bad()
    if any(k not in obj for k in fields):
        raise ApiError(400, "MISSING_FIELD")
    for k in fields:
        if obj[k] is None and k not in nullable:
            raise ApiError(400, "MISSING_FIELD")
        if obj[k] is not None and not _string(obj[k]):
            _bad()


def validate_event(e: dict):
    if not isinstance(e, dict):
        raise ApiError(400, "MALFORMED_JSON")
    for k in ("session_id", "seq", "type", "ts", "received_at"):
        if k not in e or e[k] is None:
            raise ApiError(400, "MISSING_FIELD")
    if not _string(e["session_id"]) or not _integer(e["seq"]) or e["seq"] < 1:
        _bad()
    if not _string(e["type"]):
        _bad()
    if e["type"] not in EVENT_TYPES:
        raise ApiError(400, "UNKNOWN_TYPE")
    ts = _timestamp(e["ts"])
    received = _timestamp(e["received_at"])
    if received < ts:
        _bad()

    for key in REQUIRED[e["type"]]:
        if key not in e or e[key] is None:
            raise ApiError(400, "MISSING_FIELD")

    typ = e["type"]
    if "customer" in REQUIRED.get(typ, []):
        _customer(e["customer"])

    string_fields = {
        "LOGIN": ("device_id", "geo"),
        "DEVICE_CHANGE": ("old_device_id", "new_device_id"),
        "PASSWORD_RESET": ("device_id", "method"),
        "TRANSFER": ("account_id", "rail", "device_id", "geo"),
        "MFS_CASHOUT": ("account_id", "agent_id", "geo"),
        "CARD_TXN": ("account_id", "card_id", "entry_mode"),
        "BILL_PAY": ("account_id", "biller_category"),
        "SALARY_CREDIT": ("account_id", "source"),
        "REMITTANCE_IN": ("account_id", "source_country"),
    }
    for key in string_fields.get(typ, ()):
        if not _string(e[key]):
            _bad()

    if typ in MONEY_OUT | MONEY_IN:
        if not _integer(e.get("amount")) or e["amount"] <= 0:
            _bad()
    if typ == "LOGIN" and not isinstance(e["success"], bool):
        _bad()
    if typ == "TRANSFER":
        if e["rail"] not in {"NPSB", "BEFTN", "RTGS", "INTERNAL"}:
            _bad()
        cp = e["counterparty"]
        _object_fields(cp, ("account_id", "bank", "name", "first_seen"), {"first_seen"})
        if not _string(cp["account_id"]):
            _bad()
        if cp["first_seen"] is not None:
            if not _string(cp["first_seen"]):
                _bad()
            try:
                date.fromisoformat(cp["first_seen"])
            except ValueError:
                _bad()
        if cp["first_seen"] is not None and len(cp["first_seen"]) != 10:
            _bad()
    if typ == "CARD_TXN":
        if e["entry_mode"] not in {"ONLINE", "POS"}:
            _bad()
        _object_fields(e["merchant"], ("id", "category", "country"))
    if typ == "BENEFICIARY_ADD":
        _object_fields(e["beneficiary"], ("account_id", "bank", "name"))
    if typ == "ANALYST_VERDICT":
        if not _integer(e["ref_seq"]) or e["ref_seq"] < 1 or e["ref_seq"] >= e["seq"]:
            _bad()
        if e["verdict"] not in {"FRAUD", "LEGIT"}:
            _bad()

    if "memo" in e and e["memo"] is not None and not _string(e["memo"]):
        _bad()

    if typ == "SESSION_START":
        config = e["config"]
        if not isinstance(config, dict):
            _bad()
        for key in ("night_start", "night_end", "hold_capacity_per_hour", "gap_timeout_ms", "accounts", "rules"):
            if key not in config or config[key] is None:
                raise ApiError(400, "MISSING_FIELD")
        start, end = _timestamp(config["night_start"]), _timestamp(config["night_end"])
        if end <= start:
            _bad()
        if not _integer(config["hold_capacity_per_hour"]) or config["hold_capacity_per_hour"] < 0:
            _bad()
        if not _integer(config["gap_timeout_ms"]) or config["gap_timeout_ms"] <= 0:
            _bad()
        if not isinstance(config["accounts"], list):
            _bad()
        seen = set()
        for account in config["accounts"]:
            if not isinstance(account, dict):
                _bad()
            for key in ("account_id", "customer_id", "balance"):
                if key not in account or account[key] is None:
                    raise ApiError(400, "MISSING_FIELD")
            if (not _string(account["account_id"]) or not _string(account["customer_id"])
                    or not _integer(account["balance"]) or account["balance"] < 0
                    or account["account_id"] in seen):
                _bad()
            seen.add(account["account_id"])
