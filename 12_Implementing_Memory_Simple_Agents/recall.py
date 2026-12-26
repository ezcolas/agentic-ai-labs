"""SQLite-backed exact cosine search. Educational—not a production ANN database."""

from dataclasses import dataclass
import json
import re
import sqlite3
import time
import numpy as np

GROUPS=(
    {"password","credentials","credential","login","authentication","reset"},
    {"vacation","holiday","pto","leave","carryover"},
    {"laptop","notebook","computer","hardware","device"},
    {"benefits","insurance","healthcare","coverage","medical"},
    {"payroll","salary","paycheck","wages"},
)
STOP={"a","an","the","i","my","can","how","do","to","for","is","what","me","please","help","with"}

def tokens(text):
    return set(re.findall(r"[a-z0-9]+",text.lower()))-STOP

class TeachingEmbedder:
    """Hand-authored synonym features: NOT a pretrained semantic embedding model."""
    model_id="teaching-concepts-v1"
    dimension=len(GROUPS)

    def encode(self,text,*,query=False):
        t=tokens(text)
        return np.array([float(len(t & g)) for g in GROUPS],dtype=float)

class LocalEmbedder:
    """Optional trained sentence-transformer. May download model weights."""
    def __init__(self,model_name,revision):
        from sentence_transformers import SentenceTransformer
        self.model=SentenceTransformer(model_name,revision=revision,trust_remote_code=False)
        self.model_id=f"sentence-transformers:{model_name}@{revision}"
        self.dimension=self.model.get_sentence_embedding_dimension()

    def encode(self,text,*,query=False):
        fn=self.model.encode_query if query else self.model.encode_document
        return np.asarray(fn(text,normalize_embeddings=True),dtype=float)

def normalized(vector,dimension):
    x=np.asarray(vector,dtype=float)
    if x.shape!=(dimension,) or not np.isfinite(x).all():
        raise ValueError("invalid vector shape or numeric values")
    norm=np.linalg.norm(x)
    if not np.isfinite(norm) or norm==0:
        raise ValueError("zero or invalid vector norm")
    return x/norm

@dataclass(frozen=True)
class Scope:
    tenant:str
    user:str
    def __post_init__(self):
        if not self.tenant or not self.user:
            raise ValueError("scope required")

@dataclass(frozen=True)
class Hit:
    record_id:str
    text:str
    version:int
    score:float
    @property
    def source(self):
        return f"{self.record_id}:v{self.version}"

class Index:
    def __init__(self,path,embedder=None,clock=time.time):
        self.embedder=embedder or TeachingEmbedder()
        self.clock=clock
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS metadata (
           singleton INTEGER PRIMARY KEY CHECK(singleton=1),
           model_id TEXT NOT NULL, dimension INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS records (
           tenant TEXT NOT NULL, user TEXT NOT NULL, record_id TEXT NOT NULL,
           version INTEGER NOT NULL, content TEXT NOT NULL, vector TEXT NOT NULL,
           expires REAL NOT NULL, PRIMARY KEY(tenant,user,record_id));
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES(1,?,?)",
              (self.embedder.model_id,self.embedder.dimension))
            row=self.db.execute("SELECT model_id,dimension FROM metadata").fetchone()
        if tuple(row)!=(self.embedder.model_id,self.embedder.dimension):
            self.db.close()
            raise ValueError("embedding space mismatch; rebuild a separate index")

    def close(self): self.db.close()

    def upsert(self,scope,record_id,
        text,version=1,*,verified=False,ttl=86400):
        if verified is not True: raise PermissionError("verified source required")
        if (not isinstance(record_id,str) or not record_id.strip() or len(record_id)>128
            or ":" in record_id or not isinstance(text,str) or not text.strip()
            or len(text.encode("utf-8"))>8192 or not isinstance(version,int) or isinstance(version,bool) or version<1
            or not np.isfinite(ttl) or not 0<ttl<=90*86400):
            raise ValueError("invalid record")
        v=normalized(self.embedder.encode(text),self.embedder.dimension)
        with self.db:
            # Use a guarded upsert to disallow stale/equal versions atomically.
            cur=self.db.execute("""INSERT INTO records VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(tenant,user,record_id) DO UPDATE SET version=excluded.version,
                content=excluded.content,vector=excluded.vector,expires=excluded.expires
                WHERE excluded.version > records.version""",
                (scope.tenant,scope.user,record_id,version,text,json.dumps(v.tolist()),self.clock()+ttl))
            if cur.rowcount!=1: raise ValueError("version must increase")

    def candidates(self,scope):
        # Exact scope and active retention filtering before similarity ranking.
        return self.db.execute(
            "SELECT record_id,content,version,vector FROM records WHERE tenant=? AND user=? AND expires>?",
            (scope.tenant,scope.user,self.clock())).fetchall()

    def search(self,scope,query,k=3,min_score=.4):
        if not 1<=k<=100 or not -1<=min_score<=1: raise ValueError("invalid search settings")
        try: q=normalized(self.embedder.encode(query,query=True),self.embedder.dimension)
        except ValueError:
            # Unknown teaching vocabulary or invalid embedding fails closed.
            return []
        hits=[]
        for r in self.candidates(scope):
            v=normalized(json.loads(r["vector"]),self.embedder.dimension)
            score=float(np.clip(q@v,-1,1))
            if score>=min_score:
                hits.append(Hit(r["record_id"],r["content"],r["version"],score))
        return sorted(hits,key=lambda x:(-x.score,x.record_id))[:k]

    def keyword(self,scope,query,k=3):
        if not 1<=k<=100: raise ValueError("invalid k")
        q=tokens(query)
        hits=[Hit(r["record_id"],r["content"],r["version"],float(len(q & tokens(r["content"]))))
              for r in self.candidates(scope)]
        return sorted([h for h in hits if h.score>0],key=lambda h:(-h.score,h.record_id))[:k]

    def delete(self,scope,record_id):
        with self.db:
            self.db.execute("DELETE FROM records WHERE tenant=? AND user=? AND record_id=?",
                (scope.tenant,scope.user,record_id))

    def purge_expired(self):
        with self.db: self.db.execute("DELETE FROM records WHERE expires<=?",(self.clock(),))

DEMO=Scope("demo","employee")
OTHER=Scope("other-tenant","employee")
DOCS={
    "password-policy":"Password reset procedure",
    "pto-policy":"Vacation carryover policy",
    "hardware-policy":"Laptop hardware replacement",
    "benefits-policy":"Medical insurance coverage",
    "payroll-policy":"Salary paycheck schedule",
}
# Curated examples deliberately chosen to exercise the hand-authored synonyms.
CASES=(
    ("Forgot login credentials","password-policy"),
    ("Holiday leave balance","pto-policy"),
    ("Notebook device broken","hardware-policy"),
    ("Healthcare benefits options","benefits-policy"),
    ("Payroll wages timing","payroll-policy"),
)

def populate(index):
    for record,text in DOCS.items():
        index.upsert(DEMO,record,text,verified=True)
    index.upsert(OTHER,"private-policy","Login credentials private other tenant",verified=True)

def evaluate(index,method,k=3):
    # Single relevant target per query: recall@k equals hit-rate@k.
    rr=[]
    for question,expected in CASES:
        hits=method(DEMO,question,k=k)
        ranks=[i for i,h in enumerate(hits,1) if h.record_id==expected]
        rr.append(1/ranks[0] if ranks else 0.)
    return {"recall_at_k":sum(v>0 for v in rr)/len(rr),"mrr_at_k":sum(rr)/len(rr)}

def demo():
    import argparse,tempfile
    from pathlib import Path
    p=argparse.ArgumentParser()
    p.add_argument("--local-model",default=None)
    p.add_argument("--revision",default=None)
    args=p.parse_args()
    if args.local_model and not args.revision: p.error("set --revision to a reviewed model commit")
    embedder=LocalEmbedder(args.local_model,args.revision) if args.local_model else TeachingEmbedder()
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"index.sqlite"
        index=Index(path,embedder)
        populate(index)
        for q,expected in CASES:
            print(q,[(h.source,round(h.score,3)) for h in index.search(DEMO,q)])
        print("Exact vector:",evaluate(index,index.search))
        print("Keyword:",evaluate(index,index.keyword))
        index.close()
        index=Index(path,embedder)
        print("Reloaded:",[h.source for h in index.search(DEMO,"Forgot login credentials")])
        index.upsert(DEMO,"password-policy","Password reset portal procedure",version=2,verified=True)
        print("Updated:",[h.source for h in index.search(DEMO,"Forgot login credentials")])
        index.delete(DEMO,"password-policy")
        print("After delete:",[h.source for h in index.search(DEMO,"Forgot login credentials")])
        index.close()

if __name__=="__main__":
    demo()
