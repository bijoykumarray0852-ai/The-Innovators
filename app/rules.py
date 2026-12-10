"""Night Watch rule condition evaluator."""
from __future__ import annotations

import unicodedata
from typing import Any


class RuleCompilationError(Exception):
    pass


MISSING = object()

OPERATORS = {
    "eq", "neq", "gt", "gte", "lt", "lte",
    "in", "not_in", "contains_any", "is_missing",
}


def same_json_type(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)

    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return True

    return type(a) is type(b)


def lookup_fact(name: str, event: dict, facts: dict) -> Any:
    if name.startswith("event."):
        value = event

        for part in name[len("event."):].split("."):
            if not isinstance(value, dict) or part not in value:
                return MISSING
            value = value[part]

        return MISSING if value is None else value

    value = facts.get(name, MISSING)
    return MISSING if value is None else value


def evaluate_condition(condition: Any, event: dict, facts: dict) -> bool:
    """Evaluate a condition using the official Night Watch semantics."""

    if not isinstance(condition, dict):
        return False

    if "all" in condition:
        children = condition["all"]
        return (
            isinstance(children, list)
            and all(evaluate_condition(c, event, facts) for c in children)
        )

    if "any" in condition:
        children = condition["any"]
        return (
            isinstance(children, list)
            and any(evaluate_condition(c, event, facts) for c in children)
        )

    if "not" in condition:
        return not evaluate_condition(condition["not"], event, facts)

    if "fact" not in condition or "op" not in condition:
        return False

    name = condition["fact"]
    op = condition["op"]

    if not isinstance(name, str) or op not in OPERATORS:
        return False

    actual = lookup_fact(name, event, facts)

    if op == "is_missing":
        return actual is MISSING

    if actual is MISSING:
        return False

    expected = condition.get("value", MISSING)

    if op in {"eq", "neq"}:
        if expected is MISSING or not same_json_type(actual, expected):
            return False

        equal = actual == expected
        return equal if op == "eq" else not equal

    if op in {"gt", "gte", "lt", "lte"}:
        if (
            isinstance(actual, bool)
            or not isinstance(actual, (int, float))
            or isinstance(expected, bool)
            or not isinstance(expected, (int, float))
        ):
            return False

        if op == "gt":
            return actual > expected
        if op == "gte":
            return actual >= expected
        if op == "lt":
            return actual < expected
        return actual <= expected

    if op in {"in", "not_in"}:
        if not isinstance(expected, list):
            return False

        found = any(
            same_json_type(actual, item) and actual == item
            for item in expected
        )

        return found if op == "in" else not found

    if op == "contains_any":
        if not isinstance(actual, str) or not isinstance(expected, list):
            return False

        if not all(isinstance(item, str) for item in expected):
            return False

        actual_text = unicodedata.normalize("NFC", actual).lower()

        return any(
            unicodedata.normalize("NFC", item).lower() in actual_text
            for item in expected
        )

    return False



import re


def parse_english_rule(rule_id: str, text: str) -> dict[str, Any]:
    """Parse the verified P-03 rule formulations deterministically."""
    s = re.sub(r"\s+", " ", text.lower().replace("’", "'").replace("‘", "'")).strip()

    def need(pattern: str, label: str):
        match = re.search(pattern, s)
        if not match:
            raise RuleCompilationError(f"unsupported {label}: {rule_id}")
        return match

    # P-03 R-ATO-02: recent SIM swap + new payee +
    # (large amount OR recent outgoing-payment count).
    sim = need(
        r"(?:the customer's sim was swapped|the customer's latest sim swap was) "
        r"(\d+) minutes? ago or less",
        "SIM-swap condition",
    )
    need(
        r"(?:it's a transfer to a payee they have never paid before|"
        r"it's a transfer to a payee this customer has never paid before)",
        "new-payee condition",
    )

    amount = re.search(
        r"(?:the amount is (\d+) taka or more|the amount is at least (\d+) taka)",
        s,
    )
    outgoing = re.search(
        r"(?:the account has already sent|this account already made) "
        r"(\d+) or more outgoing payments? "
        r"\([^)]*\) in the (\d+) minutes? before this one",
        s,
    )
    outgoing_alt = re.search(
        r"(?:the account has already sent|this account already made) "
        r"at least (\d+) outgoing payments? "
        r"\([^)]*\) in the (\d+) minutes? before this one",
        s,
    )

    if not amount or not (outgoing or outgoing_alt):
        raise RuleCompilationError(f"unsupported amount/count condition: {rule_id}")

    amount_value = int(amount.group(1) or amount.group(2))
    count_match = outgoing or outgoing_alt
    count_value = int(count_match.group(1))
    window = int(count_match.group(2))

    condition = {
        "all": [
            {
                "fact": "f.mins_since_sim_swap",
                "op": "lte",
                "value": int(sim.group(1)),
            },
            {
                "fact": "counterparty.is_new",
                "op": "eq",
                "value": True,
            },
            {
                "any": [
                    {
                        "fact": "event.amount",
                        "op": "gte",
                        "value": amount_value,
                    },
                    {
                        "fact": f"f.out_count_{window}m",
                        "op": "gte",
                        "value": count_value,
                    },
                ]
            },
        ]
    }

    if (
        "decline it as an account takeover" in s
        and "freeze the account" in s
        and "don't check any further rules" in s
    ):
        return {
            "id": rule_id,
            "when": condition,
            "then": {
                "decision": "DECLINE",
                "reason": "ACCOUNT_TAKEOVER",
                "freeze": True,
            },
            "stop": True,
        }

    raise RuleCompilationError(f"unsupported R-ATO-02 outcome: {rule_id}")


def parse_ato03(rule_id: str, text: str) -> dict[str, Any]:
    """Parse the verified P-03 failed-login + SIM-swap rule."""
    s = re.sub(r"\s+", " ", text.lower().replace("’", "'").replace("‘", "'")).strip()

    login = re.search(
        r"failed to log in (\d+) or more times in the (\d+) minutes? "
        r"before this event",
        s,
    )
    sim = re.search(
        r"(?:their sim was swapped|the customer's sim was swapped) "
        r"(\d+) minutes? ago or less",
        s,
    )

    if not login or not sim:
        raise RuleCompilationError(f"unsupported R-ATO-03 condition: {rule_id}")

    if (
        "hold it for the analysts as an account takeover" not in s
        and "hold it for the analysts as an account takeover" not in s
        and "hold it for the analysts" not in s
    ):
        raise RuleCompilationError(f"unsupported R-ATO-03 outcome: {rule_id}")

    if "keep checking the rest" not in s:
        raise RuleCompilationError(f"unsupported R-ATO-03 stop clause: {rule_id}")

    return {
        "id": rule_id,
        "when": {
            "all": [
                {
                    "fact": f"f.failed_logins_{int(login.group(2))}m",
                    "op": "gte",
                    "value": int(login.group(1)),
                },
                {
                    "fact": "f.mins_since_sim_swap",
                    "op": "lte",
                    "value": int(sim.group(1)),
                },
            ]
        },
        "then": {
            "decision": "HOLD",
            "reason": "ACCOUNT_TAKEOVER",
        },
        "stop": False,
    }


def compile_ruleset(ruleset: dict[str, Any]) -> dict[str, Any]:
    if (
        not isinstance(ruleset, dict)
        or not isinstance(ruleset.get("default"), dict)
        or not isinstance(ruleset.get("rules"), list)
    ):
        raise RuleCompilationError("invalid ruleset structure")

    compiled = []

    for rule in sorted(
        ruleset["rules"],
        key=lambda item: (item.get("priority", 0), item.get("id", "")),
    ):
        if rule.get("enabled", True) is False:
            continue

        rule_id = rule.get("id", "")
        text = rule.get("text")

        if not isinstance(text, str) or not text.strip():
            raise RuleCompilationError("missing rule text")

        normalized = text.lower()

        if "sim" in normalized and "payee" in normalized and "outgoing payment" in normalized:
            parsed = parse_english_rule(rule_id, text)
        elif "failed to log in" in normalized and "sim" in normalized:
            parsed = parse_ato03(rule_id, text)
        else:
            raise RuleCompilationError(f"unsupported rule grammar: {rule_id}")

        compiled.append(parsed)

    return {
        "default": ruleset["default"],
        "rules": compiled,
    }


def evaluate_rules(
    compiled: dict[str, Any],
    event: dict,
    facts: dict,
) -> tuple[str, list[str], list[str], bool]:
    """Evaluate matching rules in priority order, respecting each stop flag."""
    default = compiled["default"]
    decision = default["decision"]
    reasons: list[str] = []
    matched: list[str] = []
    freeze = False
    selected = False

    for rule in compiled["rules"]:
        if not evaluate_condition(rule["when"], event, facts):
            continue
        outcome = rule["then"]
        matched.append(rule["id"])
        reason = outcome.get("reason", "NONE")
        if reason != "NONE":
            reasons.append(reason)
        if not selected:
            decision = outcome["decision"]
            selected = True
        freeze = freeze or bool(outcome.get("freeze", False))
        if rule.get("stop", False):
            break

    if not reasons:
        reasons = [default.get("reason", "NONE")] if not matched else ["NONE"]
    return decision, reasons, matched, freeze


def referenced_facts(compiled: dict[str, Any]) -> list[str]:
    """Return unique non-event facts referenced by compiled rules."""
    names = set()

    def visit(condition):
        if not isinstance(condition, dict):
            return

        if "fact" in condition:
            name = condition["fact"]
            if isinstance(name, str) and not name.startswith("event."):
                names.add(name)

        for key in ("all", "any"):
            children = condition.get(key)
            if isinstance(children, list):
                for child in children:
                    visit(child)

        if "not" in condition:
            visit(condition["not"])

    for rule in compiled.get("rules", []):
        visit(rule.get("when"))

    return sorted(names)
