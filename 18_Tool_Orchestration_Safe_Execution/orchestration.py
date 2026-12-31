"""Day 18: bounded, policy-controlled orchestration using synthetic tools."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import json
import random
import re
import sqlite3
import threading
import time
from typing import Protocol

class Stop(Exception):
    """Expected, safe-to-report execution failure."""
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Principal:
    employee: str
    scopes: frozenset


@dataclass(frozen=True)
class Request:
    employee: str
    intent: str
    request_id: str
    create_ticket: bool = False


@dataclass(frozen=True)
class Evidence:
    value: str
    source: str
    observed_at: float


@dataclass
class Budget:
    limit: int = 12
    max_seconds: float = 5.0
    started: float = field(default_factory=time.monotonic)
    used: int = 0
    trace: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def remaining(self):
        return self.max_seconds - (time.monotonic() - self.started)

    def check(self):
        if self.remaining() <= 0:
            raise Stop("deadline_exceeded")

    def record(self, tool, status):
        with self.lock:
            self.trace.append({"operation": tool, "status": status})

    def reserve(self, operation, units=1):
        with self.lock:
            self.check()
            if self.used + units > self.limit:
                raise Stop("budget_exceeded")
            self.used += units
            self.trace.append({"operation": operation, "status": "started"})


SCOPES = {
    "account": "account:read",
    "primary": "status:read",
    "secondary": "status:read",
    "policy": "kb:read",
    "existing": "ticket:read",
    "create": "ticket:write",
    "reconcile": "ticket:read",
}

ALL_SCOPES = frozenset(SCOPES.values())

class Router(Protocol):
    def pick(self, hint: str, timeout: float) -> str: ...


class ScriptedRouter:
    """Deterministic stand-in; not a language model."""
    def __init__(self, answer="triage"):
        self.answer = answer

    def pick(self, hint, timeout):
        return self.answer


class Fixtures:
    """All services are synthetic and return promptly or raise typed errors."""
    def __init__(self, scenario="healthy"):
        self.scenario = scenario
        self.calls = {}
        self.lock = threading.Lock()

    def read(self, name, timeout):
        if timeout <= 0:
            raise Stop("deadline_exceeded")
        with self.lock:
            self.calls[name] = self.calls.get(name, 0) + 1
            attempt = self.calls[name]
        if name == "primary":
            if self.scenario == "denied":
                raise Stop("permission_denied")
            if self.scenario == "malformed":
                return Evidence("unknown", "primary", time.time())
            if self.scenario in {"fallback", "stale", "unavailable", "timeout"}:
                raise Stop("transient")
            if self.scenario == "retry" and attempt == 1:
                raise Stop("transient")
        if name == "secondary" and self.scenario == "unavailable":
            raise Stop("transient")
        source = name
        value = {
            "account": "locked" if self.scenario == "locked" else "active",
            "primary": "outage" if self.scenario == "outage" else "healthy",
            "secondary": "healthy",
            "policy": "vpn-policy-v1",
            "existing": "existing-ticket" if self.scenario == "duplicate" else "none",
        }[name]
        age = 3600 if name == "secondary" and self.scenario == "stale" else 0
        return Evidence(value, source, time.time() - age)


def validate(req, principal):
    if not re.fullmatch(r"emp-[0-9]{3}", req.employee):
        raise Stop("invalid_employee")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", req.request_id):
        raise Stop("invalid_request_id")
    if req.intent not in {"status", "triage", "ambiguous"}:
        raise Stop("invalid_intent")
    if type(req.create_ticket) is not bool:
        raise Stop("invalid_create_flag")
    if req.employee != principal.employee:
        raise Stop("employee_scope_mismatch")


def require(principal, operation):
    if SCOPES[operation] not in principal.scopes:
        raise Stop("permission_denied")


def verify_evidence(name, result):
    allowed = {
        "account": {"active", "locked"},
        "primary": {"healthy", "outage"},
        "secondary": {"healthy", "outage"},
        "policy": {"vpn-policy-v1"},
        "existing": {"none", "existing-ticket"},
    }
    if (not isinstance(result, Evidence) or result.source != name or
            result.value not in allowed[name]):
        raise Stop("invalid_evidence")
    age = time.time() - result.observed_at
    if not -1 <= age <= 60:
        raise Stop("stale_evidence")
    return result


def read_tool(name, principal, fixture, budget, attempts=2):
    require(principal, name)
    for attempt in range(attempts):
        budget.reserve(name)
        try:
            result = fixture.read(name, min(0.5, budget.remaining()))
            budget.check()
            result = verify_evidence(name, result)
            budget.record(name, "verified")
            return result
        except Stop as exc:
            budget.record(name, exc.code)
            if exc.code != "transient" or attempt + 1 == attempts:
                raise
            # Small teaching backoff with jitter, constrained by deadline.
            delay = 0.01 * (2 ** attempt) + random.uniform(0, 0.005)
            if budget.remaining() <= delay:
                raise Stop("deadline_exceeded")
            time.sleep(delay)
    raise AssertionError("unreachable")


def status_with_fallback(principal, fixture, budget):
    try:
        return read_tool("primary", principal, fixture, budget)
    except Stop as exc:
        if exc.code != "transient":
            raise
        budget.record("status_route", "fallback")
        return read_tool("secondary", principal, fixture, budget, attempts=1)


def select_route(req, strategy, router, budget):
    if strategy not in {"rule", "hybrid", "llm"}:
        raise Stop("invalid_strategy")
    if strategy == "rule" or (strategy == "hybrid" and req.intent != "ambiguous"):
        return "review" if req.intent == "ambiguous" else req.intent
    if router is None:
        raise Stop("router_unavailable")
    # Model sees only the synthetic intent label, NOT the employee or ticket data.
    budget.reserve("model_route", units=2)
    try:
        answer = router.pick(req.intent, min(2.0, budget.remaining()))
        budget.check()
    except Stop:
        raise
    except Exception:
        raise Stop("router_unavailable") from None
    if not isinstance(answer, str) or answer not in {"status", "triage", "review"}:
        raise Stop("invalid_model_route")
    # The trusted request is authoritative; no silent narrowing or widening.
    if req.intent != "ambiguous" and answer not in {req.intent, "review"}:
        raise Stop("route_conflict")
    if req.intent == "ambiguous" and answer == "status":
        raise Stop("route_conflict")
    budget.record("model_route", "validated")
    return answer


class TicketStore:
    """Local SQLite demo. Idempotency is scoped to employee and request ID."""
    def __init__(self, path):
        self.path = path
        with sqlite3.connect(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tickets (
              employee TEXT NOT NULL, request_id TEXT NOT NULL,
              digest TEXT NOT NULL, ticket_id TEXT NOT NULL UNIQUE,
              PRIMARY KEY(employee, request_id))""")

    @staticmethod
    def digest(summary):
        return hashlib.sha256(summary.encode()).hexdigest()

    def commit(self, req, summary):
        digest = self.digest(summary)
        ticket_id = "T-" + hashlib.sha256(
            (req.employee + ":" + req.request_id).encode()).hexdigest()[:20]
        with sqlite3.connect(self.path, timeout=0.2) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT digest, ticket_id FROM tickets WHERE employee=? AND request_id=?",
                (req.employee, req.request_id)).fetchone()
            if row:
                if row[0] != digest:
                    raise Stop("idempotency_conflict")
                return row[1], "replayed"
            db.execute("INSERT INTO tickets VALUES (?, ?, ?, ?)",
                       (req.employee, req.request_id, digest, ticket_id))
        return ticket_id, "committed"

    def reconcile(self, req, summary):
        with sqlite3.connect(self.path, timeout=0.2) as db:
            row = db.execute(
                "SELECT digest, ticket_id FROM tickets WHERE employee=? AND request_id=?",
                (req.employee, req.request_id)).fetchone()
        if not row or row[0] != self.digest(summary):
            raise Stop("receipt_unverified")
        return row[1]

    def count(self):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]


def run(req, principal, fixture, budget, *, strategy="hybrid", router=None,
        store=None, approved=False, uncertain=False):
    result = {
        "state": "blocked",
        "evidence": {},
        "ticket_id": None
    }
    try:
        validate(req, principal)
        route = select_route(req, strategy, router, budget)
        result["route"] = route
        if route == "review":
            raise Stop("clarification_required")
        if req.create_ticket and (req.intent != "triage" or route != "triage"):
            raise Stop("explicit_triage_required_for_write")
        if route == "status":
            status = status_with_fallback(principal, fixture, budget)
            result["evidence"] = {"service": vars(status)}
            result["state"] = "verified_read"
            return result

        # Sequential prerequisite: check identity-scoped account.
        account = read_tool("account", principal, fixture, budget)
        # Preflight all stage permissions before dispatch.
        for tool in ("primary", "policy", "existing"):
            require(principal, tool)
        # Actual fan-out of independent, read-only work; join before routing.
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {
                "service": pool.submit(status_with_fallback, principal, fixture, budget),
                "policy": pool.submit(read_tool, "policy", principal, fixture, budget),
                "existing": pool.submit(read_tool, "existing", principal, fixture, budget),
            }
            evidence = {k: f.result() for k, f in futures.items()}
        evidence["account"] = account
        budget.check()
        result["evidence"] = {k: vars(v) for k, v in evidence.items()}

        # Conditional rules, independent of model output.
        if evidence["service"].value == "outage":
            branch = "known_outage"
        elif account.value == "locked":
            branch = "account_recovery"
        else:
            branch = "standard_troubleshooting"
        result["branch"] = branch
        result["state"] = "verified_read"
        if not req.create_ticket:
            return result
        if branch != "standard_troubleshooting":
            result["reason"] = "known_issue_route"
            return result
        if evidence["existing"].value != "none":
            result["reason"] = "existing_ticket"
            return result

        summary = "VPN connectivity investigation; synthetic policy vpn-policy-v1"
        result["draft"] = summary
        if not approved:
            result["state"] = "approval_required"
            return result
        require(principal, "create")
        require(principal, "reconcile")
        if store is None:
            raise Stop("store_unavailable")
        # Reserve write and verification together before committing anything.
        budget.reserve("write_and_verify", units=2)
        # Once dispatched, do not retry on uncertainty.
        try:
            ticket_id, receipt = store.commit(req, summary)
            if uncertain:
                budget.record("create", "response_lost_after_commit")
                ticket_id = None
            else:
                budget.record("create", receipt)
        except Stop:
            raise
        except sqlite3.Error:
            budget.record("create", "uncertain")
            ticket_id = None
        try:
            budget.check()
            verified_id = store.reconcile(req, summary)
            budget.check()
            if ticket_id is not None and ticket_id != verified_id:
                raise Stop("receipt_conflict")
        except (Stop, sqlite3.Error):
            result["state"] = "pending_reconciliation"
            result["reason"] = "write_outcome_unverified"
            budget.record("reconcile", "unverified")
            return result
        budget.record("reconcile", "verified")
        result["state"] = "verified_write"
        result["ticket_id"] = verified_id
        return result
    except Stop as exc:
        result["state"] = "blocked"
        result["reason"] = exc.code
        budget.record("workflow", exc.code)
        return result
    finally:
        result["budget_used"] = budget.used
        result["trace"] = list(budget.trace)


