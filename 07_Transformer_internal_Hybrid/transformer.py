"""Educational NumPy decoder: byte tokens, attention, transformer block, logits.
Untrained weights: this is not a useful natural-language model.
"""
import numpy as np

def encode(text: str) -> list[int]:
    return list(text.encode("utf-8"))

def decode(ids: list[int]) -> str:
    return bytes(ids).decode("utf-8", errors="strict")

def softmax(x, axis=-1):
    e = np.exp(x - np.max(x, axis=axis, keepdims=True))
    return e / e.sum(axis=axis, keepdims=True)

def cosine(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator == 0:
        raise ValueError("cosine undefined for zero vector")
    return float(a @ b / denominator)

def attention(q, k, v, causal=True):
    """Inputs (heads, sequence, head_dim); returns mixed values and weights."""
    scores = q @ k.swapaxes(-1, -2) / np.sqrt(q.shape[-1])
    if causal:
        if q.shape[-2] != k.shape[-2]:
            raise ValueError("this teaching implementation requires equal sequence lengths")
        mask = np.triu(np.ones(scores.shape[-2:], dtype=bool), k=1)
        scores = np.where(mask, -np.inf, scores)
    weights = softmax(scores)
    return weights @ v, weights

def norm(x):
    return (x - x.mean(-1, keepdims=True)) / np.sqrt(x.var(-1, keepdims=True) + 1e-5)

class TinyDecoder:
    """Single pre-norm decoder block; fixed seed and random weights."""
    def __init__(self, d=16, heads=4, capacity=128, seed=7):
        if d <= 0 or heads <= 0 or d % heads or capacity <= 0:
            raise ValueError("invalid model dimensions")
        self.d, self.heads, self.capacity = d, heads, capacity
        rng = np.random.default_rng(seed)
        def weight(a, b):
            return rng.normal(0, 1 / np.sqrt(a), size=(a, b))
        self.tokens = weight(256, d)
        self.positions = weight(capacity, d)
        self.wq, self.wk, self.wv, self.wo = [weight(d, d) for _ in range(4)]
        self.w1, self.w2 = weight(d, 4*d), weight(4*d, d)
        self.lm_head = weight(d, 256)

    def forward(self, ids):
        ids = np.asarray(ids)
        if ids.ndim != 1 or not 0 < ids.size <= self.capacity:
            raise ValueError("empty sequence or context capacity exceeded")
        if not np.issubdtype(ids.dtype, np.integer) or np.any((ids < 0) | (ids >= 256)):
            raise ValueError("token IDs must be integer bytes")
        n = len(ids)
        x = self.tokens[ids] + self.positions[:n]
        z = norm(x)
        def split(a):
            return a.reshape(n, self.heads, self.d // self.heads).transpose(1, 0, 2)
        mixed, weights = attention(split(z @ self.wq), split(z @ self.wk), split(z @ self.wv))
        x = x + mixed.transpose(1, 0, 2).reshape(n, self.d) @ self.wo
        x = x + np.maximum(norm(x) @ self.w1, 0) @ self.w2
        return norm(x) @ self.lm_head, weights

    def generate(self, ids, steps=3):
        """Greedy decoding for demonstration; returns IDs, not decoded prose."""
        ids = list(ids)
        if steps < 0 or len(ids) + steps > self.capacity or not ids:
            raise ValueError("invalid generation budget")
        for _ in range(steps):
            logits, _ = self.forward(ids)
            ids.append(int(np.argmax(logits[-1])))
        return ids

def demo():
    for text in ["InfinWright builds AI.", "InfinWright construit des IA.", "InfinWright ap konstwi IA.", "InfinWright crea IA."]:
        print(f"{text!r}: {len(encode(text))} byte tokens; first IDs={encode(text)[:8]}")
    # Hand-authored vectors, not outputs from an embedding model.
    q = [1.0, 0.0, 0.0]
    docs = {"vacation policy":[0.9,0.1,0.0], "password reset":[0.0,1.0,0.1], "benefits":[0.4,0.0,0.9]}
    print("Toy retrieval:", sorted(((name, round(cosine(q, vec), 3)) for name,vec in docs.items()), key=lambda x: -x[1]))
    model = TinyDecoder()
    ids = encode("AI")
    logits, weights = model.forward(ids)
    print("Attention shape:", weights.shape, "logits shape:", logits.shape)
    print("Head 0 weights:\n", weights[0].round(3))
    print("Probability sum:", softmax(logits[-1]).sum())
    print("Greedy IDs (untrained, not coherent text):", model.generate(ids, 3))

if __name__ == "__main__":
    demo()
