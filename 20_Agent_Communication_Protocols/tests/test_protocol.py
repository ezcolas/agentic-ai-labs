import json
import os
import sys
import types
import unittest
from unittest.mock import patch
from protocol import (Budget,Channel,DOCS,Endpoint,MAX_BYTES,MAX_HOPS,Principal,
                      Reject,Scripted,decode,demo,encode,make_message,now_ms,verify_reply)
from providers import GPT,Claude,parse


class Tests(unittest.TestCase):
    def setUp(self):
        self.p=Principal("coordinator","demo",frozenset({"policy:hr:read","policy:it:read","notice:publish"}))
        self.hr=Endpoint("hr")
        self.it=Endpoint("it")
        self.budget=Budget()
        self.channel=Channel([self.hr,self.it],self.budget)
        self.req=make_message("coordinator","it","request",{"domain":"it"})

    def test_wire_roundtrip(self):
        self.assertEqual(decode(encode(self.req)),self.req)

    def test_direct(self):
        r=self.channel.exchange(encode(self.req),self.p,"direct")
        self.assertEqual(r["payload"],{"ref":"IT-POLICY-01"})
        self.assertEqual(self.budget.sent,2)

    def test_mediated(self):
        r=self.channel.exchange(encode(self.req),self.p)
        self.assertEqual(r["payload"],{"ref":"IT-POLICY-01"})
        self.assertEqual(len(self.channel.queue),0)
        self.assertIn("broker_dispatch",[e["event"] for e in self.budget.trace])

    def test_compare_same_evidence(self):
        direct,mediated=demo("direct"),demo("mediated")
        self.assertEqual(direct["results"],mediated["results"])
        self.assertEqual(direct["messages"],4)
        self.assertEqual(mediated["messages"],4)

    def test_unknown_version(self):
        with self.assertRaisesRegex(Reject,"unsupported_version"):
            encode({**self.req,"version":"2.0"})

    def test_extra_field(self):
        with self.assertRaisesRegex(Reject,"invalid_envelope"):
            encode({**self.req,"admin":True})

    def test_missing_field(self):
        del self.req["sender"]
        with self.assertRaisesRegex(Reject,"invalid_envelope"):
            encode(self.req)

    def test_malformed_json(self):
        with self.assertRaisesRegex(Reject,"invalid_json"):
            decode(b"{!")

    def test_duplicate_json_key(self):
        with self.assertRaisesRegex(Reject,"duplicate_json_key"):
            decode(b'{"sender":"hr","sender":"it"}')

    def test_nan_rejected(self):
        with self.assertRaisesRegex(Reject,"nonfinite_json"):
            decode(b'{"a":NaN}')

    def test_max_size(self):
        with self.assertRaisesRegex(Reject,"message_size"):
            decode(b"x"*(MAX_BYTES+1))

    def test_payload_type(self):
        with self.assertRaisesRegex(Reject,"invalid_payload"):
            encode({**self.req,"payload":{"domain":["it"]}})

    def test_unknown_payload(self):
        with self.assertRaisesRegex(Reject,"invalid_payload"):
            encode({**self.req,"payload":{"domain":"it","password":"secret"}})

    def test_expired(self):
        with self.assertRaisesRegex(Reject,"expired"):
            encode({**self.req,"expires_ms":now_ms()-1})
        self.assertEqual(self.it.executions,0)

    def test_hop_limit(self):
        with self.assertRaisesRegex(Reject,"hop_limit"):
            encode({**self.req,"hop":MAX_HOPS+1})

    def test_spoof(self):
        with self.assertRaisesRegex(Reject,"identity_mismatch"):
            self.channel.exchange(encode({**self.req,"sender":"hr"}),self.p)
        self.assertEqual(self.budget.sent,0)

    def test_wrong_tenant(self):
        with self.assertRaisesRegex(Reject,"identity_mismatch"):
            self.channel.exchange(encode({**self.req,"tenant":"other"}),self.p)

    def test_wrong_endpoint_tenant(self):
        other=Principal("coordinator","other",self.p.scopes)
        with self.assertRaisesRegex(Reject,"wrong_destination"):
            self.channel.exchange(encode({**self.req,"tenant":"other"}),other)

    def test_denied_scope(self):
        p=Principal("coordinator","demo",frozenset({"policy:hr:read"}))
        with self.assertRaisesRegex(Reject,"scope_denied"):
            self.channel.exchange(encode(self.req),p)
        self.assertEqual(self.it.executions,0)

    def test_direct_endpoint_scope(self):
        with self.assertRaisesRegex(Reject,"scope_denied"):
            self.it.receive(encode(self.req),Principal("coordinator","demo",frozenset()),self.budget)

    def test_mismatched_domain_receiver(self):
        with self.assertRaisesRegex(Reject,"scope_denied"):
            self.channel.exchange(encode({**self.req,"receiver":"hr"}),self.p)

    def test_worker_as_initiator(self):
        p=Principal("hr","demo",self.p.scopes)
        with self.assertRaisesRegex(Reject,"sender_forbidden"):
            self.channel.exchange(encode({**self.req,"sender":"hr"}),p)

    def test_duplicate_replay(self):
        raw=encode(self.req)
        first=self.channel.exchange(raw,self.p)
        second=self.channel.exchange(raw,self.p)
        self.assertEqual(first,second)
        self.assertEqual(self.it.executions,1)
        self.assertEqual(self.budget.sent,4)

    def test_replay_conflict(self):
        self.channel.exchange(encode(self.req),self.p)
        with self.assertRaisesRegex(Reject,"replay_conflict"):
            self.channel.exchange(encode({**self.req,"task_id":"changed"}),self.p)
        self.assertEqual(self.it.executions,1)

    def test_verify_correlation(self):
        r=self.channel.exchange(encode(self.req),self.p)
        with self.assertRaisesRegex(Reject,"reply_correlation"):
            verify_reply(self.req,encode({**r,"in_reply_to":"different"}),"it")

    def test_verify_identity(self):
        r=self.channel.exchange(encode(self.req),self.p)
        with self.assertRaisesRegex(Reject,"reply_identity"):
            verify_reply(self.req,encode(r),"hr")

    def test_verify_evidence(self):
        r=self.channel.exchange(encode(self.req),self.p)
        with self.assertRaisesRegex(Reject,"invalid_evidence"):
            verify_reply(self.req,encode({**r,"payload":{"ref":"fake-01"}}),"it")

    def test_budget_preflight(self):
        c=Channel([self.it],Budget(limit=1))
        with self.assertRaisesRegex(Reject,"message_budget"):
            c.exchange(encode(self.req),self.p)
        self.assertEqual(self.it.executions,0)

    def test_deadline(self):
        c=Channel([self.it],Budget(timeout=0))
        with self.assertRaisesRegex(Reject,"deadline"):
            c.exchange(encode(self.req),self.p)

    def test_broadcast(self):
        notice=make_message("coordinator","*","notice",{"revision":42})
        self.assertEqual(self.channel.broadcast(encode(notice),self.p),2)
        self.assertEqual((self.hr.revision,self.it.revision),(42,42))
        self.assertEqual(self.budget.sent,2)

    def test_broadcast_tenant(self):
        other=Endpoint("hr",tenant="other")
        c=Channel([other,self.it],Budget())
        self.assertEqual(c.broadcast(encode(make_message("coordinator","*","notice",{"revision":5})),self.p),1)
        self.assertEqual(other.revision,0)

    def test_broadcast_scope(self):
        p=Principal("coordinator","demo",frozenset())
        with self.assertRaisesRegex(Reject,"scope_denied"):
            self.channel.broadcast(encode(make_message("coordinator","*","notice",{"revision":1})),p)

    def test_broadcast_no_task(self):
        with self.assertRaisesRegex(Reject,"scope_denied"):
            self.channel.broadcast(encode(self.req|{"receiver":"hr"}),self.p)

    def test_broadcast_duplicate_and_order(self):
        n=encode(make_message("coordinator","*","notice",{"revision":42}))
        self.channel.broadcast(n,self.p)
        self.channel.broadcast(n,self.p)
        self.channel.broadcast(encode(make_message("coordinator","*","notice",{"revision":40})),self.p)
        self.assertEqual(self.it.revision,42)

    def test_worker_failure(self):
        self.assertEqual(demo(scenario="unavailable")["state"],"worker_error")

    def test_model_proposal_not_authority(self):
        class Bad:
            def select(self,*args):
                return {"ref":"fake","receiver":"hr"}
        self.assertEqual(demo(provider_factory=Bad)["state"],"worker_error")

    def test_model_exception_redacted(self):
        class Bad:
            def select(self,*args):
                raise RuntimeError("secret API key")
        r=demo(provider_factory=Bad)
        self.assertEqual(r["results"][0]["code"],"model_unavailable")
        self.assertNotIn("secret API key",str(r))

    def test_log_excludes_payload(self):
        r=demo()
        self.assertNotIn("IT-POLICY-01",str(r["trace"]))
        self.assertNotIn("payload",str(r["trace"]))


class ProviderTests(unittest.TestCase):
    def test_parse_bad(self):
        with self.assertRaisesRegex(Reject,"invalid_model_proposal"):
            parse("not json")

    def test_parse_duplicate_key(self):
        with self.assertRaises(Reject):
            parse('{"ref":"fake","ref":"IT-POLICY-01"}')

    def test_gpt_mock(self):
        class Client:
            def __init__(self,**kw):
                assert kw["max_retries"]==0
                self.responses=types.SimpleNamespace(create=self.create)
            def create(self,**kw):
                assert json.loads(kw["input"])["ref"]=="IT-POLICY-01"
                return types.SimpleNamespace(output_text='{"ref":"IT-POLICY-01"}')
        with patch.dict(sys.modules,{"openai":types.SimpleNamespace(OpenAI=Client)}),patch.dict(os.environ,{"OPENAI_MODEL":"mock"}):
            self.assertEqual(GPT().select("it","IT-POLICY-01",1),{"ref":"IT-POLICY-01"})

    def test_claude_mock(self):
        class Client:
            def __init__(self,**kw):
                assert kw["max_retries"]==0
                self.messages=types.SimpleNamespace(create=self.create)
            def create(self,**kw):
                assert json.loads(kw["messages"][0]["content"])["ref"]=="IT-POLICY-01"
                return types.SimpleNamespace(content=[types.SimpleNamespace(type="text",text='{"ref":"IT-POLICY-01"}')])
        with patch.dict(sys.modules,{"anthropic":types.SimpleNamespace(Anthropic=Client)}),patch.dict(os.environ,{"ANTHROPIC_MODEL":"mock"}):
            self.assertEqual(Claude().select("it","IT-POLICY-01",1),{"ref":"IT-POLICY-01"})


if __name__=="__main__":
    unittest.main()
