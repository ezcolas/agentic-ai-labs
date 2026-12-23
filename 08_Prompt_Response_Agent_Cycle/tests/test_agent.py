import unittest
from agent import ModelReply, Rejected, run_agent, scripted_backend, parse_decision

class CycleTests(unittest.TestCase):
    def execute(self, *responses, **options):
        iterator = iter(responses)
        return run_agent("Password help","demo-tenant",lambda *_:ModelReply(next(iterator)),**options)

    def test_complete_cycle(self):
        result = run_agent("Reset my password","demo-tenant",scripted_backend)
        self.assertEqual(result.status,"completed")
        self.assertIn("approved IT portal",result.answer)
        self.assertEqual([e["event"] for e in result.trace],["model_response","lookup","model_response","final"])

    def test_clarify(self):
        self.assertEqual(run_agent("Help","demo-tenant",scripted_backend).status,"clarify")

    def test_bad_json(self):
        self.assertEqual(self.execute("not JSON").status,"rejected")

    def test_duplicate_json_keys(self):
        with self.assertRaises(Rejected):
            parse_decision('{"action":"lookup","action":"final","policy_id":"password"}')

    def test_unknown_tool(self):
        self.assertEqual(self.execute('{"action":"reset_account","policy_id":"password"}').status,"rejected")

    def test_injected_tenant(self):
        self.assertEqual(self.execute('{"action":"lookup","policy_id":"password","tenant_id":"other-tenant"}').status,"rejected")

    def test_unauthorized_policy(self):
        r = run_agent("vacation","other-tenant",scripted_backend)
        self.assertEqual(r.status,"rejected")
        self.assertNotIn("manager approval",r.answer)

    def test_missing_evidence(self):
        self.assertEqual(self.execute('{"action":"final","policy_id":"password"}').status,"rejected")

    def test_repeat_detection(self):
        s='{"action":"lookup","policy_id":"password"}'
        self.assertEqual(self.execute(s,s).status,"loop_detected")

    def test_step_limit(self):
        self.assertEqual(self.execute('{"action":"lookup","policy_id":"password"}',max_steps=1,max_tool_calls=1).status,"step_budget")

    def test_tool_limit(self):
        self.assertEqual(self.execute('{"action":"lookup","policy_id":"password"}',
            '{"action":"lookup","policy_id":"vacation"}',max_tool_calls=1).status,"tool_budget")

    def test_model_failure(self):
        def broken(*args):
            raise TimeoutError()
        self.assertEqual(run_agent("password","demo-tenant",broken).status,"model_error")

    def test_deadline(self):
        ticks=iter([0,1,2,31,32])
        self.assertEqual(self.execute('{"action":"lookup","policy_id":"password"}',
            deadline_seconds=30,clock=lambda:next(ticks)).status,"deadline")

    def test_size_limit(self):
        self.assertEqual(self.execute("x"*2049).status,"rejected")

    def test_no_raw_question_in_trace(self):
        r = run_agent("Sensitive demo 123 password","demo-tenant",scripted_backend)
        self.assertNotIn("Sensitive demo 123",str(r.trace))

if __name__=="__main__":
    unittest.main()
