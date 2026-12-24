"""Small authorized lexical retrieval, exact quote answer validation"""
from dataclasses import dataclass, replace
import re
import json

@dataclass(frozen=True)
class Document:
    tenant: str
    source_id: str
    title: str
    text: str
    version: int
    active: bool = True


DOCS = (
    Document("demo", "vacation-policy", "Vacation carryover unused days",
             "Employees may carry over 5 unused vacation days.", 1),
    Document("demo", "password-policy", "Password reset account help",
             "Employees reset passwords through the approved IT portal.", 1),
    Document("other", "other-vacation", "Vacation carryover unused days",
             "Employees may carry over 50 unused vacation days.", 1),
)

STOP = {"a","an","the","how","many","can","i","my","to","over","of","do"}

def terms(s):
    return set(re.findall(r"[a-z0-9]+",s.lower())) - STOP


def retrieve(question, tenant, docs= DOCS):
    """Tenant and active version filtering BEFORE lexical scoring.
    Demo only: production needs actual authorization and robust retrieval.
    """
    q=terms(question)
    candidates = []
    for d in docs:
        if d.tenant == tenant and d.active:
            overlap = len(q & terms(d.title + " " + d.text))
            if overlap >= 2:
                candidates.append((overlap, d))
    # Abstain if a top score is ambiguous across different sources.
    candidates.sort(key=lambda z: (-z[0], z[1].source_id, -z[1].version))
    if not candidates:
        return None
    top = candidates[0]
    if any(
            score == top[0] and doc.source_id != top[1].source_id for score, doc in
            candidates[1:]
    ):
        return None
    return top[1]



def update_vacation(docs=DOCS):
    # New policy version, old version marked inactive, other tenant untouched.
    old=next(d for d in docs if d.tenant=="demo" and d.source_id=="vacation-policy" and d.active)
    return tuple(replace(d,active=False) if d==old else d for d in docs) + (
        replace(old,text="Employees may carry over 10 unused vacation days.",version=old.version+1),)

def source_ref(doc):
    return f"{doc.source_id}:v{doc.version}"


def scripted_answer(doc):
    if doc is None:
        return {"answer": "Insufficient evidence.", "source": None}
    return {"answer": doc.text, "source": source_ref(doc)}


def validate_answer(raw, doc):
    """Deliberately narrow exact quote contract; not semantic entailment."""
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 4096:
        raise ValueError("invalid response size")

    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("duplicate field")
            result[k] = v
        return result

    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != {"answer", "source"}:
        raise ValueError("invalid response contract")
    if data != scripted_answer(doc):
        raise ValueError("unverified quotation or source")
    return data


def demo():
    q = "How many unused vacation days can I carry over?"
    for c in (DOCS, update_vacation()):
        doc = retrieve(q, "demo", c)
        print(scripted_answer(doc))
    print(
        "Unknown question:",
        scripted_answer(retrieve("coffee machine broken", "demo"))
    )


if "__main__" == __name__:
    demo()