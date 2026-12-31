import json
import os
import sys
import threading
import types
import unittest
from unittest.mock import patch
from mas import (Agent, Budget, DOMAINS, Evidence, Principal, Scripted, Stop,
                 Store, exact_list, run)
from providers import OpenAIIntelligence, ClaudeIntelligence, parse


class TestArchitectures(unittest.TestCase):
    def invoke(self, mode="multi", *, scenario="normal", scopes=DOMAINS,
               required=DOMAINS, budget=None, factory=Scripted, store=None):
        return run(mode, required, Principal(scopes), store or Store(scenario),
                   budget or Budget(), factory)

    def test_same_answer(self):
        s, m = self.invoke("single"), self.invoke("multi")
        self.assertEqual(s["state"], "verified_complete")
        self.assertEqual(m["state"], "verified_complete")
        self.assertEqual(s["answer"], m["answer"])

    def test_single_calls(self):
        r = self.invoke("single")
        self.assertEqual((r["model_attempts"], r["tool_attempts"]), (2,2))

    def test_multi_calls(self):
        r = self.invoke()
        self.assertEqual((r["model_attempts"], r["tool_attempts"]), (4,2))

    def test_single_domain_cost_equal(self):
        required = frozenset({"hr"})
        self.assertEqual(self.invoke("single", required=required)["model_attempts"], 2)
        self.assertEqual(self.invoke("multi", required=required)["model_attempts"], 2)

    def test_real_parallel(self):
        barrier = threading.Barrier(2)
        class WaitStore(Store):
            def read(self, domain, **kw):
                barrier.wait(timeout=1)
                return super().read(domain, **kw)
        self.assertEqual(self.invoke(store=WaitStore())["state"], "verified_complete")

    def test_specialists_have_separate_instances(self):
        ids = []
        class Capture(Scripted):
            def __init__(self):
                ids.append(self)
        self.invoke(factory=Capture)
        self.assertEqual(len(ids), 2)
        self.assertIsNot(ids[0], ids[1])

    def test_scoped_context(self):
        seen = {}
        class Capture(Scripted):
            def decide(self, role, phase, payload, timeout):
                seen[(role, phase)] = payload
                return super().decide(role, phase, payload, timeout)
        r = self.invoke(factory=Capture)
        self.assertEqual(r["state"], "verified_complete")
        self.assertEqual(seen["hr_specialist","plan"]["required"], ["hr"])
        self.assertEqual(seen["it_specialist","plan"]["required"], ["it"])
        self.assertEqual([e["domain"] for e in seen["hr_specialist","report"]["evidence"]], ["hr"])
        self.assertEqual([e["domain"] for e in seen["it_specialist","report"]["evidence"]], ["it"])

    def test_single_sees_both(self):
        seen = []
        class Capture(Scripted):
            def decide(self, role, phase, payload, timeout):
                if phase=="report":
                    seen.extend(e["domain"] for e in payload["evidence"])
                return super().decide(role, phase, payload, timeout)
        self.invoke("single", factory=Capture)
        self.assertEqual(sorted(seen), ["hr","it"])

    def test_denied_before_model(self):
        for mode in ["single","multi"]:
            r = self.invoke(mode, scopes=frozenset({"hr"}))
            self.assertEqual(r["state"], "blocked")
            self.assertEqual(r["model_attempts"], 0)
            self.assertEqual(r["tool_attempts"], 0)

    def test_direct_scope_enforcement(self):
        with self.assertRaisesRegex(Stop, "scope_denied"):
            Store().read("hr", principal=Principal(DOMAINS), allowed={"it"}, timeout=1)

    def test_user_scope_enforcement(self):
        with self.assertRaisesRegex(Stop, "scope_denied"):
            Store().read("hr", principal=Principal({"it"}), allowed={"hr"}, timeout=1)

    def test_missing_specialist_partial(self):
        r = self.invoke(scenario="missing-it")
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["missing_domains"], ["it"])
        self.assertEqual(r["answer"][0]["domain"], "hr")

    def test_missing_single_atomic_report(self):
        r = self.invoke("single", scenario="missing-it")
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["missing_domains"], ["hr","it"])

    def test_dependency_failure(self):
        r = self.invoke(scenario="failure-it")
        self.assertEqual(r["failures"]["it_specialist"], "dependency_failed")

    def test_stale_evidence(self):
        r = self.invoke(scenario="stale-hr")
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["failures"]["hr_specialist"], "stale_evidence")
        self.assertEqual(r["missing_domains"], ["hr"])

    def test_wrong_source(self):
        r = self.invoke(scenario="wrong-source")
        self.assertEqual(r["failures"]["it_specialist"], "invalid_evidence")

    def test_model_budget_differs(self):
        self.assertEqual(self.invoke("single", budget=Budget(max_models=2))["state"], "verified_complete")
        r = self.invoke("multi", budget=Budget(max_models=2))
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["model_attempts"], 0)

    def test_tool_budget(self):
        r = self.invoke(budget=Budget(max_tools=1))
        self.assertEqual(r["failures"]["coordinator"], "tool_budget")
        self.assertEqual(r["tool_attempts"], 0)

    def test_single_budget_guard(self):
        r = self.invoke("single", budget=Budget(max_models=1))
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["model_attempts"], 1)

    def test_deadline(self):
        for mode in ["single","multi"]:
            self.assertEqual(self.invoke(mode, budget=Budget(max_seconds=0))["state"], "blocked")

    def test_extra_scope_model_denied(self):
        class Bad(Scripted):
            def decide(self, role, phase, payload, timeout):
                if role=="hr_specialist" and phase=="plan":
                    return {"domains":["hr","it"]}
                return super().decide(role, phase, payload, timeout)
        r = self.invoke(factory=Bad)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["failures"]["hr_specialist"], "invalid_model_proposal")

    def test_fabricated_ref_rejected(self):
        class Bad(Scripted):
            def decide(self, role, phase, payload, timeout):
                if role=="it_specialist" and phase=="report":
                    return {"refs":["fake-ref"]}
                return super().decide(role, phase, payload, timeout)
        r = self.invoke(factory=Bad)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["missing_domains"], ["it"])

    def test_malformed_model_reply(self):
        class Bad(Scripted):
            def decide(self, *args):
                return {"domains":"hr"}
        self.assertEqual(self.invoke(factory=Bad)["state"], "blocked")

    def test_model_failure(self):
        class Bad(Scripted):
            def decide(self, *args):
                raise RuntimeError("secret credentials")
        r = self.invoke(factory=Bad)
        self.assertEqual(r["state"], "blocked")
        self.assertNotIn("secret credentials", str(r))

    def test_no_evidence_in_trace(self):
        r = self.invoke()
        self.assertNotIn("Synthetic policy", str(r["trace"]))

    def test_exact_list_duplicate(self):
        with self.assertRaisesRegex(Stop, "invalid_model_proposal"):
            exact_list({"domains":["hr","hr"]}, "domains", {"hr"})

    def test_extra_keys_rejected(self):
        with self.assertRaisesRegex(Stop, "invalid_model_proposal"):
            exact_list({"domains":["hr"],"approve":True}, "domains", {"hr"})

    def test_missing_domain_rejected(self):
        with self.assertRaisesRegex(Stop, "invalid_model_proposal"):
            exact_list({"domains":["hr"]}, "domains", DOMAINS)

    def test_claim_mismatch(self):
        class WrongStore(Store):
            def read(self, domain, **kw):
                e = super().read(domain, **kw)
                return Evidence(e.domain,e.ref,"changed text",e.observed_at)
        self.assertEqual(self.invoke(store=WrongStore())["state"], "blocked")


class TestProviders(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse('{"refs":["IT-VPN-01"]}'), {"refs":["IT-VPN-01"]})

    def test_parse_bad(self):
        for value in ["x","[]","null"]:
            with self.subTest(value=value),self.assertRaisesRegex(Stop,"invalid_model_proposal"):
                parse(value)

    def test_openai_mock(self):
        class Client:
            def __init__(self, **kw):
                assert kw["max_retries"] == 0
                self.responses = types.SimpleNamespace(create=self.create)
            def create(self, **kw):
                assert kw["model"] == "mock"
                assert json.loads(kw["input"])["role"]=="hr_specialist"
                return types.SimpleNamespace(output_text='{"domains":["hr"]}')
        with patch.dict(sys.modules,{"openai":types.SimpleNamespace(OpenAI=Client)}), patch.dict(os.environ,{"OPENAI_MODEL":"mock"}):
            self.assertEqual(OpenAIIntelligence().decide("hr_specialist","plan",{"required":["hr"]},1),{"domains":["hr"]})

    def test_claude_mock(self):
        class Client:
            def __init__(self, **kw):
                assert kw["max_retries"] == 0
                self.messages = types.SimpleNamespace(create=self.create)
            def create(self, **kw):
                assert kw["model"] == "mock"
                assert json.loads(kw["messages"][0]["content"])["phase"]=="plan"
                return types.SimpleNamespace(content=[types.SimpleNamespace(type="text",text='{"domains":["hr"]}')])
        with patch.dict(sys.modules,{"anthropic":types.SimpleNamespace(Anthropic=Client)}), patch.dict(os.environ,{"ANTHROPIC_MODEL":"mock"}):
            self.assertEqual(ClaudeIntelligence().decide("hr_specialist","plan",{"required":["hr"]},1),{"domains":["hr"]})


if __name__ == "__main__":
    unittest.main()
