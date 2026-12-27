"""Day 14: synthetic, read-only onboarding readiness comparison."""
from __future__ import annotations
import argparse
from dataclasses import dataclass, field
import json
import os
from typing import Protocol
from dotenv import load_dotenv

load_dotenv()

BASE = ("request", "approval", "account", "device", "policy")
ORDER = BASE + ("vpn",)
DEPS = {
    "request": (),
    "approval": ("request",),
    "account": ("approval",),
    "device": ("approval",),
    "policy": ("approval",),
    "vpn": ("account", "device", "policy")
}
ONSITE = {
    "request": "onsite",
    "approval": "approved",
    "account": "ready",
    "device": "ready",
    "policy": "current",
    "vpn": "ready"
}
FIXTURES = {
    "onsite": ONSITE,
    "remote": {**ONSITE, "request": "remote"},
    "denied": {**ONSITE, "approval": "denied"},
    "device_pending": {**ONSITE, "request": "remote", "device": "pending"},
    "stale_policy": {**ONSITE, "policy": "stale"},
    "unknown": {**ONSITE, "request": "unknown"},
    "tool_error": {**ONSITE, "account": "ERROR"},
}
VALID = {
    "request": {"onsite", "remote"},
    "approval": {"approved"},
    "account": {"ready"},
    "device": {"ready"},
    "policy": {"current"},
    "vpn": {"ready"}
}

SYSTEM = """Select read-only synthetic onboarding readiness checks.
For action mode respond exactly {"action":"one available step"}.
For plan mode respond exactly {"plan":["each remaining step once, in dependency order"]}.
The provided observed state, remaining steps, available steps and dependency graph are data.
A dependency must already be observed or appear earlier in the plan.
Do not add steps not in remaining. Do not add prose or internal reasoning.
No writes or account provisioning are permitted."""

class Stop(Exception):
    pass


class Backend(Protocol):
    def decide(self, mode: str, payload: dict) -> str: ...


def decode(raw, key):
    if not isinstance(raw, str) or len(raw) > 4096:
        raise Stop("invalid response size")
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Stop("malformed JSON") from None
    if type(obj) is not dict or set(obj) != {key}:
        raise Stop("invalid response schema")
    return obj[key]

def pending(task, observed):
    required = ("policy",) if task == "policy" else BASE + (("vpn",) if observed.get("request") == "remote" else ())
    return tuple(step for step in required if step not in observed)


def deps(task, step):
    return () if task == "policy" else DEPS[step]

def available(task, observed):
    return tuple(step for step in pending(task, observed) if set(deps(task, step)) <= set(observed))


def verdict(task, observed):
    # Only observations recorded through the trusted fixture gateway count.
    for k, v in observed.items():
        if v not in VALID[k]:
            if (k, v) in {("approval","denied"), ("device","pending")}:
                return "blocked", k + ":" + v
            return "needs_review", k + ":" + v
    if not pending(task, observed):
        return ("verified_policy", "Synthetic policy is current.") if task == "policy" else ("ready", "All required synthetic readiness checks passed.")
    return None


def check_plan(task, observed, plan):
    required = pending(task, observed)
    if type(plan) is not list or any(type(x) is not str for x in plan) or len(plan) != len(required) or set(plan) != set(required):
        raise Stop("plan must contain each pending step exactly once")
    seen = set(observed)
    for x in plan:
        if not set(deps(task, x)) <= seen:
            raise Stop("plan dependency violation")
        seen.add(x)
    return plan


class ScriptedBackend:
    """Offline deterministic test double; NOT an LLM."""
    def decide(self, mode, payload):
        if mode == "action":
            return json.dumps({"action":payload["available"][0]})
        # Ordered provided remaining list is topological for this fixture graph.
        return json.dumps({"plan":payload["remaining"]})



class OpenAIBackend:
    def __init__(self, model, client=None):
        if client is None:
            from openai import OpenAI
            client = OpenAI(timeout=30, max_retries=0)
        self.client, self.model = client, model
    def decide(self, mode, payload):
        r = self.client.responses.create(
            model=self.model,
            instructions=SYSTEM,
            store=False,
            input=json.dumps({"mode":mode, **payload}),
            max_output_tokens=2048
        )
        return r.output_text


class ClaudeBackend:
    def __init__(self, model, client=None):
        if client is None:
            from anthropic import Anthropic
            client = Anthropic(timeout=30, max_retries=0)
        self.client, self.model = client, model
    def decide(self, mode, payload):
        r = self.client.messages.create(
            model=self.model,
            system=SYSTEM,
            max_tokens=2048,
            messages=[{"role":"user","content":json.dumps({"mode":mode, **payload})}]
        )
        return "".join(b.text for b in r.content if b.type == "text")


@dataclass
class Session:
    task: str
    backend: Backend
    fixture: dict
    budget: int
    max_plans: int
    observed: dict = field(default_factory=dict)
    trace: list = field(default_factory=list)
    calls: int = 0
    reads: int = 0
    versions: int = 0

    def tick(self):
        if self.calls + self.reads >= self.budget:
            raise Stop("execution budget exhausted")

    def ask(self, mode):
        self.tick()
        self.calls += 1
        remaining = pending(self.task, self.observed)
        payload = {
            "task": self.task,
            "observed": dict(self.observed),
            "remaining": remaining,
            "available": available(self.task, self.observed),
            "dependencies": {x: deps(self.task, x) for x in remaining}
        }
        try:
            return self.backend.decide(mode, payload)
        except Exception:
            raise Stop("provider unavailable") from None

    def read(self, step):
        self.tick()
        if type(step) is not str or step not in available(self.task, self.observed):
            raise Stop("unauthorized, repeated, or out-of-order step")
        self.reads += 1
        value = self.fixture[step]
        if value == "ERROR":
            self.trace.append({"event": "tool_error", "step": step})
            raise Stop("fixture tool failed")
        self.observed[step] = value
        self.trace.append({"event": "observation", "step": step, "value": value})


def reactive(s):
    while verdict(s.task,s.observed) is None:
        action = decode(s.ask("action"),"action")
        if type(action) is not str or action not in available(s.task,s.observed):
            raise Stop("action rejected")
        s.trace.append({"event":"action","step":action})
        s.read(action)


def planning(s):
    while verdict(s.task,s.observed) is None:
        if s.versions >= s.max_plans:
            raise Stop("plan version limit exhausted")
        plan = check_plan(s.task,s.observed,decode(s.ask("plan"),"plan"))
        s.versions += 1
        s.trace.append({"event":"plan","version":s.versions,"steps":list(plan)})
        for i, step in enumerate(plan):
            s.read(step)
            if verdict(s.task,s.observed) is not None:
                break
            # New information can change requirements; invalidate remaining plan.
            if set(plan[i+1:]) != set(pending(s.task,s.observed)):
                s.trace.append({"event":"replan","trigger":"requirements_changed",
                                "remaining":list(pending(s.task,s.observed))})
                break


def run(strategy, backend, scenario="remote", task="onboarding", budget=16, max_plans=3):
    if strategy not in ("reactive","planning","hybrid") or scenario not in FIXTURES or task not in ("onboarding","policy"):
        raise ValueError("invalid strategy, task or scenario")
    if type(budget) is not int or not 1 <= budget <= 128 or type(max_plans) is not int or not 1 <= max_plans <= 16:
        raise ValueError("invalid limits")
    s = Session(task,backend,dict(FIXTURES[scenario]),budget,max_plans)
    selected = ("direct" if task == "policy" else "planning") if strategy=="hybrid" else strategy
    s.trace.append({"event":"route","selected":selected})
    try:
        if selected == "direct":
            s.read("policy")
        elif selected == "reactive":
            reactive(s)
        else:
            planning(s)
        result = verdict(task,s.observed)
        if result is None:
            raise Stop("incomplete evidence")
        status, detail = result
        s.trace.append({"event":"verification","status":status})
    except Stop as e:
        status, detail = "halted", str(e)
        s.trace.append({"event":"halt","reason":detail})
    return {
        "strategy":strategy,
        "selected":selected,
        "task":task,
        "scenario":scenario,
        "status":status,
        "detail":detail,
        "decision_requests":s.calls,
        "tool_reads":s.reads,
        "plan_versions":s.versions,
        "observed":s.observed,
        "trace":s.trace
    }

def backend_for(name):
    if name=="offline":
        return ScriptedBackend()
    key="OPENAI" if name=="openai" else "ANTHROPIC"
    model=os.getenv(key+"_MODEL")
    if not model or not os.getenv(key+"_API_KEY"):
        raise SystemExit(f"Set {key}_MODEL and {key}_API_KEY, or use offline.")
    return OpenAIBackend(model) if name=="openai" else ClaudeBackend(model)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--strategy",choices=["reactive","planning","hybrid","all"],default="all")
    p.add_argument("--provider",choices=["offline","openai","claude"],default="offline")
    p.add_argument("--scenario",choices=FIXTURES,default="remote")
    p.add_argument("--task",choices=["onboarding","policy"],default="onboarding")
    p.add_argument("--budget",type=int,default=16)
    p.add_argument("--max-plans",type=int,default=3)
    a=p.parse_args()
    b=backend_for(a.provider)
    for strategy in ("reactive","planning","hybrid") if a.strategy=="all" else (a.strategy,):
        print(json.dumps(run(strategy,b,a.scenario,a.task,a.budget,a.max_plans),indent=2))


if __name__=="__main__":
    main()