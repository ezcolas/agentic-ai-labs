import tempfile
import unittest
from pathlib import Path
from memory import Memory,Scope
from provider_compare import validate

class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"memory.sqlite"
        self.now=1000
        self.s=Scope("tenant-a","user-1")
        self.t=Scope("tenant-b","user-1")
        self.u=Scope("tenant-a","user-2")
        self.m=Memory(self.path,clock=lambda:self.now)
    def tearDown(self):
        self.m.close()
        self.tmp.cleanup()
    def test_working_buffer_bound(self):
        for i in range(4):
            self.m.append(self.s,"A","user",str(i),max_messages=2)
        self.assertEqual([x["content"] for x in self.m.recent(self.s,"A")],["2","3"])
    def test_session_isolation(self):
        self.m.append(self.s,"A","user","first")
        self.assertEqual(self.m.recent(self.s,"B"),[])
    def test_end_session(self):
        self.m.append(self.s,"A","user","first")
        self.m.end_session(self.s,"A")
        self.assertEqual(self.m.recent(self.s,"A"),[])
    def test_consent_required(self):
        with self.assertRaises(PermissionError):
            self.m.remember(self.s,"study_language","English")
    def test_key_allowlist(self):
        with self.assertRaises(PermissionError):
            self.m.remember(self.s,"password","secret",confirmed=True)
    def test_update(self):
        self.m.remember(self.s,"study_language","French",confirmed=True)
        self.m.remember(self.s,"study_language","English",confirmed=True)
        self.assertEqual(len(self.m.facts(self.s)),1)
        self.assertEqual(self.m.facts(self.s)[0]["value"],"English")
    def test_provenance(self):
        self.m.remember(self.s,"study_language","French",confirmed=True)
        self.assertEqual(self.m.facts(self.s)[0]["source"],"user_confirmed")
    def test_restart_persistence(self):
        self.m.remember(self.s,"study_language","French",confirmed=True)
        self.m.record_episode(self.s,"lab","completed",approved=True)
        self.m.close()
        self.m=Memory(self.path,clock=lambda:self.now)
        self.assertEqual(self.m.facts(self.s)[0]["value"],"French")
        self.assertEqual(self.m.episodes(self.s)[0]["outcome"],"completed")
    def test_all_scopes(self):
        self.m.remember(self.s,"study_language","French",confirmed=True)
        self.m.record_episode(self.s,"lab","failed",approved=True)
        self.m.append(self.s,"A","user","hello")
        for other in (self.t,self.u):
            self.assertEqual(self.m.snapshot(other,"A"),{"working":[],"semantic_facts":[],"episodes":[]})
    def test_episode_approval(self):
        with self.assertRaises(PermissionError):
            self.m.record_episode(self.s,"lab","completed")
    def test_episode_order(self):
        self.m.record_episode(self.s,"lab1","failed",approved=True)
        self.now+=1
        self.m.record_episode(self.s,"lab2","completed",approved=True)
        self.assertEqual(self.m.episodes(self.s,limit=1)[0]["task"],"lab2")
    def test_expire_and_purge(self):
        self.m.remember(self.s,"study_language","French",confirmed=True,ttl=10)
        self.m.record_episode(self.s,"lab","completed",approved=True,ttl=10)
        self.m.append(self.s,"A","user","hello",ttl=10)
        self.now+=10
        self.assertEqual(self.m.snapshot(self.s,"A"),{"working":[],"semantic_facts":[],"episodes":[]})
        self.m.purge_expired()
        for table in ("facts","working","episodes"):
            self.assertEqual(self.m.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],0)
    def test_forget(self):
        self.m.remember(self.s,"study_language","French",confirmed=True)
        self.m.forget(self.s,"study_language")
        self.assertEqual(self.m.facts(self.s),[])
    def test_delete_user_preserves_other_scope(self):
        for s in (self.s,self.t):
            self.m.remember(s,"study_language","English",confirmed=True)
            self.m.record_episode(s,"lab","completed",approved=True)
            self.m.append(s,"A","user","hello")
        self.m.delete_user(self.s)
        self.assertEqual(self.m.snapshot(self.s,"A"),{"working":[],"semantic_facts":[],"episodes":[]})
        self.assertTrue(self.m.facts(self.t))
        self.assertTrue(self.m.episodes(self.t))
        self.assertTrue(self.m.recent(self.t,"A"))
    def test_reject_privileged_role(self):
        with self.assertRaises(ValueError): self.m.append(self.s,"A","system","arbitrary")
    def test_memory_answer_validation(self):
        rec={"value":"French","source":"user_confirmed"}
        self.assertEqual(validate('{"value":"French","source":"user_confirmed"}',rec),rec)
        with self.assertRaises(ValueError): validate('{"value":"English","source":"user_confirmed"}',rec)
    def test_duplicate_reply(self):
        with self.assertRaises(ValueError):
            validate('{"value":"x","value":"y","source":"user_confirmed"}',{"value":"y","source":"user_confirmed"})

if __name__=="__main__": unittest.main()
