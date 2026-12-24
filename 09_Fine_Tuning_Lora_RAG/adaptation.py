"""Actual gradient updates on a synthetic linear classifier, NOT an LLM."""

from dataclasses import dataclass
import numpy as np

@dataclass(frozen=True)
class Result:
    base: np.ndarray
    full: np.ndarray
    adapted: np.ndarray
    a: np.ndarray
    b: np.ndarray
    scores: dict
    counts: dict


def probabilities(logits):
    shifted = logits - logits.max(axis=1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=1, keepdims=True)


def loss_grad(x, y, w):
    p = probabilities(x @ w)
    loss = -np.log(np.maximum(p[np.arange(len(y)), y], 1e-15)).mean()
    p[np.arange(len(y)), y] -= 1
    return float(loss), x.T @ p / len(y)


def fit_full(initial, x, y, steps=500, lr=.3):
    w = initial.copy()
    for _ in range(steps):
        _, g = loss_grad(x, y, w)
        w -= lr * g
    return w


def fit_lora(base, x, y, rank=1, alpha=1, steps=500, lr=.15, seed=9):
    """Row-vector convention: effective W = W0 + alpha/r * A @ B."""
    d, c = base.shape
    if not 1 <= rank <= min(d, c) or alpha <= 0:
        raise ValueError("invalid rank or alpha")
    rng = np.random.default_rng(seed)
    a = rng.normal(0, .05, (d, rank))
    b = np.zeros((rank, c))
    scale = alpha / rank
    for _ in range(steps):
        _, g = loss_grad(x, y, base + scale * a @ b)
        ga = scale * g @ b.T
        gb = scale * a.T @ g
        a -= lr * ga
        b -= lr * gb
    return a, b, base + scale * a @ b


def accuracy(w, x, y):
    return float(np.mean(np.argmax(x @ w, axis=1) == y))


def experiment(seed = 7, rank = 1):
    rng = np.random.default_rng(seed)
    d, c = 32, 4
    teacher = rng.normal(0, .3, (d, c))
    xpre = rng.normal(size=(1600, d))
    ypre = np.argmax(xpre @ teacher, axis=1)
    base = fit_full(np.zeros((d, c)), xpre, ypre, steps=500, lr=.3)
    # A synthetic task shift deliberately designed to be rank one.
    # This illustrates favorable conditions for LoRA, not a neutral benchmark.
    delta = rng.normal(size=(d, 1)) @ np.array([[.9, -.9, .5, -.5]])
    target = base + delta
    xa = rng.normal(size=(600, d))
    ya = np.argmax(xa @ target, axis=1)
    xt = rng.normal(size=(800, d))
    yt = np.argmax(xt @ target, axis=1)
    full = fit_full(base, xa, ya, steps=500, lr=.3)
    a, b, adapted = fit_lora(base, xa, ya, rank=rank, alpha=float(rank))
    scores = {name: accuracy(w, xt, yt) for name, w in
        [('base', base), ('full', full), ('lora', adapted)]}
    counts = {'base_frozen': 0, 'full': base.size, 'lora': a.size + b.size}
    return Result(base, full, adapted, a, b, scores, counts)


if __name__=="__main__":
    result=experiment()
    print("Held-out accuracy on 800 synthetic examples (not LLM benchmark)")
    for k,v in result.scores.items():
        print(f"{k:5s}: {v:.2%}")
    print("trainable parameters:",result.counts)
    print("effective update rank:", np.linalg.matrix_rank(result.adapted-result.base,tol=1e-9))