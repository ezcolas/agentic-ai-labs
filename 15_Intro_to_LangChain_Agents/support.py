"""Synthetic business layer; no langChain dependency and no real company data."""

from __future__ import annotations
from dataclasses import dataclass, field
import re
from threading import Lock

POLICIES = {
    "vpn": ("IT-001:v3", "Use a managed device and approved VPN client."),
    "remote_work": ("HR-002:v2", "Remote work requires documented manager approval."),
    "password": ("IT-003:v1", "Use the approved self-service password recovery process."),
}

TICKETS = {
    "T-100": ("tenant-a", "alice", "investigating"),
    "T-101": ("tenant-a", "bob", "resolved"),
    "T-200": ("tenant-b", "alice", "queued"),
}

SCHEMAS = {
    "get_policy": {"topic"},
    "check_vpn_status": set(),
    "get_ticket_status": {"ticket_id"}
}

@dataclass(frozen=True)
class Principal:
    tenant: str
    user: str


@dataclass
class Gateway:
    """Per synthetic authenticated session. Tool input cannot change principal."""
    principal: Principal
    max_calls: int = 4
    events: list[dict] = field(default_factory=list, init=False)
    observations: list[dict] = field(default_factory=list, init=False)
    attempts: int = field(default=0, init=False)
    budget_rejections: int = field(default=0, init=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def __post_init__(self):
        if type(self.max_calls) is not int or not 1 <= self.max_calls <= 20:
            raise ValueError("invalid tool limit")


    def _error(self, name, code):
        self.events.append({
            "tool": name if name in SCHEMAS else "unregistered",
            "status": code
        })
        return {"ok": False, "error": code}


    def invoke(self, name: str, args: dict) -> dict:
        with self._lock:
            # No data access or extra trace allocation for exhausted budget.
            if self.attempts >= self.max_calls:
                self.budget_rejections += 1
                return {"ok": False, "error": "tool_budget_exhausted"}
            self.attempts += 1
            if type(name) is not str or name not in SCHEMAS:
                return self._error("unregistered", "tool_not_allowed")
            if type(args) is not dict or set(args) != SCHEMAS[name] or any(
                    type(v) is not str for v in args.values()
            ):
                return self._error(name, "invalid_arguments")
            if name == "get_policy":
                item = POLICIES.get(args["topic"])
                if item is None:
                    return self._error(name, "policy_not_found")
                ref, value = item
            elif name == "check_vpn_status":
                ref, value = "MONITOR:VPN", "healthy (synthetic fixture)"
            else:
                ticket = args["ticket_id"]
                if not re.fullmatch(r"T-\d{3}", ticket):
                    return self._error(name, "invalid_ticket_id")
                item = TICKETS.get(ticket)
                if item is None or item[:2] != (
                        self.principal.tenant,
                        self.principal.user
                ):
                    # Identical error for absent ticket and unauthorized ticket.
                    return self._error(name, "not_found_or_denied")
                ref, value = ticket, item[2]
            record = {"tool": name, "source": ref, "value": value}
            self.observations.append(record)
            self.events.append({"tool": name, "status": "ok"})
            return {"ok": True, **record}


def validate_question(question):
    if type(question) is not str or not question.strip() or len(question)>1000:
        raise ValueError("question must have 1–1000 characters")


def report(gateway, start=0, attempt_start=0, halt=None, event_start=0):
    """Return gateway observations only; never treat generated prose as verified."""
    evidence = gateway.observations[start:]
    events = gateway.events[event_start:]
    if halt:
        status = "halted"
    elif any(e["status"] != "ok" for e in events):
        status = "partial" if evidence else "needs_review"
    else:
        status = "observed" if evidence else "needs_review"
    return {
        "status":status,
        "detail":halt or ("Tool evidence only; not a claim of task completion." if evidence else
             "No fresh authorized evidence; ask for clarification or escalate."),
        "tool_attempts":gateway.attempts-attempt_start,
        "evidence":evidence,
        "events":events
    }


def offline_run(question, gateway):
    """Deterministic demonstration simulator, NOT LangChain and NOT an LLM."""
    validate_question(question)
    start, attempts, event_start = len(gateway.observations), gateway.attempts, len(gateway.events)
    q=question.lower()
    calls=[]
    if "policy" in q:
        topic = "remote_work" if "remote" in q else "password" if "password" in q else "vpn" if "vpn" in q else "unknown"
        calls.append(("get_policy",{"topic":topic}))
    if "vpn" in q and ("status" in q or "not working" in q or "outage" in q):
        calls.append(("check_vpn_status",{}))
    for ticket in dict.fromkeys(re.findall(r"\bT-\d{3}\b",question.upper())):
        calls.append(("get_ticket_status",{"ticket_id":ticket}))
    halt=None
    for name,args in calls:
        result=gateway.invoke(name,args)
        if result.get("error")=="tool_budget_exhausted":
            halt="tool budget exhausted"
            break
    return report(gateway,start,attempts,halt,event_start)
