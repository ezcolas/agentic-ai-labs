import tempfile
import unittest
from pathlib import Path
from memory import Memory,Scope
from recall import Index
from agent import Agent,seed,offline

class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name)
        self.mpath=root/"memory.sqlite";self.ipath=root/"index.sqlite"
        self.now=100
        self.m=Memory(self.mpath,clock=lambda:self.now)
        self.i=Index(self.ipath,clock=lambda:self.now)
        self.s=Scope("demo","user");seed(self.i,self.s)
        self.a=Agent(self.m,self.i)
    def tearDown(self):
        self.m.close();self.i.close();self.tmp.cleanup()
    def ask(self,q,**kwargs):
        return self.a.ask(self.s,"A",q,**kwargs)
    def test_stateless_no_followup(self):
        self.ask("password",mode="none",retain_working=True)
        self.assertEqual(self.ask("What about that?",mode="none").status,"clarify")
        self.assertEqual(self.m.recent(self.s,"A"),[])
    def test_working_followup(self):
        self.ask("How to reset password?",mode="working",retain_working=True)
        result=self.ask("What about that?",mode="working")
        self.assertEqual(result.source,"password-policy:v1")
        self.assertIn("working_context_used",result.trace)
    def test_mode_does_not_use_cross_session_history(self):
        self.ask("password",retain_working=True)
        self.assertEqual(self.a.ask(self.s,"B","What about that?").status,"clarify")
    def test_no_working_retention_without_approval(self):
        self.ask("password")
        self.assertEqual(self.m.recent(self.s,"A"),[])
    def test_reject_unconfirmed_preference(self):
        with self.assertRaises(PermissionError):
            self.a.remember_language(self.s,"French")
    def test_persistent_preference_restart(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        self.m.close();self.i.close()
        self.m=Memory(self.mpath,clock=lambda:self.now)
        self.i=Index(self.ipath,clock=lambda:self.now)
        self.a=Agent(self.m,self.i)
        self.assertEqual(self.a.ask(self.s,"B","study language preference").answer,"French")
    def test_working_mode_does_not_recall_fact(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        self.assertEqual(self.ask("study language preference",mode="working").status,"clarify")
    def test_correction_and_forget(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        self.a.remember_language(self.s,"English",confirmed=True)
        self.assertEqual(self.ask("study language preference").answer,"English")
        self.a.forget_language(self.s)
        self.assertEqual(self.ask("study language preference").status,"clarify")
    def test_dont_copy_preference_into_assistant_buffer(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        self.ask("study language preference",retain_working=True)
        self.assertNotIn("French",str(self.m.recent(self.s,"A")))
    def test_episodes_approved_and_selective(self):
        self.ask("password")
        self.assertEqual(self.m.episodes(self.s),[])
        self.ask("vacation",record_episode=True)
        result=self.ask("What did we do last?")
        self.assertEqual(result.answer,"policy_lookup:vacation-policy:v1: completed")
    def test_failed_model_does_not_log_episode(self):
        self.a=Agent(self.m,self.i,lambda *_: "not JSON")
        r=self.ask("password",record_episode=True,retain_working=True)
        self.assertEqual(r.status,"rejected")
        self.assertEqual(self.m.episodes(self.s),[])
        self.assertEqual(self.m.recent(self.s,"A"),[])
    def test_reject_wrong_source(self):
        self.a=Agent(self.m,self.i,lambda *_:'{"answer":"Demo policy: use the approved password reset portal.","source":"wrong"}')
        self.assertEqual(self.ask("password").status,"rejected")
    def test_budget(self):
        self.i.upsert(self.s,"password-policy","password "+("x"*400),2,verified=True)
        self.a=Agent(self.m,self.i,max_context_bytes=256)
        self.assertEqual(self.ask("password").status,"budget_exceeded")
    def test_isolated_tenant(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        t=Scope("other","user")
        self.assertEqual(self.a.ask(t,"A","study language preference").status,"clarify")
        self.assertEqual(self.a.ask(t,"A","password").status,"clarify")
    def test_expired_fact_and_policy(self):
        self.m.remember(self.s,"study_language","French",confirmed=True,ttl=1)
        self.i.upsert(self.s,"password-policy","password reset",2,verified=True,ttl=1)
        self.now+=1
        self.assertEqual(self.ask("study language preference").status,"clarify")
        self.assertEqual(self.ask("password").status,"clarify")
    def test_only_relevant_evidence_in_prompt(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        def check(system,payload):
            self.assertNotIn("French",payload)
            return offline(system,payload)
        self.a=Agent(self.m,self.i,check)
        self.assertEqual(self.ask("password").status,"completed")
    def test_unknown_query_no_implicit_fact_disclosure(self):
        self.a.remember_language(self.s,"French",confirmed=True)
        self.assertEqual(self.ask("Hi there").status,"clarify")
    def test_no_unsafe_role_or_memory_write_implicit(self):
        self.ask("Remember that my favorite language is French")
        self.assertEqual(self.m.facts(self.s),[])

if __name__=="__main__": unittest.main()
