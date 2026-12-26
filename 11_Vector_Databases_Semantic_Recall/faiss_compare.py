"""Optional native exact FAISS comparison. Install faiss-cpu separately.
SQL authorization filter is applied before building the tiny demo index.
Do not build a fresh global index per request in production.
"""
import numpy as np
from recall import Index,DEMO,populate,normalized
import json

def main():
    import faiss

    db=Index(":memory:")
    populate(db)
    rows=db.candidates(DEMO)
    vectors=np.array([json.loads(r["vector"]) for r in rows],dtype=np.float32)
    index=faiss.IndexFlatIP(db.embedder.dimension)
    index.add(vectors)
    q=np.array([normalized(db.embedder.encode("Forgot login credentials",query=True),
                           db.embedder.dimension)],dtype=np.float32)
    scores,ids=index.search(q,min(3,len(rows)))
    result=[(rows[i]["record_id"],float(s)) for i,s in zip(ids[0],scores[0]) if i>=0 and s>=.4]
    print("FAISS:",result)
    print("Reference:",[(h.record_id,h.score) for h in db.search(DEMO,"Forgot login credentials")])
    db.close()

if __name__=="__main__":
    main()
