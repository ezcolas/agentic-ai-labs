# InfinWright • Day 18 - Tool Orchestration & Safe Execution

A self-contained, provider-neutral educational exercise for AskHR-IT and ECO.
Nothing connects to a real VPN, HRIS, ITSM or employee account. Offline tools are

synthetic; SQLite is real, local only. Rule and scripted routing require no credentials, network, packages or API charges. Optional live model routing sends only a synthetic intent label to an external model and may incur charges.

## Why

Build a predictable VPN support workflow: authorize, obtain account evidence sequentially, fan out three independent reads, join, conditionally route, prepare a ticket only when explicitly requested and applicable, gate the local write with approval and scopes, then independently verify the receipt.

## Do 

Python 3.10+; from the extracted directory:

    python -m unittest discover -s tests -v
    python main.py
    python main.py --intent status
    python main.py --scenario locked
    python main.py --scenario outage
    python main.py --scenario retry
    python main.py --scenario fallback
    python main.py --scenario stale
    python main.py --scenario denied
    python main.py --scenario unavailable
    python main.py --budget 2
    python main.py --deadline 0

Blocked outcomes exit 1 by design. Observe evidence source, branch, used units, trace, and state. In the healthy triangle, there are 4 read calls. A fallback adds two calls (two primary attempts and one secondary instead of one primary).
The deadline is checked before/after operations and during retry scheduling;
the fixture response promptly. A simulated timeout raises a transient error.

Routing strategies:

    python main.py --strategy rule --intent triage
    python main.py --strategy hybrid --intent ambiguous --scripted-route triage
    python main.py --strategy llm --intent triage --scripted-route review
    python main.py --strategy llm --intent triage --scripted-route status

The scripted router is NOT an LLM. Hybrid uses a model only for an ambiguous
trusted intent; deterministic rules otherwise. Model-based choices are
constrained to status, triage or review. A conflicting proposal fails closed.
An ambiguous request may only trigger a read investigation or review.

Write demonstration:

    python main.py --create-ticket
    python main.py --create-ticket --approve --deny-write
    python main.py --create-ticket --approve --db day18-demo.sqlite3 --request-id test-001
    python main.py --create-ticket --approve --db day18-demo.sqlite3 --request-id test-001
    python main.py --create-ticket --approve --uncertain --db day18-demo.sqlite3 --request-id test-002
    python main.py --scenario duplicate --create-ticket --approve

Without approval you get a draft. With explicit demo approval, a scoped and
idempotent local write can occur; the same employee/request ID and content
returns the original receipt. The lost-response flag simulates a successful
commit with a lost reply; the verifier queries the database using the scoped
key and digest, never performs a second write. If reconciliation fails, the
only honest state is pending_reconciliation.

Inspect local database rows with:

    python -c "import sqlite3; d=sqlite3.connect('day18-demo.sqlite3'); print(d.execute('select employee,request_id,ticket_id from tickets').fetchall())"

Do not delete or reinitialize any existing data you need.

## Optional real providers

    python -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements-live.txt

Configure OPENAI_API_KEY and OPENAI_MODEL or ANTHROPIC_API_KEY and
ANTHROPIC_MODEL in your environment using models you have access to.
Never paste keys into source files or commit them. Provider calls are optional.

    python main.py --strategy llm --intent triage --provider openai
    python main.py --strategy llm --intent triage --provider claude

OpenAI uses Responses API; Claude uses Messages API. Both select a workflow
using a small JSON object, not native function calls. The same parser,
allowlist, policy, tools, budget and verification govern both. Real API calls
were not tested; tests use mocked SDK transports. SDK versions in the optional
requirements are lower bounds, not a production lockfile. The model may fail
to emit strict JSON, resulting in a safe blocked response.

## CHECK

44 offline tests, including barrier-based concurrency, retries, fallback,
stale evidence, permission denial, input validation, shared budget, deadline,
routing conflicts, approval, idempotency, lost write response, receipt failure,
and mocked OpenAI/Claude routes.

Expected demo states: verified_read, approval_required, verified_write,
blocked, pending_reconciliation. A verified_read means valid fixture evidence
was retrieved, not that the employee's VPN was actually fixed.

## INDEPENDENT EXTENSION

Add a shared circuit breaker for primary status reads:
1. Inject a monotonic clock; track consecutive transient failures.
2. After three failures, open the circuit for a configured cooldown.
3. While open, allow a policy-approved fresh secondary read only.
4. After the cooldown, gate a single half-open probe.
5. Never let permission errors open the breaker or trigger fallback.
6. Test recovery, concurrent probes, denial and budget interactions.

## Architecture limitations

- Synthetic principal, fixture data, policy, and CLI approval are for teaching;
  no real IAM, signed approval, segregation of duties, policy service or audit
  persistence.
- ThreadPoolExecutor actually runs independent reads concurrently; Python threads
  cannot forcibly cancel a blocked transport. A deadline check is not a hard
  process-kill mechanism. Production needs bounded I/O, deadline propagation,
  cancellation support, worker isolation and load control.
- No real network transport, rate limiting or circuit breaker. Simulated timeout
  is a typed transient failure. Budget units are synthetic, not dollars; SDK
  token usage and real costs are not measured.
- Fresh evidence, identity and scopes are validated against fixtures, not
  authoritative services. Fixtures do not demonstrate tenant isolation,
  distributed transactions, cross-request semantic duplicate detection, or
  untrusted remote result parsing. Idempotency is per employee/request, not a
  general duplicate-ticket prevention mechanism.
- SQLite uses real transactions but is not a distributed durable workflow
  engine. Pending reconciliation needs durable recovery and an operator queue
  in production. Existing-ticket lookup is synthetic and can race in a real
  system; authoritative systems need transactional uniqueness or appropriate
  deduplication semantics. The CLI may create an empty local database file to
  initialize a demo store even if subsequent ticket creation is blocked.
- The SQLite operation uses a connection busy timeout; it is not a guaranteed
  whole-operation wall-clock timeout. A write can complete after the workflow
  deadline, in which case verification reports pending, not success.
- This is a standalone lab and a proposed architecture capability, not a change
  to the production AskHR-IT/ECO code, roadmap or registry.

References:
- https://docs.langchain.com/oss/python/langgraph/overview
- https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/
- https://genai.owasp.org/llmrisk/llm062025-excessive-agency/
- https://developers.openai.com/api/docs/guides/text
- https://platform.claude.com/docs/en/api/python/messages/create
