from dataclasses import dataclass, field
from typing import Any
import threading

@dataclass
class SessionState:
    session_id: str
    accounts: dict[str, int] = field(default_factory=dict)
    frozen: set[str] = field(default_factory=set)
    ruleset: dict[str, Any] | None = None
    processed: dict[int, tuple[dict[str, Any], int, dict[str, Any]]] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    holds: dict[int, dict[str, Any]] = field(default_factory=dict)
    hold_usage: dict[str, int] = field(default_factory=dict)
    hold_capacity_per_hour: int = 2**31 - 1
    fraud_payees: set[str] = field(default_factory=set)
    next_seq: int = 1
    gap_timeout_ms: int = 1500
    pending: dict[int, tuple[dict[str, Any], float, Any]] = field(default_factory=dict)
    condition: threading.Condition = field(default_factory=threading.Condition)
