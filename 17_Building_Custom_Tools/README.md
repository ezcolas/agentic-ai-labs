# InfinWright | Day 17 — Custom agent tools

Python 3.10+. Standard-library offline mode. All identities, records, policies
and services are synthetic; this lab is not an enterprise integration.

## Design
- tools.py: versioned ToolSpec registry, input/output schemas for supported
  scalar fields, exact shape and semantic validators, scope-filtered gateway.
- Equipment: real local HTTP connector to an ephemeral loopback fixture
  server; trusted demo identity passed as headers, encoded query parameter,
  fixed host/path, no redirects, 2s socket timeout, 4096-byte response cap.
  Validate upstream type, tenant, owner, equipment ID and version, then
  project minimal evidence. Demo headers are NOT real authentication.
- Policy: real in-memory SQLite repository, fixed parameterized query scoped
  to tenant/topic and current version. Reject missing/ambiguous policy.
- Calculation: bounded integer multiplication, no eval.
- Trace: tool name, outcome and measured local elapsed time only; arguments,
  raw results, credentials and hidden reasoning not logged. Results are
  returned to caller separately.
- Native GPT Responses and Claude Messages adapters share these tool contracts;
  provider tests use mocks. The scripted offline selector is NOT an LLM.

## DO (verified)
```sh
cd day17_custom_tools
python3 -m venv .venv
source .venv/bin/activate
python -m unittest discover -s tests -v
python agent.py --scenario combined --transport http
python agent.py --scenario equipment --equipment EQ-200
python agent.py --scenario calculate
python agent.py --scenario combined --budget 1
```
On Windows activate .venv\Scripts\activate instead.
33 tests passed. EQ-100 ready; current remote_work v2 requires manager
approval, not proof an individual employee is eligible. EQ-200 denied with
NOT_FOUND_OR_DENIED; no subsequent policy lookup. Calculator: 1800 minutes.
Combined: 3 scripted decisions and 2 tool attempts. Low budget halts.
If local socket binding is blocked, use --transport fixture (no HTTP network).
Actual loopback success and cross-tenant denial tested; malformed upstream
row, 429, 503 and redirect status tested through stubs.

## Optional native providers (not live tested)
```sh
python -m pip install -r requirements-live.txt
export OPENAI_API_KEY='your-key'
export OPENAI_MODEL='available-tool-capable-model'
python agent.py --provider openai --scenario combined
export ANTHROPIC_API_KEY='your-key'
export ANTHROPIC_MODEL='available-tool-capable-model'
python agent.py --provider claude --scenario combined
```
Model IDs are user-configured; API billing may be separate. GPT uses Responses
with strict schema and call_id; Claude Messages uses input_schema and
tool_use_id. All successful batch results are correlated; errors halt instead
of continuing a partial batch. API clients use a 30s SDK timeout, no retries
and output token cap. Store=false is not an assertion of universal zero
retention. Raw model answers are not treated as verified evidence. A no-tool
response is marked needs_review; observed means tool observations, not task
completion. SDKs aren't version-pinned because real versions weren't tested.

## CHECK / SEND ME
1. Test summary, combined HTTP/SQL trace, cross-tenant denial.
2. Add a warranty-status tool with input/output contracts, resource ownership,
   restricted endpoint, versioned result/error and five tests.
3. Add local failure tests for oversized/non-JSON/timeout response.
4. Design a tenant-scoped cache with TTL, freshness and invalidation rules.
5. Design an authenticated Spring Boot connector; implement against synthetic
   local data before using any external service.

## Production gaps
No real authentication, TLS, secret manager, production APIs, persistence,
RAG, cache, load benchmark, retries, global deadline, monetary limits, or
distributed telemetry. Retryable tags are metadata only. This is read-only
apart from local fixture database initialization. Local socket timeouts are
not whole-execution deadlines. Never expose the loopback server on a network;
it trusts synthetic headers. Gateway validation supports the lab's exact
scalar fields, not full JSON Schema. No ECO or AskHR-IT production changes.
