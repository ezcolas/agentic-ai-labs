import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
import tempfile
from pathlib import Path

from gateway import Gateway, Principal, TicketStore, approve, TOOLS
from agent import Offline,GPT,Claude,Call,run,decode

P=Principal("tenant-a","alice")
ARGS={"category":"vpn","summary":"VPN access problem"}

class TestTools(unittest.TestCase):
    def setUp(self):
        self.store=TicketStore()
    def tearDown(self):
        self.store.close()
    def g(self,grant=None,budget=5,principal=P,request="req1"):
        return Gateway(principal,request,self.store,grant,budget)

    def test_read(self):
        self.assertEqual(self.g().execute("check_vpn_status",{})["status"],"healthy")
    def test_policy(self):
        self.assertEqual(self.g().execute("get_policy",{"topic":"vpn"})["source"],"IT-001:v3")
    def test_unknown_policy(self):
        self.assertEqual(self.g().execute("get_policy",{"topic":"other"})["error"],"policy_not_found")
    def test_calc(self):
        self.assertEqual(self.g().execute("multiply",{"a":"0.1","b":"0.2"})["value"],"0.02")
    def test_invalid_decimal(self):
        for value in ["2+2","NaN","1e100000","1234567890123","0.1234567"]:
            self.assertEqual(self.g().execute("multiply",{"a":value,"b":"2"})["error"],"invalid_decimal")
    def test_unknown_tool(self):
        self.assertEqual(self.g().execute("execute_shell",{})["error"],"tool_not_allowed")
    def test_schema(self):
        for args in [{},{"a":2,"b":"8"},{"a":"2","b":"8","extra":""},None]:
            self.assertEqual(self.g().execute("multiply",args)["error"],"invalid_arguments")
    def test_no_approval(self):
        self.assertEqual(self.g().execute("create_support_ticket",ARGS)["error"],"approval_required_or_mismatch")
        self.assertEqual(self.store.count(),0)
    def test_model_cannot_approve(self):
        self.assertEqual(self.g().execute("create_support_ticket",{**ARGS,"approved":"true"})["error"],"invalid_arguments")
    def test_approval_mismatch(self):
        grant=approve(P,"req1",ARGS)
        self.assertEqual(self.g(grant).execute("create_support_ticket",{**ARGS,"summary":"other"})["error"],"approval_required_or_mismatch")
    def test_approval_identity(self):
        grant=approve(P,"req1",ARGS)
        self.assertEqual(self.g(grant,principal=Principal("tenant-b","alice")).execute("create_support_ticket",ARGS)["error"],
                         "approval_required_or_mismatch")
    def test_approval_request_binding(self):
        grant=approve(P,"req1",ARGS)
        self.assertEqual(self.g(grant,request="req2").execute("create_support_ticket",ARGS)["error"],
                         "approval_required_or_mismatch")
    def test_permission_independent(self):
        p=Principal("tenant-a","alice",False)
        self.assertEqual(self.g(approve(p,"req1",ARGS),principal=p).execute("create_support_ticket",ARGS)["error"],"permission_denied")
    def test_valid_create(self):
        r=self.g(approve(P,"req1",ARGS)).execute("create_support_ticket",ARGS)
        self.assertTrue(r["ok"])
        self.assertTrue(r["ticket_id"].startswith("LOCAL-"))
        self.assertFalse(r["replayed"])
        self.assertEqual(self.store.count(),1)
    def test_idempotent(self):
        grant=approve(P,"req1",ARGS)
        a=self.g(grant).execute("create_support_ticket",ARGS)
        b=self.g(grant).execute("create_support_ticket",ARGS)
        self.assertEqual(a["ticket_id"],b["ticket_id"])
        self.assertTrue(b["replayed"])
        self.assertEqual(self.store.count(),1)
    def test_idempotency_conflict(self):
        self.g(approve(P,"req1",ARGS)).execute("create_support_ticket",ARGS)
        changed={**ARGS,"summary":"Different request"}
        self.assertEqual(self.g(approve(P,"req1",changed)).execute("create_support_ticket",changed)["error"],"idempotency_conflict")
        self.assertEqual(self.store.count(),1)
    def test_persistent_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"lab.db")
            a=TicketStore(path)
            r=Gateway(P,"r",a,approve(P,"r",ARGS)).execute("create_support_ticket",ARGS)
            a.close()
            b=TicketStore(path)
            try:
                x=Gateway(P,"r",b,approve(P,"r",ARGS)).execute("create_support_ticket",ARGS)
                self.assertEqual(r["ticket_id"],x["ticket_id"])
                self.assertEqual(b.count(),1)
            finally:b.close()
    def test_budget(self):
        g=self.g(budget=1)
        g.execute("check_vpn_status",{})
        self.assertEqual(g.execute("create_support_ticket",ARGS)["error"],"tool_budget_exhausted")
        self.assertEqual(g.attempts,1)
    def test_offline_approved(self):
        r=run(Offline("ticket",ARGS["summary"]),self.g(approve(P,"req1",ARGS)),"ticket")
        self.assertEqual((r["status"],r["decision_requests"],r["tool_attempts"]),("observed",3,2))
        self.assertEqual(self.store.count(),1)
    def test_offline_unapproved(self):
        r=run(Offline("ticket",ARGS["summary"]),self.g(),"ticket")
        self.assertEqual(r["status"],"halted")
        self.assertEqual(self.store.count(),0)
    def test_offline_round_limit(self):
        r=run(Offline("ticket",ARGS["summary"]),self.g(approve(P,"req1",ARGS)),"ticket",1)
        self.assertEqual(r["detail"],"model round limit exhausted")
        self.assertEqual(self.store.count(),0)
    def test_duplicate_batch(self):
        class Bad:
            def start(self,q): pass
            def ask(self): return [Call("x","check_vpn_status",{}),Call("x","check_vpn_status",{})]
        self.assertEqual(run(Bad(),self.g(),"test")["tool_attempts"],0)
    def test_decode(self):
        self.assertIsNone(decode('{"a":"1","a":"2"}'))
        self.assertIsNone(decode("bad"))
    def test_openai_native_contract_mocked(self):
        client=Mock()
        item=NS(type="function_call",call_id="c1",name="multiply",arguments='{"a":"2","b":"8"}')
        client.responses.create.side_effect=[NS(status="completed",output=[item]),NS(status="completed",output=[])]
        r=run(GPT("configured",client),self.g(),"multiply")
        self.assertEqual(r["evidence"][0]["result"]["value"],"16")
        kw=client.responses.create.call_args.kwargs
        self.assertFalse(kw["store"])
        self.assertEqual(kw["input"][-1]["call_id"],"c1")
        self.assertTrue(all(t["strict"] for t in kw["tools"]))
    def test_claude_native_contract_mocked(self):
        client=Mock()
        item=NS(type="tool_use",id="c2",name="check_vpn_status",input={})
        client.messages.create.side_effect=[NS(stop_reason="tool_use",content=[item]),NS(stop_reason="end_turn",content=[])]
        r=run(Claude("configured",client),self.g(),"vpn")
        self.assertEqual(r["status"],"observed")
        kw=client.messages.create.call_args.kwargs
        self.assertEqual(kw["messages"][-1]["content"][0]["tool_use_id"],"c2")
        self.assertFalse(kw["messages"][-1]["content"][0]["is_error"])
    def test_incomplete_provider(self):
        client=Mock()
        client.responses.create.return_value=NS(status="incomplete",output=[])
        self.assertEqual(run(GPT("configured",client),self.g(),"test")["status"],"halted")
    def test_provider_failure_after_commit(self):
        class Failing:
            def start(self,q):self.i=0
            def ask(self):
                self.i+=1
                if self.i==1:return [Call("1","create_support_ticket",ARGS)]
                raise RuntimeError("secret")
            def submit(self,results):pass
        r=run(Failing(),self.g(approve(P,"req1",ARGS)),"ticket")
        self.assertEqual(r["status"],"halted")
        self.assertEqual(self.store.count(),1)
        self.assertTrue(r["evidence"][0]["result"]["ok"])
        self.assertNotIn("secret",str(r))

if __name__=="__main__":
    unittest.main()
