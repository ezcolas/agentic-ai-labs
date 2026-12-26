# InfinWright Day 11 — Vector Databases for Semantic Recall

## WHY
Build and measure exact cosine retrieval with authorized, versioned, persistent memory. Distinguish embeddings, vector indexes, storage, search relevance, and evidence validation.

## DESIGN
- recall.py: SQLite storage with normalized vectors; exact NumPy cosine ranking after tenant/user and expiration filtering; atomic monotonic versions, deletion, persistence, embedding-space identity and top-k/threshold. TeachingEmbedder uses hand-authored concept groups: it is NOT a trained embedding model. Keyword baseline counts overlap. The five evaluation queries were deliberately curated to use synonyms without literal overlap, so scores are a teaching demonstration, not a fair benchmark.
- Optional LocalEmbedder uses sentence-transformers encode_query/encode_document on a chosen model/revision. Downloading weights and model-specific requirements are the user's responsibility. Review licensing, and use synthetic data only.
- faiss_compare.py: optional FAISS IndexFlatIP exact search, built from already-authorized synthetic candidates. No HNSW or approximate index; not suitable to build per production query.
- provider_compare.py: same retrieved evidence for GPT Responses and Claude Messages, exact quote + source validation. Offline mode is a scripted test double, not a model.
- tests/test_recall.py: offline mathematical, retrieval, persistence, lifecycle and authorization-scope tests.

## DO
Python 3.10+, Mac/Linux. From the extracted folder:
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python recall.py
python provider_compare.py
python -m unittest discover -s tests -v
```
Expected: synthetic vector recall@3 and MRR@3 1.0; keyword 0.0; updated version 2 retrieved, deleted record absent. These scores reflect the intentionally favorable test design.

### Optional actual FAISS
```bash
python -m pip install -r requirements-faiss.txt
python faiss_compare.py
```
Use supported builds for your OS/Python. Not executed in the reference environment.

### Optional trained local embedding model
```bash
python -m pip install -r requirements-local.txt
python recall.py --local-model sentence-transformers/all-MiniLM-L6-v2 --revision YOUR_REVIEWED_COMMIT
```
Replace YOUR_REVIEWED_COMMIT with a verified model revision. Review license, model card and download size. The optional model was not downloaded/tested here. Its scores need not match the curated teaching model; tune thresholds on validation data. That example model is not assumed appropriate for all languages.

### Optional live provider experiments
Use only synthetic data. Configure real accessible OPENAI_MODEL and ANTHROPIC_MODEL and keys securely outside source code. Calls may incur charges. No native provider embedding is required; both use the same retrieval space.
```bash
python -m pip install -r requirements-live.txt
python provider_compare.py --provider openai
python provider_compare.py --provider anthropic
```
These paths have not been executed with live credentials. Dependency ranges are not a verified lockfile. Output JSON is prompted and validated locally, not constrained by native schemas.

## CHECK and independent exercise
1. Explain cosine normalization and dimension validation.
2. Add mixed-keyword and exact error-code queries to the test set. Compare vector and keyword on a new, representative validation set; reserve held-out tests. Do not claim the five curated cases generalize.
3. Implement reciprocal rank fusion: RRF score=sum(1/(60+rank)) across ranked lists, using 1-based ranks. Fuse only authorized candidate sets. Test duplicate IDs, exact code query, query with no matches, and relevance.
4. Add metadata for source and ingestion generation; discuss how to migrate to new embedding model with separate index and controlled cutover.
5. Optional benchmark FAISS exact against NumPy; ANN/HNSW comparison is a separate follow-up.

## Limitations
Real numerical exact vector search but untrained, hand-authored feature extractor in offline mode. SQLite is not a specialized vector database. No real auth integration, cryptography, backup deletion, ANN or live index migration. Scope identity and verified flag are trusted application inputs, not authentication. Post-deletion version tombstones are not retained; production needs durable source generations/tombstones to prevent stale reinsertion. Expiry filters records until purge, not physical secure erasure. Exact quote validation is narrow and does not prove semantic relevance or factual correctness. Optional FAISS, trained embedding and live APIs not run.
