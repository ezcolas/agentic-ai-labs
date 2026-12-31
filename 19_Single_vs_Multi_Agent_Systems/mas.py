"""Provider-neutral, bounded single-agent vs coordinated specialist experiment."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import threading
import time
from typing import Protocol

DOMAINS = frozenset({"hr", "it"})
DOCS = {
    "hr": ("HR-REMOTE-01", "Synthetic policy: remote work requires manager approval."),
    "it": ("IT-VPN-01", "Synthetic policy: request VPN access through the IT access portal."),
}


class Stop(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    scopes: frozenset


@dataclass(frozen=True)
class Evidence:
    domain: str
    ref: str
    text: str
    observed_at: float


@dataclass
class Budget:
    max_models: int = 4
    max_tools: int = 2
    max_seconds: float = 8.0
    started: float = field(default_factory=time.monotonic)
    model_calls: int = 0
    tool_calls: int = 0
    trace: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def remaining(self):
        return self.max_seconds - (time.monotonic() - self.started)

    def check(self):
        if self.remaining() <= 0:
            raise Stop("deadline")

    def reserve(self, role, kind):
        with self.lock:
            self.check()
            if kind == "model":
                if self.model_calls >= self.max_models:
                    raise Stop("model_budget")
                self.model_calls += 1
            elif kind == "tool":
                if self.tool_calls >= self.max_tools:
                    raise Stop("tool_budget")
                self.tool_calls += 1
            else:
                raise ValueError(kind)
            self.trace.append({"role": role, "event": kind})

    def record(self, role, event):
        with self.lock:
            self.trace.append({"role": role, "event": event})


class Store:
    """Local trusted synthetic documents; no external system access."""
    def __init__(self, scenario="normal"):
        self.scenario = scenario

    def read(self, domain, *, principal, allowed, timeout):
        if domain not in allowed or domain not in principal.scopes:
            raise Stop("scope_denied")
        if timeout <= 0:
            raise Stop("deadline")
        if domain == "it" and self.scenario == "missing-it":
            raise Stop("evidence_unavailable")
        if domain == "it" and self.scenario == "failure-it":
            raise Stop("dependency_failed")
        ref, content = DOCS[domain]
        if domain == "it" and self.scenario == "wrong-source":
            return Evidence("hr", ref, content, time.time())
        age = 3600 if domain == "hr" and self.scenario == "stale-hr" else 0
        return Evidence(domain, ref, content, time.time() - age)


def verify_evidence(e, domain):
    if (not isinstance(e, Evidence) or e.domain != domain or
            (e.ref, e.text) != DOCS[domain]):
        raise Stop("invalid_evidence")
    if not -1 <= time.time() - e.observed_at <= 60:
        raise Stop("stale_evidence")


class Intelligence(Protocol):
    def decide(self, role: str, phase: str, payload: dict, timeout: float) -> dict: ...


class Scripted:
    """Deterministic fake; not an LLM. Same model-boundary tests are exercised."""
    def decide(self, role, phase, payload, timeout):
        if phase == "plan":
            return {"domains": list(payload["required"])}
        return {"refs": [e["ref"] for e in payload["evidence"]]}


def exact_list(obj, key, expected):
    if type(obj) is not dict or set(obj) != {key}:
        raise Stop("invalid_model_proposal")
    values = obj[key]
    if type(values) is not list or any(type(x) is not str for x in values):
        raise Stop("invalid_model_proposal")
    if len(values) != len(set(values)) or set(values) != set(expected):
        raise Stop("invalid_model_proposal")
    return values


@dataclass(frozen=True)
class Agent:
    role: str
    allowed: frozenset
    intelligence: Intelligence

    def ask(self, phase, payload, budget):
        budget.reserve(self.role, "model")
        try:
            decision = self.intelligence.decide(
                self.role, phase, payload, min(3.0, budget.remaining()))
            budget.check()
            return decision
        except Stop:
            raise
        except Exception:
            raise Stop("model_unavailable") from None

    def run(self, required, principal, store, budget):
        """Bounded plan -> scoped tool reads -> evidence selection."""
        if not required or not required <= self.allowed or not required <= principal.scopes:
            raise Stop("scope_denied")

        # Only normalized synthetic domains, never employee identity.
        plan = self.ask("plan", {"required": sorted(required)}, budget)
        domains = exact_list(plan, "domains", required)
        evidence = []
        for domain in domains:
            budget.reserve(self.role, "tool")
            item = store.read(domain, principal=principal, allowed=self.allowed,
                              timeout=min(0.5, budget.remaining()))
            budget.check()
            verify_evidence(item, domain)
            evidence.append(item)
        report = self.ask("report", {
            "evidence": [{"domain": e.domain, "ref": e.ref, "text": e.text}
                         for e in evidence]
        }, budget)
        exact_list(report, "refs", [e.ref for e in evidence])
        budget.record(self.role, "report_validated")
        return tuple(evidence)


def run(mode, required, principal, store, budget, provider_factory=Scripted):
    """Same task, documents, permissions and verifier in both designs."""
    start = time.monotonic()
    evidence = []
    failures = {}
    if mode not in {"single", "multi"} or not required or not required <= DOMAINS:
        raise ValueError("invalid mode or domain")
    # Do not ask a model to authorize restricted subjects.
    if not required <= principal.scopes:
        failures["request"] = "scope_denied"
    elif mode == "single":
        agent = Agent("generalist", required, provider_factory())
        try:
            evidence.extend(agent.run(required, principal, store, budget))
        except Stop as exc:
            failures[agent.role] = str(exc)
    else:
        # Preflight the known minimum calls, so a too-small budget does not
        # arbitrarily favor the first specialist in this fixed topology.
        if budget.max_models - budget.model_calls < 2 * len(required):
            failures["coordinator"] = "model_budget"
        elif budget.max_tools - budget.tool_calls < len(required):
            failures["coordinator"] = "tool_budget"
        else:
            with ThreadPoolExecutor(max_workers=len(required)) as pool:
                futures = {}
                for domain in sorted(required):
                    agent = Agent(domain + "_specialist", frozenset({domain}), provider_factory())
                    futures[domain] = pool.submit(
                        agent.run, frozenset({domain}), principal, store, budget)
                for domain, future in futures.items():
                    try:
                        evidence.extend(future.result())
                    except Stop as exc:
                        failures[domain + "_specialist"] = str(exc)
    # Independent coordinator verifier: never accept a free-text model answer.
    valid = {}
    for item in evidence:
        try:
            if item.domain not in required or item.domain in valid:
                raise Stop("unexpected_or_duplicate_domain")
            verify_evidence(item, item.domain)
            valid[item.domain] = item
        except Stop as exc:
            failures["verifier"] = str(exc)
    try:
        budget.check()
    except Stop as exc:
        failures["coordinator"] = str(exc)
        valid = {}  # deadline means the overall answer is not verified
    if not failures and set(valid) == required:
        state = "verified_complete"
    elif valid:
        state = "partial"
    else:
        state = "blocked"
    return {
        "mode": mode, "state": state, "requested_domains": sorted(required),
        "answer": [{"domain": k, "source": v.ref, "text": v.text}
                   for k,v in sorted(valid.items())],
        "missing_domains": sorted(required - valid.keys()),
        "failures": failures, "model_attempts": budget.model_calls,
        "tool_attempts": budget.tool_calls,
        "latency_ms": round((time.monotonic()-start)*1000, 2),
        "trace": list(budget.trace),
    }
