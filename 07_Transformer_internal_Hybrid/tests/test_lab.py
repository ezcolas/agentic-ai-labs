import unittest
import numpy as np
from transformer import encode,decode,attention,cosine,softmax,TinyDecoder
from provider_compare import offline

class LabTests(unittest.TestCase):
    def test_multilingual_roundtrip(self):
        for text in ["Hello","Bonjou! Mwen renmen teknoloji.","Bonjour, café","¡Hola!"]:
            self.assertEqual(decode(encode(text)),text)
    def test_softmax(self):
        p=softmax(np.array([1000.,1001.,1002.]))
        self.assertAlmostEqual(p.sum(),1)
        self.assertTrue(np.isfinite(p).all())
    def test_attention_mask(self):
        x=np.ones((2,4,2))
        _,w=attention(x,x,x)
        np.testing.assert_allclose(w.sum(-1),1)
        np.testing.assert_allclose(np.triu(w,k=1),0)
    def test_similarity(self):
        self.assertAlmostEqual(cosine([1,0],[1,0]),1)
        self.assertAlmostEqual(cosine([1,0],[0,1]),0)
        with self.assertRaises(ValueError):
            cosine([0,0],[1,0])
    def test_decoder_shapes(self):
        model=TinyDecoder()
        logits,w=model.forward(encode("AI"))
        self.assertEqual(logits.shape,(2,256))
        self.assertEqual(w.shape,(4,2,2))
    def test_causal_prefix_invariance(self):
        m=TinyDecoder()
        a,_=m.forward(encode("AI"))
        b,_=m.forward(encode("AI tools"))
        np.testing.assert_allclose(a,b[:2],atol=1e-12)
    def test_context_limit(self):
        m=TinyDecoder(capacity=4)
        with self.assertRaises(ValueError):
            m.forward(encode("hello"))
        with self.assertRaises(ValueError):
            m.generate(encode("AI"),3)
    def test_greedy_generation(self):
        m=TinyDecoder()
        ids=encode("AI")
        out=m.generate(ids,3)
        self.assertEqual(out[:len(ids)],ids)
        self.assertEqual(len(out),len(ids)+3)
        self.assertTrue(all(0<=i<256 for i in out))
    def test_offline_is_labeled(self):
        r=offline()
        self.assertEqual(r.provider,"scripted-tests-double")
        self.assertIsNone(r.input_tokens)

if __name__ == "__main__":
    unittest.main()
