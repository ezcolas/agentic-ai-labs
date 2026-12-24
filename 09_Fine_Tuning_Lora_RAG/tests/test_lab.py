import unittest
import json
import numpy as np
from adaptation import experiment,fit_lora,probabilities
from retrieval import (DOCS, Document, retrieve, update_vacation,
                       scripted_answer, validate_answer)

Q="How many unused vacation days can I carry over?"
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=experiment()
    def test_softmax(self):
        p=probabilities(np.array([[1000.,1001.,1002.]]))
        np.testing.assert_allclose(p.sum(axis=1),1.)
    def test_full_updates(self):
        self.assertFalse(np.allclose(self.r.base,self.r.full))
    def test_lora_rank(self):
        self.assertLessEqual(np.linalg.matrix_rank(self.r.adapted-self.r.base,tol=1e-9),1)
    def test_frozen_base(self):
        base=np.zeros((3,2))
        fit_lora(base,np.eye(3),np.array([0,1,0]),steps=3)
        np.testing.assert_array_equal(base,np.zeros((3,2)))
    def test_parameter_count(self):
        self.assertEqual(self.r.counts["full"],128)
        self.assertEqual(self.r.counts["lora"],36)
    def test_heldout_improves_in_constructed_experiment(self):
        self.assertGreater(self.r.scores["full"],self.r.scores["base"])
        self.assertGreater(self.r.scores["lora"],self.r.scores["base"])
    def test_retrieval(self):
        self.assertIn("5 unused",retrieve(Q,"demo").text)
    def test_update(self):
        updated=retrieve(Q,"demo",update_vacation())
        self.assertEqual(updated.version,2)
        self.assertIn("10 unused",updated.text)
    def test_tenant(self):
        self.assertEqual(retrieve(Q,"other").source_id,"other-vacation")
        self.assertNotIn("50 unused",retrieve(Q,"demo").text)
    def test_no_evidence(self):
        self.assertIsNone(retrieve("coffee machine broken","demo"))
        self.assertEqual(scripted_answer(None)["source"],None)
    def test_ambiguous(self):
        doc=Document("demo","another","Vacation carryover unused days",
                     "Employees may carry over 5 unused vacation days.",1)
        self.assertIsNone(retrieve(Q,"demo",DOCS+(doc,)))
    def test_validate_quote(self):
        doc=retrieve(Q,"demo",update_vacation())
        self.assertEqual(validate_answer(json.dumps(scripted_answer(doc)),doc)["source"],"vacation-policy:v2")
    def test_reject_stale(self):
        doc=retrieve(Q,"demo",update_vacation())
        with self.assertRaises(ValueError):
            validate_answer(json.dumps(scripted_answer(retrieve(Q,"demo"))),doc)
    def test_reject_wrong_source(self):
        doc=retrieve(Q,"demo")
        answer=scripted_answer(doc)
        answer["source"]="other-vacation:v1"
        with self.assertRaises(ValueError): validate_answer(json.dumps(answer),doc)
    def test_reject_duplicate(self):
        doc=retrieve(Q,"demo")
        with self.assertRaises(ValueError): validate_answer('{"answer":"x","answer":"y","source":"z"}',doc)

if __name__=="__main__":
    unittest.main()
