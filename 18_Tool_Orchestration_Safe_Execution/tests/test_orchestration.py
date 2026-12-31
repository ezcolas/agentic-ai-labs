import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

from orchestration import (ALL_SCOPES, Budget, Evidence, Fixtures, Principal,
                           Request, ScriptedRouter, Stop, TicketStore, run,
                           verify_evidence)

from providers import ClaudeRouter, OpenAIRouter, parse




class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = TicketStore(os.path.join(self.tmp.name, "tickets.db"))
        self.principal = Principal("emp-001", ALL_SCOPES)

    def invoke(self, scenario="healthy", **kw):
        req = kw.pop("req", Request("emp-001", "triage", "req-1"))
        principal = kw.pop("principal", self.principal)
        budget = kw.pop("budget", Budget())
        self.fixture = kw.pop("fixture", Fixtures(scenario))
        return run(req, principal, self.fixture, budget, store=self.store, **kw)

    def write(self, **kw):
        return self.invoke(req=Request("emp-001", "triage", "req-1", True), **kw)

    def test_healthy(self):
        r = self.invoke()
        self.assertEqual(r["state"], "verified_read")
        self.assertEqual(r["branch"], "standard_troubleshooting")
        self.assertEqual(set(r["evidence"]), {"account","service","existing","policy"})
        self.assertEqual(r["budget_used"], 4)

    def test_status_only(self):
        r = self.invoke(req=Request("emp-001", "status", "req-1"))
        self.assertEqual(r["state"], "verified_read")
        self.assertEqual(self.fixture.calls, {"primary":1})

    def test_locked(self):
        self.assertEqual(self.invoke("locked")["branch"], "account_recovery")

    def test_outage(self):
        self.assertEqual(self.invoke("outage")["branch"], "known_outage")

    def test_retry_success(self):
        r = self.invoke("retry")
        self.assertEqual(r["evidence"]["service"]["source"], "primary")
        self.assertEqual(self.fixture.calls["primary"], 2)
        self.assertNotIn("secondary", self.fixture.calls)

    def test_fallback(self):
        r = self.invoke("fallback")
        self.assertEqual(r["state"], "verified_read")
        self.assertEqual(r["evidence"]["service"]["source"], "secondary")
        self.assertEqual(self.fixture.calls["primary"], 2)
        self.assertEqual(self.fixture.calls["secondary"], 1)

    def test_stale_fallback(self):
        self.assertEqual(self.invoke("stale")["reason"], "stale_evidence")

    def test_both_services_fail(self):
        r = self.invoke("unavailable")
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["reason"], "transient")

    def test_denied_no_fallback(self):
        self.assertEqual(self.invoke("denied")["reason"], "permission_denied")
        self.assertNotIn("secondary", self.fixture.calls)

    def test_invalid_output_no_fallback(self):
        self.assertEqual(self.invoke("malformed")["reason"], "invalid_evidence")
        self.assertNotIn("secondary", self.fixture.calls)

    def test_preflight_scope(self):
        p = Principal("emp-001", ALL_SCOPES - {"kb:read"})
        self.assertEqual(self.invoke(principal=p)["reason"], "permission_denied")
        self.assertEqual(self.fixture.calls, {"account":1})

    def test_wrong_employee(self):
        r = self.invoke(req=Request("emp-002", "triage", "req-1"))
        self.assertEqual(r["reason"], "employee_scope_mismatch")
        self.assertFalse(self.fixture.calls)

    def test_invalid_employee(self):
        r = self.invoke(req=Request("employee; DROP TABLE", "triage", "req-1"))
        self.assertEqual(r["reason"], "invalid_employee")

    def test_invalid_request_id(self):
        self.assertEqual(self.invoke(req=Request("emp-001","triage","bad id"))["reason"],
                         "invalid_request_id")

    def test_budget_atomic(self):
        budget = Budget(limit=2)
        r = self.invoke(budget=budget)
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["reason"], "budget_exceeded")
        self.assertLessEqual(budget.used, 2)

    def test_deadline(self):
        r = self.invoke(budget=Budget(max_seconds=0))
        self.assertEqual(r["reason"], "deadline_exceeded")
        self.assertFalse(self.fixture.calls)

    def test_actual_parallel_join(self):
        barrier = threading.Barrier(3)
        class ConcurrentFixture(Fixtures):
            def read(self, name, timeout):
                if name in {"primary","policy","existing"}:
                    barrier.wait(timeout=1)
                return super().read(name, timeout)
        r = self.invoke(fixture=ConcurrentFixture())
        self.assertEqual(r["state"], "verified_read")

    def test_rule_no_model(self):
        class ForbiddenRouter:
            def pick(self, hint, timeout):
                raise AssertionError("model should not be called")
        self.assertEqual(self.invoke(strategy="rule", router=ForbiddenRouter())["state"],
                         "verified_read")

    def test_hybrid_known_no_model(self):
        self.assertEqual(self.invoke(router=ScriptedRouter("review"))["state"], "verified_read")

    def test_llm_route_allowed(self):
        r = self.invoke(strategy="llm", router=ScriptedRouter("triage"))
        self.assertEqual(r["state"], "verified_read")
        self.assertEqual(r["budget_used"], 6)

    def test_llm_route_conflict(self):
        self.assertEqual(self.invoke(strategy="llm", router=ScriptedRouter("status"))["reason"],
                         "route_conflict")

    def test_invalid_model_route(self):
        self.assertEqual(self.invoke(strategy="llm", router=ScriptedRouter("create"))["reason"],
                         "invalid_model_route")

    def test_missing_router(self):
        self.assertEqual(self.invoke(strategy="llm")["reason"], "router_unavailable")

    def test_ambiguous_rule(self):
        req = Request("emp-001", "ambiguous", "req-1")
        self.assertEqual(self.invoke(req=req, strategy="rule")["reason"], "clarification_required")

    def test_ambiguous_hybrid(self):
        req = Request("emp-001", "ambiguous", "req-1")
        r = self.invoke(req=req, router=ScriptedRouter("triage"))
        self.assertEqual(r["state"], "verified_read")

    def test_ambiguous_no_write(self):
        req = Request("emp-001", "ambiguous", "req-1", True)
        self.assertEqual(self.invoke(req=req, router=ScriptedRouter(), approved=True)["reason"],
                         "explicit_triage_required_for_write")
        self.assertEqual(self.store.count(), 0)

    def test_approval_required(self):
        r = self.write()
        self.assertEqual(r["state"], "approval_required")
        self.assertEqual(self.store.count(), 0)

    def test_approved_verified_write(self):
        r = self.write(approved=True)
        self.assertEqual(r["state"], "verified_write")
        self.assertEqual(self.store.count(), 1)
        self.assertIsNotNone(r["ticket_id"])

    def test_replay_no_duplicate(self):
        one = self.write(approved=True)
        two = self.write(approved=True)
        self.assertEqual(one["ticket_id"], two["ticket_id"])
        self.assertEqual(self.store.count(), 1)
        self.assertIn({"operation":"create","status":"replayed"}, two["trace"])

    def test_idempotency_conflict(self):
        self.write(approved=True)
        with self.assertRaisesRegex(Stop, "idempotency_conflict"):
            self.store.commit(Request("emp-001","triage","req-1",True), "different content")
        self.assertEqual(self.store.count(), 1)

    def test_uncertain_commit_reconciled(self):
        r = self.write(approved=True, uncertain=True)
        self.assertEqual(r["state"], "verified_write")
        self.assertEqual(self.store.count(), 1)
        self.assertIn({"operation":"create","status":"response_lost_after_commit"}, r["trace"])

    def test_unverified_write_pending(self):
        with patch.object(self.store, "reconcile", side_effect=Stop("receipt_unverified")):
            r = self.write(approved=True, uncertain=True)
        self.assertEqual(r["state"], "pending_reconciliation")
        self.assertIsNone(r["ticket_id"])
        self.assertEqual(self.store.count(), 1)

    def test_sql_failure_no_blind_retry(self):
        with patch.object(self.store, "commit", side_effect=sqlite3.OperationalError()) as commit:
            r = self.write(approved=True)
        self.assertEqual(r["state"], "pending_reconciliation")
        self.assertEqual(commit.call_count, 1)

    def test_duplicate_fixture(self):
        r = self.write(scenario="duplicate", approved=True)
        self.assertEqual(r["reason"], "existing_ticket")
        self.assertEqual(self.store.count(), 0)

    def test_outage_no_new_ticket(self):
        self.assertEqual(self.write(scenario="outage", approved=True)["reason"], "known_issue_route")
        self.assertEqual(self.store.count(), 0)

    def test_denied_write(self):
        p = Principal("emp-001", ALL_SCOPES - {"ticket:write"})
        self.assertEqual(self.write(principal=p, approved=True)["reason"], "permission_denied")
        self.assertEqual(self.store.count(), 0)

    def test_missing_receipt_scope_no_write(self):
        p = Principal("emp-001", ALL_SCOPES - {"ticket:read"})
        self.assertEqual(self.write(principal=p, approved=True)["reason"], "permission_denied")
        self.assertEqual(self.store.count(), 0)

    def test_pre_reserve_write_and_verify(self):
        r = self.write(approved=True, budget=Budget(limit=5))
        self.assertEqual(r["reason"], "budget_exceeded")
        self.assertEqual(self.store.count(), 0)

    def test_wrong_evidence_provenance(self):
        with self.assertRaisesRegex(Stop, "invalid_evidence"):
            verify_evidence("primary", Evidence("healthy", "secondary", time.time()))

    def test_trace_has_no_employee_or_ticket_payload(self):
        r = self.write(approved=True)
        trace = json.dumps(r["trace"])
        self.assertNotIn("emp-001", trace)
        self.assertNotIn("VPN connectivity investigation", trace)


class ProviderTests(unittest.TestCase):
    def test_json_valid(self):
        self.assertEqual(parse('{"route":"triage"}'), "triage")

    def test_json_malformed(self):
        for value in ["not json", '{"route":"write"}', '{"route":"triage","approve":true}', '["triage"]']:
            with self.subTest(value=value):
                with self.assertRaisesRegex(Stop, "invalid_model_route"):
                    parse(value)

    def test_openai_mocked_transport(self):
        class Client:
            def __init__(self, **kw):
                self.responses = types.SimpleNamespace(create=self.create)
                assert kw["max_retries"] == 0
            def create(self, **kw):
                assert kw["model"] == "mock-gpt"
                assert kw["input"] == "triage"
                return types.SimpleNamespace(output_text='{"route":"triage"}')
        with patch.dict(sys.modules, {"openai":types.SimpleNamespace(OpenAI=Client)}), \
             patch.dict(os.environ, {"OPENAI_MODEL":"mock-gpt"}):
            self.assertEqual(OpenAIRouter().pick("triage", 1), "triage")

    def test_claude_mocked_transport(self):
        class Client:
            def __init__(self, **kw):
                self.messages = types.SimpleNamespace(create=self.create)
                assert kw["max_retries"] == 0
            def create(self, **kw):
                assert kw["model"] == "mock-claude"
                assert kw["messages"][0]["content"] == "triage"
                return types.SimpleNamespace(content=[types.SimpleNamespace(
                    type="text", text='{"route":"triage"}')])
        with patch.dict(sys.modules, {"anthropic":types.SimpleNamespace(Anthropic=Client)}), \
             patch.dict(os.environ, {"ANTHROPIC_MODEL":"mock-claude"}):
            self.assertEqual(ClaudeRouter().pick("triage", 1), "triage")


if __name__ == "__main__":
    unittest.main()
