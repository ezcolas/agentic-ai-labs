import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from decimal import Decimal
from agent import (run, ScriptedBackend, parse_action, Stop, supported_route, calculate_savings,
                   OpenAIBackend, ClaudeBackend, execute_plan, Session, FIXTURES)

class Fixed:
    def __init__(self, action):
        self.action = action
    def choose(self, *args):
        return json.dumps({"action": self.action})

class Broken:
    def choose(self, *args):
        raise RuntimeError("secret")

class TestAgent(unittest.TestCase):
    def test_all_strategies(self):
        for strategy in ("direct", "react", "consistency", "reflection", "debate", "plan"):
            with self.subTest(strategy=strategy):
                result = run(strategy, ScriptedBackend())
                self.assertEqual(result["route"], "recovery")
                self.assertEqual(result["status"], "verified")

    def test_scenarios(self):
        for scenario, route in [("outage","incident"), ("locked","recovery"),
                                ("healthy","troubleshoot"), ("unknown","escalate"),
                                ("unverified","escalate")]:
            for strategy in ("direct","react","consistency","reflection","debate","plan"):
                with self.subTest(scenario=scenario, strategy=strategy):
                    self.assertEqual(run(strategy, ScriptedBackend(), scenario)["route"], route)

    def test_react_short_circuit(self):
        r = run("react", ScriptedBackend(), "outage")
        self.assertEqual((r["calls"], r["tool_reads"]), (2,1))

    def test_reflection(self):
        r = run("reflection", ScriptedBackend())
        self.assertEqual([e["accepted"] for e in r["trace"] if e["event"] == "verification"], [False, True])

    def test_debate_peer_reviews(self):
        r = run("debate", ScriptedBackend())
        self.assertEqual([e["task"] for e in r["trace"] if e["event"]=="decision"],
                         ["draft","propose","review","review","judge"])

    def test_plan(self):
        r = run("plan", ScriptedBackend())
        self.assertEqual([e["name"] for e in r["trace"] if e["event"]=="subgoal"],
                         ["root","diagnose","find_policy"])

    def test_budget(self):
        r = run("react", ScriptedBackend(), budget=2)
        self.assertEqual(r["status"], "halted")
        self.assertLessEqual(r["calls"] + r["tool_reads"], 2)

    def test_unsafe_action(self):
        self.assertEqual(run("react", Fixed("unlock_account"))["status"], "halted")

    def test_premature_finish(self):
        self.assertEqual(run("react", Fixed("finish_recovery"))["status"], "halted")

    def test_repeat(self):
        r = run("react", Fixed("service"))
        self.assertEqual(r["error"], "unknown or repeated tool")

    def test_wrong_majority(self):
        r = run("consistency", Fixed("incident"))
        self.assertEqual(r["error"], "majority lacks evidence")
        self.assertIsNone(r["route"])

    def test_no_majority(self):
        class Disagree:
            def choose(self, task, payload, allowed):
                return json.dumps({"action": ("incident","recovery","escalate")[payload["sample"]]})
        self.assertEqual(run("consistency", Disagree())["error"], "no majority")

    def test_bad_revision(self):
        self.assertEqual(run("reflection", Fixed("incident"))["error"], "revision rejected")

    def test_provider_failure(self):
        r = run("react", Broken())
        self.assertEqual(r["error"], "provider unavailable")
        self.assertNotIn("secret", str(r))

    def test_invalid_json(self):
        for raw in ['bad', '{"action":"incident","extra":0}', '{"action":"incident","action":"recovery"}',
                    '{"action":true}', '[]', '{"action":"evil"}', '{"action":"incident"} ' * 500]:
            with self.subTest(raw=raw[:30]), self.assertRaises(Stop):
                parse_action(raw, ("incident","recovery"))

    def test_valid_schema(self):
        self.assertEqual(parse_action('{"action":"incident"}', ("incident",)), "incident")

    def test_insufficient_evidence(self):
        self.assertIsNone(supported_route({}))
        self.assertIsNone(supported_route({"service":"healthy","account":"locked"}))

    def test_math(self):
        r = calculate_savings(1200, "0.40", "8")
        self.assertEqual(Decimal(r["gross_savings"]), Decimal("3840"))

    def test_bad_math(self):
        for args in [(-1,"0.5","8"), (5,"1.5","8"), (5,"NaN","8"), (5,"0.5","-1")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                calculate_savings(*args)

    def test_depth(self):
        s = Session(ScriptedBackend(), FIXTURES["locked"])
        with self.assertRaises(Stop):
            execute_plan(s, ("a",[("b",[("c",[("d",["service"])])])]))

    def test_openai_shape(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(output_text='{"action":"recovery"}')
        b = OpenAIBackend("configured", client)
        self.assertEqual(b.choose("propose", {"evidence":{}}, ("recovery",)), '{"action":"recovery"}')
        self.assertFalse(client.responses.create.call_args.kwargs["store"])

    def test_claude_shape(self):
        client=Mock()
        client.messages.create.return_value=SimpleNamespace(content=[SimpleNamespace(type="thinking"),
                                             SimpleNamespace(type="text",text='{"action":"recovery"}')])
        b=ClaudeBackend("configured",client)
        self.assertEqual(b.choose("propose", {"evidence":{}}, ("recovery",)), '{"action":"recovery"}')
        self.assertEqual(client.messages.create.call_args.kwargs["model"], "configured")

if __name__ == "__main__":
    unittest.main()
