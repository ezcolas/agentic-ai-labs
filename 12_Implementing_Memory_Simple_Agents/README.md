# InfinWright Day 12 — Integrated Stateful Agent
Standalone lab; builds on Day 10 Memory and Day 11 Recall. Copies earlier educational implementations unchanged; no production repos modified.

## WHY
Demonstrate how a bounded conversation buffer, confirmed durable facts, scoped vector retrieval and approved task episodes affect the same controller.

## DESIGN
- memory.py: SQLite working/semantic/episodic storage, scoped by authenticated-caller-supplied tenant/user, with TTLs and explicit consent/approval flags.
- recall.py: SQLite plus exact NumPy cosine ranking; hand-authored concept features (NOT a trained embedding model), active version and scope checks. Optional local embedding class from Day 11 is included but the integrated demo does not invoke it.
- agent.py: deterministic intent router, selected working-memory follow-up resolution, relevant preference/episode lookup or policy lookup, context-byte budget, provider abstraction and exact quote/source validation. Model cannot propose or execute writes; separate explicit remember/forget methods control preferences. Policy lookup is a read-only application action. No general-purpose natural-language intent system or autonomous planning loop.
- tests/test_agent.py: 18 offline integration tests using temporary DBs and fake clocks.

Memory modes: none = no personal memory reads/writes (policy retrieval still available); working = optional session retention + follow-up; full = working plus scoped confirmed preference and episodic recall. All modes can use authorized policy retrieval. Working buffer retention and episode logging require explicit flags. No implicit promotion of conversation or generated content to confirmed fact.
The scripted backend copies expected evidence. Live adapters use the exact same evidence and local validator; the provider is a constrained renderer, not the control authority.

## DO
Python 3.10+, from extracted directory:
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python agent.py
python -m unittest discover -s tests -v
```
The demo uses synthetic policies and preferences and two databases under a temporary directory. Expected:
- no-memory follow-up clarifies;
- working-mode follow-up correctly resolves prior policy topic;
- full-mode language preference and completed episode survive close/reopen;
- new session does not inherit prior working buffer;
- confirmed preference deletion removes it from future preference retrieval.

## Optional live GPT/Claude
Only synthetic data. Requests may incur charges. Configure real account-accessible model IDs in OPENAI_MODEL and ANTHROPIC_MODEL and API keys securely outside code. The demo makes multiple inference calls; review before running.
```bash
python -m pip install -r requirements-live.txt
python agent.py --provider openai
python agent.py --provider anthropic
```
Live calls were not executed. SDK version ranges are illustrative, not a tested lockfile. Output uses prompt-requested JSON, not provider-native structured outputs. Failure refuses to update state. Each adapter uses timeout and disables retries.

## CHECK / independent challenge
1. Add a task-state record rather than inferring follow-up from the most recent user message; ensure topic state expires and is session-scoped. Test two successive follow-ups, new session and expiration.
2. Add memory context budget tests and explain why this lab's byte size limit is not a model token limit.
3. Add an explicit memory-write candidate flow: proposed, approved, rejected, expired. Avoid storing sensitive general chat content and require user confirmation; no automated instruction changes.
4. Compare the same evaluation scenario with none/working/full modes. Distinguish completed answer, proper clarification and incorrect answer.

## Limitations
Scoped toy SQLite storage, no actual authentication, encryption, concurrent transaction design, backup erasure, learned embeddings, ANN, token accounting or native framework integrations. Scope and retention flags must be supplied by trusted application logic. Memory/index databases aren't transactionally coordinated; failure can leave partial state writes. Byte budget is illustrative, not provider token budget. In this demo, forgetting a fact clears the structured preference, not arbitrary prior raw chat mentions, logs, backups or provider records. The assistant buffer avoids duplicating preference/episode answer values, but user-provided messages may still include them, and stored policy excerpts may become stale; production requires comprehensive deletion, freshness and prompt filtering. Follow-up resolution uses only the most recent user message; multiple consecutive follow-ups need structured task state (assignment). The vector index has no durable deletion tombstones; stale reinsertion is possible after removal. Exact quote verification does not guarantee relevance or truth; it only matches authorized selected evidence. Not production-ready.
