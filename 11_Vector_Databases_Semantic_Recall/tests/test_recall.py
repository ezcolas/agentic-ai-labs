import tempfile
import unittest
import numpy as np
from pathlib import Path
from recall import Index,Scope,DEMO,OTHER,TeachingEmbedder,normalized,populate,evaluate
from provider_compare import validate

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"index.sqlite"
        self.now=100
        self.db=Index(self.path,clock=lambda:self.now)
        populate(self.db)

    def tearDown(self):
        self.db.close();self.tmp.cleanup()

    def test_normalization(self):
        np.testing.assert_allclose(normalized([3,4],2),[.6,.8])

    def test_invalid_vectors(self):
        for v in ([0,0],[1],[float("nan"),1]):
            with self.assertRaises(ValueError): normalized(v,2)

    def test_synonym(self):
        self.assertEqual(self.db.search(DEMO,"Forgot login credentials")[0].record_id,"password-policy")
        self.assertEqual(self.db.keyword(DEMO,"Forgot login credentials"),[])

    def test_unknown(self):
        self.assertEqual(self.db.search(DEMO,"astronomy galaxy"),[])

    def test_tenant(self):
        self.assertNotIn("private-policy",[h.record_id for h in self.db.search(DEMO,"credentials")])
        self.assertEqual(self.db.search(OTHER,"credentials")[0].record_id,"private-policy")

    def test_user(self):
        self.assertEqual(self.db.search(Scope("demo","another-user"),"password"),[])

    def test_unverified_write(self):
        with self.assertRaises(PermissionError): self.db.upsert(DEMO,"bad","password")

    def test_expiry(self):
        self.db.upsert(DEMO,"short","password",verified=True,ttl=1)
        self.now+=1
        self.assertNotIn("short",[h.record_id for h in self.db.search(DEMO,"password")])
        self.db.purge_expired()
        self.assertEqual(self.db.db.execute("SELECT COUNT(*) FROM records WHERE record_id='short'").fetchone()[0],0)

    def test_version(self):
        self.db.upsert(DEMO,"password-policy","Password reset portal",version=2,verified=True)
        self.assertEqual(self.db.search(DEMO,"credentials")[0].source,"password-policy:v2")
        with self.assertRaises(ValueError): self.db.upsert(DEMO,"password-policy","Password v1",1,verified=True)

    def test_delete(self):
        self.db.delete(DEMO,"password-policy")
        self.assertEqual(self.db.search(DEMO,"credentials"),[])
        self.assertTrue(self.db.search(OTHER,"credentials"))

    def test_restart(self):
        self.db.close()
        self.db=Index(self.path,clock=lambda:self.now)
        self.assertEqual(self.db.search(DEMO,"credentials")[0].record_id,"password-policy")

    def test_model_mismatch(self):
        class Different(TeachingEmbedder): model_id="different-v2"
        with self.assertRaises(ValueError): Index(self.path,Different())

    def test_top_k(self):
        self.db.upsert(DEMO,"also","credentials",verified=True)
        self.assertEqual(len(self.db.search(DEMO,"credentials",k=1)),1)

    def test_threshold(self):
        self.db.upsert(DEMO,"mixed","password vacation payroll",verified=True)
        self.assertNotIn("mixed",[h.record_id for h in self.db.search(DEMO,"password",min_score=.9)])

    def test_evaluation(self):
        self.assertEqual(evaluate(self.db,self.db.search)["recall_at_k"],1)
        self.assertEqual(evaluate(self.db,self.db.keyword)["recall_at_k"],0)

    def test_grounded_response(self):
        hit=self.db.search(DEMO,"credentials")[0]
        self.assertEqual(validate('{"answer":"Password reset procedure","source":"password-policy:v1"}',hit)["source"],hit.source)
        with self.assertRaises(ValueError): validate('{"answer":"Password reset procedure","source":"other:v1"}',hit)

if __name__=="__main__": unittest.main()
