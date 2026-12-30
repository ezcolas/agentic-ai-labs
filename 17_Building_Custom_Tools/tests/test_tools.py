import unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock
from tools import Gateway,DEMO,Principal,MemoryInventory,HTTPInventory,fixture_server,PolicyRepository,build_registry,decode_json,INVENTORY
from agent import run,Scripted,GPT,Claude,Call
class Bad:
    def __init__(self,code,row):self.code,self.row=code,row
    def fetch(self,*args):return self.code,self.row
class Tests(unittest.TestCase):
    def setUp(self):self.p=PolicyRepository()
    def tearDown(self):self.p.close()
    def g(self,i=None,p=DEMO,b=5):return Gateway(p,build_registry(i or MemoryInventory(),self.p),b)
    def equipment(self,g=None,e="EQ-100"):return (g or self.g()).execute("get_equipment_status",{"equipment_id":e})
    def error(self,r,code):self.assertEqual(r["error"]["code"],code)
    def test_equipment(self):self.assertEqual(self.equipment()["data"]["status"],"ready")
    def test_http(self):
        with fixture_server() as port:
            self.assertEqual(self.equipment(self.g(HTTPInventory(port)))["data"]["status"],"ready")
            self.error(self.equipment(self.g(HTTPInventory(port)),"EQ-200"),"NOT_FOUND_OR_DENIED")
    def test_other_owner(self):self.error(self.equipment(e="EQ-101"),"NOT_FOUND_OR_DENIED")
    def test_cross_tenant(self):self.error(self.equipment(e="EQ-200"),"NOT_FOUND_OR_DENIED")
    def test_absent(self):self.assertEqual(self.equipment(e="EQ-999"),self.equipment(e="EQ-200"))
    def test_upstream_owner(self):self.error(self.equipment(self.g(Bad(200,INVENTORY["EQ-200"]))),"NOT_FOUND_OR_DENIED")
    def test_upstream_id(self):self.error(self.equipment(self.g(Bad(200,{**INVENTORY["EQ-100"],"equipment_id":"EQ-999"}))),"NOT_FOUND_OR_DENIED")
    def test_malformed(self):self.error(self.equipment(self.g(Bad(200,{"status":"ready"}))),"INVALID_UPSTREAM_RESPONSE")
    def test_bad_version(self):self.error(self.equipment(self.g(Bad(200,{**INVENTORY["EQ-100"],"version":"v2"}))),"INVALID_UPSTREAM_RESPONSE")
    def test_bad_enum(self):self.error(self.equipment(self.g(Bad(200,{**INVENTORY["EQ-100"],"status":"weird"}))),"INVALID_TOOL_OUTPUT")
    def test_rate_limit(self):self.assertEqual(self.equipment(self.g(Bad(429,None)))["error"],{"code":"UPSTREAM_RATE_LIMITED","retryable":True})
    def test_upstream_unavailable(self):self.assertEqual(self.equipment(self.g(Bad(503,None)))["error"],{"code":"UPSTREAM_UNAVAILABLE","retryable":True})
    def test_redirect(self):self.error(self.equipment(self.g(Bad(302,None))),"UNEXPECTED_UPSTREAM_STATUS")
    def test_bad_id(self):
        for e in ["https://example.com","EQ-100/../secret","EQ-100?tenant=b","EQ-1000"]:
            self.error(self.equipment(e=e),"INVALID_ARGUMENTS")
    def test_identity_override(self):self.error(self.g().execute("get_equipment_status",{"equipment_id":"EQ-100","tenant":"tenant-b"}),"INVALID_ARGUMENTS")
    def test_scope(self):
        g=self.g(p=Principal("tenant-a","alice",frozenset({"compute"})))
        self.assertEqual([s.name for s in g.exposed()],["calculate_support_time"])
        self.error(self.equipment(g),"PERMISSION_DENIED")
    def test_policy(self):self.assertEqual(self.g().execute("get_current_policy",{"topic":"remote_work"})["data"]["version"],"v2")
    def test_policy_tenant(self):self.assertEqual(self.g(p=Principal("tenant-b","alice",frozenset({"policy:read"}))).execute("get_current_policy",{"topic":"remote_work"})["data"]["version"],"v9")
    def test_ambiguous_policy(self):
        self.p.db.execute("UPDATE policy SET current=1 WHERE tenant='tenant-a' AND topic='remote_work'")
        self.error(self.g().execute("get_current_policy",{"topic":"remote_work"}),"AMBIGUOUS_POLICY_VERSION")
    def test_invalid_calc(self):
        for x in [-1,100001,True,"5"]:self.error(self.g().execute("calculate_support_time",{"tickets":x,"minutes_per_ticket":15}),"INVALID_ARGUMENTS")
    def test_calc(self):self.assertEqual(self.g().execute("calculate_support_time",{"tickets":120,"minutes_per_ticket":15})["data"]["total_minutes"],1800)
    def test_unknown(self):self.error(self.g().execute("run_shell",{}),"UNKNOWN_TOOL")
    def test_output(self):
        g=self.g();g.registry["calculate_support_time"]=replace(g.registry["calculate_support_time"],handler=lambda *_:{"total_minutes":999,"unit":"minutes"})
        self.error(g.execute("calculate_support_time",{"tickets":2,"minutes_per_ticket":3}),"INVALID_TOOL_OUTPUT")
    def test_handler_failure(self):
        class Broken:
            def fetch(self,*a):raise RuntimeError("secret")
        self.error(self.equipment(self.g(Broken())),"TOOL_FAILURE")
    def test_budget(self):
        g=self.g(b=1);self.equipment(g);self.error(self.equipment(g),"BUDGET_EXHAUSTED")
    def test_combined(self):
        r=run(Scripted("combined","EQ-100"),self.g(),"combined")
        self.assertEqual((r["status"],r["decision_requests"],r["tool_attempts"]),("observed",3,2))
    def test_denied_halts(self):
        r=run(Scripted("combined","EQ-200"),self.g(),"combined")
        self.assertEqual((r["status"],r["tool_attempts"]),("halted",1))
    def test_trace(self):
        g=self.g();self.equipment(g);self.assertNotIn("EQ-100",str(g.trace));self.assertNotIn("alice",str(g.trace))
    def test_duplicate_json(self):
        with self.assertRaises(ValueError):decode_json('{"x":1,"x":2}')
    def test_gpt(self):
        c=Mock();item=NS(type="function_call",call_id="c1",name="get_equipment_status",arguments='{"equipment_id":"EQ-100"}')
        c.responses.create.side_effect=[NS(status="completed",output=[item]),NS(status="completed",output=[])]
        self.assertEqual(run(GPT("configured",c),self.g(),"equipment")["status"],"observed")
        self.assertEqual(c.responses.create.call_args.kwargs["input"][-1]["call_id"],"c1")
    def test_claude(self):
        c=Mock();item=NS(type="tool_use",id="c2",name="get_equipment_status",input={"equipment_id":"EQ-100"})
        c.messages.create.side_effect=[NS(stop_reason="tool_use",content=[item]),NS(stop_reason="end_turn",content=[])]
        self.assertEqual(run(Claude("configured",c),self.g(),"equipment")["status"],"observed")
        self.assertEqual(c.messages.create.call_args.kwargs["messages"][-1]["content"][0]["tool_use_id"],"c2")
    def test_round_limit(self):self.assertEqual(run(Scripted("combined","EQ-100"),self.g(),"combined",1)["detail"],"MODEL_ROUND_LIMIT")
    def test_duplicate_call(self):
        class Broken:
            def start(self,*a):pass
            def ask(self):return [Call("a","get_equipment_status",{}),Call("a","get_equipment_status",{})]
        self.assertEqual(run(Broken(),self.g(),"test")["tool_attempts"],0)
if __name__=="__main__":unittest.main()
