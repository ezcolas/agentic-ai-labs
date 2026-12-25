# InfinWright Day 10 — Agent Memory Explorer

## WHY
Use explicit storage, scoping and lifecycle rather than assuming the LLM remembers. Compare working memory, durable semantic facts and episodic records. Procedural rules remain application-owned.

## DESIGN
- memory.py: SQLite tables for session-scoped working messages, user-scoped confirmed preferences, and ordered task-outcome episodes; tenant/user scoping, bounded buffer, expiry, deletion and explicit approval checks.
- demo.py: synthetic two-session example across database close/reopen. Updates and forgets a confirmed preference; demonstrates isolation and deletion.
- provider_compare.py: shared evidence and exact-response validator for optional GPT and Claude inference; offline scripted test double. No model-driven memory writes.
- tests/test_memory.py: temporary database tests with injectable clock.

## DO
Python 3.10+, standard library only offline:
```bash
python3 demo.py
python3 provider_compare.py
python3 -m unittest discover -s tests -v
```
Observe session A buffer, restart and session B (empty working buffer, durable fact and episode survive), denied cross-tenant lookup, preference replacement and scoped deletion. Dates are execution time values in seconds since epoch. The demo uses a temporary database; tests use synthetic data only.

## Optional live comparison
The same synthetic confirmed preference is supplied to each model. Calls may incur charges. Only set real model IDs you can access. Supply keys securely outside code; do not send personal or workplace data.
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-live.txt
export OPENAI_MODEL="your-accessible-model-id"
export ANTHROPIC_MODEL="your-accessible-model-id"
python provider_compare.py --provider openai
python provider_compare.py --provider anthropic
```
Set OPENAI_API_KEY or ANTHROPIC_API_KEY securely. No live integration tests were executed. SDK ranges are not a tested lockfile. The offline provider output is a scripted test double, not inference. Live output is prompt-requested JSON validated externally; rejects unsupported answers.

## CHECK / independent challenge
Implement selective memory retrieval: allowlisted query intent -> relevant preference key -> bounded context. Do not include every stored value by default. Add tests for unrelated intent (no memory returned), language intent (only study_language), no consent/no fact, tenant isolation and expired fact. Keep user correction authoritative and do not store inferred preferences as confirmed facts.
Then explain why the context window, the database, and KV cache are not the same.

## Limitations
Educational local SQLite; no real authentication, encryption, RBAC, concurrency strategy, provider retention verification, backup purging or replicated deletion. Scope must be derived from verified identity by the application; the Scope type itself is not authentication. Confirmation and episode approval flags must be set by trusted application logic and user choices. Values and episodes are untrusted data, not authority. No real semantic embedding search, relevance ranking, model-based extraction, reflection, token counting, or procedural memory updates. Retention caps are demo policy choices (not universal or legal advice). Expired records are filtered until purge; deletion from the local database does not imply deletion from backups, logs, provider storage or recoverable disk data. No external services contacted during offline tests.

References:
- https://docs.langchain.com/oss/python/langgraph/persistence
- https://arxiv.org/abs/2310.08560
- https://arxiv.org/abs/2304.03442
- https://developers.openai.com/api/docs/guides/conversation-state
- https://platform.claude.com/docs/en/build-with-claude/working-with-messages
