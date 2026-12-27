import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from agent import (run, ScriptedBackend, check_plan, decode, Stop, verdict, Session,
                   FIXTURES, OpenAIBackend, ClaudeBackend)

class Response:
    def __init__(self, raw): self.raw=raw
    def decide(self,*args): return self.raw

class TestLoops(unittest.TestCase):
    def test_all_workflows(self):
        for strategy in ("reactive","planning","hybrid"):
            for scenario,status in [("onsite","ready"),("remote","ready"),("denied","blocked"),
                        ("device_pending","blocked"),("stale_policy","needs_review"),
                        ("unknown","needs_review"),("tool_error","halted")]:
                with self.subTest(strategy=strategy,scenario=scenario):
                    self.assertEqual(run(strategy,ScriptedBackend(),scenario)["status"],status)

    def test_remote_reactive(self):
        r=run("reactive",ScriptedBackend())
        self.assertEqual((r["decision_requests"],r["tool_reads"],r["plan_versions"]),(6,6,0))

    def test_remote_closed_loop_replan(self):
        r=run("planning",ScriptedBackend())
        self.assertEqual((r["decision_requests"],r["tool_reads"],r["plan_versions"]),(2,6,2))
        plans=[x["steps"] for x in r["trace"] if x["event"]=="plan"]
        self.assertNotIn("vpn",plans[0])
        self.assertIn("vpn",plans[1])
        self.assertNotIn("request",plans[1])

    def test_onsite(self):
        r=run("planning",ScriptedBackend(),"onsite")
        self.assertEqual((r["decision_requests"],r["tool_reads"],r["plan_versions"]),(1,5,1))

    def test_denied_early_stop(self):
        for strategy in ("reactive","planning","hybrid"):
            r=run(strategy,ScriptedBackend(),"denied")
            self.assertEqual(set(r["observed"]),{"request","approval"})

    def test_policy_hybrid_direct(self):
        r=run("hybrid",ScriptedBackend(),task="policy")
        self.assertEqual((r["selected"],r["decision_requests"],r["tool_reads"]),("direct",0,1))
        self.assertEqual(r["status"],"verified_policy")

    def test_policy_other_modes(self):
        for strategy in ("reactive","planning"):
            r=run(strategy,ScriptedBackend(),task="policy")
            self.assertEqual((r["decision_requests"],r["tool_reads"]),(1,1))
            self.assertEqual(r["status"],"verified_policy")

    def test_hybrid_complex(self):
        r=run("hybrid",ScriptedBackend())
        self.assertEqual(r["selected"],"planning")

    def test_policy_stale(self):
        for strategy in ("reactive","planning","hybrid"):
            self.assertEqual(run(strategy,ScriptedBackend(),"stale_policy",task="policy")["status"],"needs_review")

    def test_budget(self):
        for strategy in ("reactive","planning","hybrid"):
            r=run(strategy,ScriptedBackend(),budget=2)
            self.assertEqual(r["status"],"halted")
            self.assertLessEqual(r["decision_requests"]+r["tool_reads"],2)

    def test_replan_limit(self):
        r=run("planning",ScriptedBackend(),max_plans=1)
        self.assertEqual(r["status"],"halted")
        self.assertEqual(r["observed"],{"request":"remote"})

    def test_bad_plan_order(self):
        r=run("planning",Response('{"plan":["approval","request","account","device","policy"]}'))
        self.assertEqual(r["status"],"halted")
        self.assertEqual(r["tool_reads"],0)

    def test_bad_plan_coverage(self):
        for raw in ['{"plan":["request"]}', '{"plan":["request","approval","account","device","vpn"]}',
                    '{"plan":["request","approval","account","device","device"]}',
                    '{"plan":["request","approval","account","device","create_account"]}']:
            self.assertEqual(run("planning",Response(raw))["tool_reads"],0)
            self.assertEqual(run("planning",Response(raw))["status"],"halted")

    def test_authorization(self):
        for raw in ['{"action":"create_account"}','{"action":"approval"}','{"action":"vpn"}']:
            r=run("reactive",Response(raw))
            self.assertEqual((r["status"],r["tool_reads"]),("halted",0))

    def test_repeated_action(self):
        r=run("reactive",Response('{"action":"request"}'))
        self.assertEqual((r["status"],r["tool_reads"]),("halted",1))

    def test_bad_schema(self):
        for raw in ('bad','{"action":"request","action":"approval"}','[]','{"action":true}',
                    '{"action":"request","extra":0}','x'*4097):
            self.assertEqual(run("reactive",Response(raw))["status"],"halted")

    def test_partial_not_ready(self):
        self.assertIsNone(verdict("onboarding",{"request":"remote","approval":"approved",
            "account":"ready","device":"ready","policy":"current"}))

    def test_gateway_out_of_order(self):
        s=Session("onboarding",ScriptedBackend(),FIXTURES["remote"],16,3)
        with self.assertRaises(Stop):s.read("account")

    def test_failure_stops(self):
        r=run("planning",ScriptedBackend(),"tool_error")
        self.assertEqual(r["status"],"halted")
        self.assertNotIn("account",r["observed"])
        self.assertNotIn("vpn",r["observed"])

    def test_provider_failure(self):
        class Broken:
            def decide(self,*args): raise RuntimeError("private details")
        r=run("reactive",Broken())
        self.assertEqual(r["detail"],"provider unavailable")
        self.assertNotIn("private details",str(r))

    def test_openai_contract(self):
        client=Mock()
        client.responses.create.return_value=SimpleNamespace(output_text='{"action":"request"}')
        b=OpenAIBackend("configured",client)
        self.assertEqual(b.decide("action",{}),'{"action":"request"}')
        self.assertEqual(client.responses.create.call_args.kwargs["model"],"configured")
        self.assertFalse(client.responses.create.call_args.kwargs["store"])

    def test_claude_contract(self):
        client=Mock()
        client.messages.create.return_value=SimpleNamespace(content=[SimpleNamespace(type="thinking"),
                                     SimpleNamespace(type="text",text='{"plan":["request"]}')])
        b=ClaudeBackend("configured",client)
        self.assertEqual(b.decide("plan",{}),'{"plan":["request"]}')
        self.assertEqual(client.messages.create.call_args.kwargs["model"],"configured")

    def test_independent_order(self):
        self.assertEqual(check_plan("onboarding",{},["request","approval","device","policy","account"]),
                         ["request","approval","device","policy","account"])

    def test_bad_limits(self):
        for budget in [0,129,True]:
            with self.assertRaises(ValueError):run("planning",ScriptedBackend(),budget=budget)

if __name__=="__main__":
    unittest.main()
