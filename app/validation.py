from datetime import datetime
from .errors import ApiError

EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE",
    "LOGIN", "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE",
    "SALARY_CREDIT", "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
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

def validate_event(e: dict):
    if not isinstance(e, dict):
        raise ApiError(400, "MALFORMED_JSON")
    for k in ("session_id", "seq", "type"):
        if k not in e or e[k] is None:
            raise ApiError(400, "MISSING_FIELD")
    if not isinstance(e["session_id"], str) or not isinstance(e["seq"], int) or isinstance(e["seq"], bool):
        raise ApiError(400, "INVALID_FIELD")
    if e["seq"] < 1:
        raise ApiError(400, "INVALID_FIELD")
    if e["type"] not in EVENT_TYPES:
        raise ApiError(400, "UNKNOWN_TYPE")
    for k in REQUIRED.get(e["type"], []):
        if k not in e or e[k] is None:
            raise ApiError(400, "MISSING_FIELD")
    if e.get("ts") is not None:
        try:
            datetime.fromisoformat(e["ts"])
        except (TypeError, ValueError):
            raise ApiError(400, "INVALID_FIELD")
    if e["type"] in MONEY_OUT | MONEY_IN:
        amount = e.get("amount")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ApiError(400, "INVALID_FIELD")
    if e["type"] == "TRANSFER" and e.get("rail") not in {"NPSB", "BEFTN", "RTGS", "INTERNAL"}:
        raise ApiError(400, "INVALID_FIELD")
    if e["type"] == "CARD_TXN" and e.get("entry_mode") not in {"ONLINE", "POS"}:
        raise ApiError(400, "INVALID_FIELD")
    if e["type"] == "ANALYST_VERDICT" and e.get("verdict") not in {"FRAUD", "LEGIT"}:
        raise ApiError(400, "INVALID_FIELD")
    if e["type"] == "ANALYST_VERDICT" and (
        not isinstance(e.get("ref_seq"), int) or isinstance(e.get("ref_seq"), bool)
        or e["ref_seq"] < 1
    ):
        raise ApiError(400, "INVALID_FIELD")
