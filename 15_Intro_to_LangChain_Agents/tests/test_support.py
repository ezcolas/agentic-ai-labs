import importlib.util
import unittest
from support import Gateway, Principal, offline_run, report, validate_question
from agent import native_run, build_native, fake_native_model

def gateway(limit=4):
    return Gateway(Principal("tenant-a","alice"),limit)

class TestSupport(unittest.TestCase):
    def test_policy(self):
        g=gateway()
        r=g.invoke("get_policy",{"topic":"vpn"})
        self.assertEqual(r["source"],"IT-001:v3")
        self.assertTrue(r["ok"])

    def test_vpn(self):
        self.assertTrue(gateway().invoke("check_vpn_status",{})["ok"])

    def test_ticket_owner(self):
        self.assertEqual(gateway().invoke("get_ticket_status",{"ticket_id":"T-100"})["value"],"investigating")

    def test_other_owner(self):
        self.assertEqual(gateway().invoke("get_ticket_status",{"ticket_id":"T-101"})["error"],"not_found_or_denied")

    def test_cross_tenant(self):
        self.assertEqual(gateway().invoke("get_ticket_status",{"ticket_id":"T-200"})["error"],"not_found_or_denied")

    def test_absent_matches_denied(self):
        g=gateway()
        self.assertEqual(g.invoke("get_ticket_status",{"ticket_id":"T-999"}),
                         g.invoke("get_ticket_status",{"ticket_id":"T-101"}))

    def test_identity_override_rejected(self):
        self.assertEqual(gateway().invoke("get_ticket_status",{"ticket_id":"T-200","tenant":"tenant-b"})["error"],
                         "invalid_arguments")

    def test_write_rejected(self):
        self.assertEqual(gateway().invoke("reset_password",{})["error"],"tool_not_allowed")

    def test_invalid_schema(self):
        for args in [{"ticket_id":100},{}, {"ticket_id":"T-100","extra":"x"},["T-100"]]:
            self.assertEqual(gateway().invoke("get_ticket_status",args)["error"],"invalid_arguments")

    def test_invalid_ticket(self):
        self.assertEqual(gateway().invoke("get_ticket_status",{"ticket_id":"'; DROP TABLE"})["error"],"invalid_ticket_id")

    def test_missing_policy(self):
        self.assertEqual(gateway().invoke("get_policy",{"topic":"unknown"})["error"],"policy_not_found")

    def test_budget(self):
        g=gateway(1)
        g.invoke("check_vpn_status",{})
        self.assertEqual(g.invoke("get_policy",{"topic":"vpn"})["error"],"tool_budget_exhausted")
        self.assertEqual(g.attempts,1)
        self.assertEqual(len(g.observations),1)

    def test_failed_attempt_consumes_budget(self):
        g=gateway(1)
        g.invoke("get_ticket_status",{"ticket_id":"T-200"})
        self.assertEqual(g.invoke("check_vpn_status",{})["error"],"tool_budget_exhausted")

    def test_offline_multi_tool(self):
        r=offline_run("Check VPN status and ticket T-100",gateway())
        self.assertEqual(r["status"],"observed")
        self.assertEqual([x["tool"] for x in r["evidence"]],["check_vpn_status","get_ticket_status"])

    def test_offline_denial(self):
        r=offline_run("Ticket T-200",gateway())
        self.assertEqual(r["status"],"needs_review")
        self.assertEqual(r["evidence"],[])

    def test_partial(self):
        r=offline_run("Check VPN status and ticket T-200",gateway())
        self.assertEqual(r["status"],"partial")
        self.assertEqual(len(r["evidence"]),1)

    def test_offline_budget_halt(self):
        r=offline_run("Check VPN status and ticket T-100",gateway(1))
        self.assertEqual(r["status"],"halted")
        self.assertEqual(r["tool_attempts"],1)

    def test_no_evidence(self):
        self.assertEqual(offline_run("Hello",gateway())["status"],"needs_review")

    def test_fresh_evidence_only(self):
        g=gateway()
        offline_run("Ticket T-100",g)
        self.assertEqual(offline_run("Hello",g)["evidence"],[])

    def test_invalid_limits(self):
        for n in (0,21,True):
            with self.assertRaises(ValueError):gateway(n)

    def test_question_limit(self):
        for q in ("", "   ", "x"*1001):
            with self.assertRaises(ValueError):validate_question(q)

    def test_native_wrapper_contract_without_framework(self):
        class GraphStub:
            def invoke(self, state, config):
                self.state,self.config=state,config
                # Fake generated text deliberately false; wrapper must not expose it.
                return {"messages":[{"role":"assistant","content":"ticket status: fabricated"}]}
        g=gateway()
        graph=GraphStub()
        r=native_run(graph,"Ticket T-100",g,"server-thread")
        self.assertEqual(graph.config,{"recursion_limit":12,"configurable":{"thread_id":"server-thread"}})
        self.assertEqual(r["status"],"needs_review")
        self.assertNotIn("fabricated",str(r))

    def test_native_wrapper_budget_exhaustion(self):
        g=gateway(1)
        class GraphStub:
            def invoke(self,*args,**kwargs):
                g.invoke("check_vpn_status",{})
                g.invoke("get_ticket_status",{"ticket_id":"T-100"})
        r=native_run(GraphStub(),"Check ticket and VPN",g)
        self.assertEqual(r["status"],"halted")
        self.assertEqual(r["detail"],"tool budget exhausted")
        self.assertEqual(r["tool_attempts"],1)

    def test_native_wrapper_failure(self):
        class Broken:
            def invoke(self,*args,**kwargs): raise RuntimeError("private details")
        r=native_run(Broken(),"Check VPN",gateway())
        self.assertEqual(r["status"],"halted")
        self.assertNotIn("private details",str(r))

@unittest.skipUnless(importlib.util.find_spec("langchain") and importlib.util.find_spec("langgraph"),
                     "LangChain/LangGraph not installed; install requirements-live.txt")
class TestNativeOptional(unittest.TestCase):
    def test_actual_langchain_fake_model_graph(self):
        g=gateway()
        graph=build_native(fake_native_model(),g)
        r=native_run(graph,"Check VPN status",g)
        self.assertEqual(r["status"],"observed")
        self.assertEqual(r["evidence"][0]["source"],"MONITOR:VPN")

if __name__=="__main__":
    unittest.main()
