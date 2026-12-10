from copy import deepcopy
import time
import threading
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import Future, ThreadPoolExecutor
from .errors import ApiError
from .state import SessionState
from .validation import MONEY_IN, MONEY_OUT
from .rules import compile_ruleset, evaluate_rules, RuleCompilationError, referenced_facts
from .features import build_facts

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}

class NightWatch:
    def __init__(self):
        self.sessions: dict[str, SessionState] = {}
        self._sessions_lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=64)

    def decide(self, e: dict):
        sid, seq, typ = e["session_id"], e["seq"], e["type"]

        if typ == "SESSION_START":
            with self._sessions_lock:
                return self._process_ordered(e)

        with self._sessions_lock:
            state = self.sessions.get(sid)

        if state is None:
            raise ApiError(400, "UNKNOWN_SESSION")

        with state.condition:
            if seq in state.processed:
                old_event, status, body = state.processed[seq]
                if old_event != e:
                    raise ApiError(409, "PAYLOAD_MISMATCH")
                return status, deepcopy(body)

            if seq < state.next_seq:
                raise ApiError(409, "STALE_SEQ")

            existing = state.pending.get(seq)
            if existing is not None:
                old_event, _, future = existing
                if old_event != e:
                    raise ApiError(409, "PAYLOAD_MISMATCH")
            else:
                future = Future()
                state.pending[seq] = (deepcopy(e), time.monotonic(), future)
                state.condition.notify_all()

            while not future.done():
                expected = state.next_seq

                if expected in state.pending:
                    next_event, _, next_future = state.pending.pop(expected)

                    try:
                        status, body = self._process_ordered(next_event)
                    except Exception as exc:
                        next_future.set_exception(exc)
                    else:
                        next_future.set_result((status, deepcopy(body)))

                    state.condition.notify_all()
                    continue

                if state.pending:
                    lowest = min(state.pending)
                    _, arrived_at, _ = state.pending[lowest]
                    deadline = arrived_at + state.gap_timeout_ms / 1000
                    remaining = deadline - time.monotonic()

                    if remaining <= 0:
                        state.next_seq = lowest
                        state.condition.notify_all()
                        continue

                    state.condition.wait(remaining)
                else:
                    state.condition.wait()

            status, body = future.result()
            return status, deepcopy(body)

    def _process_ordered(self, e: dict):
        sid, seq, typ = e["session_id"], e["seq"], e["type"]
        if typ == "SESSION_START":
            existing = self.sessions.get(sid)
            if existing is not None and seq in existing.processed:
                old_event, status, body = existing.processed[seq]
                if old_event != e:
                    raise ApiError(409, "PAYLOAD_MISMATCH")
                return status, deepcopy(body)
            if seq != 1 or existing is not None:
                raise ApiError(409, "PAYLOAD_MISMATCH")
            config = e["config"]
            accounts = config.get("accounts")
            if not isinstance(accounts, list):
                raise ApiError(400, "INVALID_FIELD")
            state = SessionState(session_id=sid)
            capacity = config.get("hold_capacity_per_hour", 2**31 - 1)
            if isinstance(capacity, int) and not isinstance(capacity, bool) and capacity >= 0:
                state.hold_capacity_per_hour = capacity
            timeout = config.get("gap_timeout_ms", 1500)
            if isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0:
                state.gap_timeout_ms = timeout
            for account in accounts:
                if not isinstance(account, dict) or not all(k in account for k in ("account_id", "customer_id", "balance")):
                    raise ApiError(400, "INVALID_FIELD")
                state.accounts[account["account_id"]] = account["balance"]
            try:
                state.ruleset = compile_ruleset(config.get("rules", {}))
            except RuleCompilationError:
                self.sessions[sid] = state
                response = {"error": "COMPILATION_FAILED"}
                state.processed[seq] = (deepcopy(e), 422, response)
                state.next_seq = 2
                return 422, response
            self.sessions[sid] = state
            state.processed[seq] = (deepcopy(e), 200, deepcopy(ACK))
            state.history.append(deepcopy(e))
            state.next_seq = 2
            return 200, deepcopy(ACK)

        state = self.sessions.get(sid)
        if state is None:
            raise ApiError(400, "UNKNOWN_SESSION")
        if seq in state.processed:
            old_event, status, body = state.processed[seq]
            if old_event != e:
                raise ApiError(409, "PAYLOAD_MISMATCH")
            return status, deepcopy(body)
        if seq < state.next_seq:
            raise ApiError(409, "STALE_SEQ")
        # This first implementation requires ordered delivery. OOO support is a separate critical task.
        if seq != state.next_seq:
            raise ApiError(409, "STALE_SEQ")

        if typ == "RULES_UPDATE":
            try:
                state.ruleset = compile_ruleset(e["rules"])
            except RuleCompilationError:
                body = {"error": "COMPILATION_FAILED"}
                state.processed[seq] = (deepcopy(e), 422, body)
                state.next_seq += 1
                return 422, body
            body = deepcopy(ACK)
        elif typ == "SESSION_END":
            body = deepcopy(ACK)
        elif typ == "ANALYST_VERDICT":
            ref_seq = e["ref_seq"]
            hold = state.holds.get(ref_seq)
            if hold is not None and hold.get("open"):
                hold["open"] = False
                if e["verdict"] == "FRAUD":
                    state.accounts[hold["account_id"]] += hold["amount"]
                elif e["verdict"] == "LEGIT":
                    if hold.get("recipient_account_id"):
                        state.accounts[hold["recipient_account_id"]] += hold["amount"]
            referenced = state.processed.get(ref_seq)
            if e["verdict"] == "FRAUD" and referenced is not None:
                original = referenced[0]
                if original.get("type") == "TRANSFER":
                    payee = (original.get("counterparty") or {}).get("account_id")
                    if isinstance(payee, str):
                        state.fraud_payees.add(payee)
            body = deepcopy(ACK)
        elif typ in MONEY_IN:
            account_id = e["account_id"]
            self._known_account(state, account_id)
            state.accounts[account_id] += e["amount"]
            body = {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [], "actions": [], "balance_after": state.accounts[account_id], "explanation": "Money received; credited without rule evaluation."}
        elif typ in MONEY_OUT:
            account_id = e["account_id"]
            self._known_account(state, account_id)
            if typ == "TRANSFER" and e.get("rail") == "INTERNAL":
                cp_account = (e.get("counterparty") or {}).get("account_id")
                self._known_account(state, cp_account)
            facts = {}
            if account_id in state.frozen:
                decision, reasons, matched, actions = "DECLINE", ["ACCOUNT_FROZEN"], [], []
            elif state.accounts[account_id] < e["amount"]:
                decision, reasons, matched, actions = "DECLINE", ["INSUFFICIENT_FUNDS"], [], []
            else:
                facts = build_facts(e, state)
                if typ == "TRANSFER":
                    payee = (e.get("counterparty") or {}).get("account_id")
                    facts["counterparty.confirmed_fraud"] = payee in state.fraud_payees
                decision, reasons, matched, freeze = evaluate_rules(state.ruleset or {"default": {"decision":"APPROVE","reason":"NONE"},"rules":[]}, e, facts)
                # Capacity is consumed only by final HOLD decisions, grouped by Dhaka hour.
                if decision == "HOLD":
                    timestamp = datetime.fromisoformat(e["ts"])
                    dhaka_hour = timestamp.astimezone(ZoneInfo("Asia/Dhaka")).strftime("%Y-%m-%dT%H")
                    used = state.hold_usage.get(dhaka_hour, 0)
                    if used >= state.hold_capacity_per_hour:
                        decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
                    else:
                        state.hold_usage[dhaka_hour] = used + 1
                actions = []
                if decision == "DECLINE" and freeze:
                    state.frozen.add(account_id)
                    actions = [{"type":"FREEZE", "account_id":account_id}]
            if decision in {"APPROVE", "HOLD"}:
                state.accounts[account_id] -= e["amount"]
            recipient_account_id = None
            if typ == "TRANSFER" and e.get("rail") == "INTERNAL":
                recipient_account_id = e["counterparty"]["account_id"]
            if decision == "HOLD":
                state.holds[seq] = {
                    "open": True,
                    "account_id": account_id,
                    "amount": e["amount"],
                    "recipient_account_id": recipient_account_id,
                    "event_type": typ,
                }
            if decision == "APPROVE" and recipient_account_id:
                state.accounts[recipient_account_id] += e["amount"]
            ruleset = state.ruleset or {"rules": []}
            required_facts = referenced_facts(ruleset)
            response_facts = {
                name: facts.get(name)
                for name in required_facts
            }
            body = {"decision": decision, "reason_codes": reasons, "matched_rules": matched, "actions": actions,
                    "balance_after": state.accounts[account_id], "facts": response_facts,
                    "explanation": f"{decision} under the currently implemented rule set; reason: {', '.join(reasons)}."}
        else:
            body = deepcopy(ACK)

        state.processed[seq] = (deepcopy(e), 200, deepcopy(body))
        state.history.append(deepcopy(e))
        state.next_seq += 1
        return 200, body

    @staticmethod
    def _known_account(state, account_id):
        if not isinstance(account_id, str) or account_id not in state.accounts:
            raise ApiError(400, "UNKNOWN_ACCOUNT")
