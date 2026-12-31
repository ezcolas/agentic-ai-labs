# InfinWright Day 20 — Agent Communication Protocols

## WHY / DESIGN

A bounded custom JSON protocol demonstrates direct point-to-point callbacks,
mediated routing through a synchronous in-memory queue, and mediated
broadcast of a non-sensitive revision notice. The coordinator requests evidence
IDs from synthetic HR and IT endpoints. Both direct and mediated paths use the
same authorization and validation. This is **not** an MCP, A2A, or FIPA ACL
implementation, and is not a network or broker benchmark.

The envelope includes version, message ID, conversation ID, task ID,
in_reply_to, sender, receiver, tenant, kind, expires_ms, hop and typed payload.
Request, result, error and notice have distinct payload shapes; decode rejects
duplicate JSON keys, malformed UTF-8, invalid shape, unknown version, nonfinite
JSON, expired messages and oversized input. Terminal worker responses are
checked for sender, recipient, task/conversation and request correlation,
deadline, and expected toy evidence ID. Model output is never the envelope.

## DO (Mac/Linux, Python 3.10+)

From the extracted directory:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m unittest discover -s tests -v
    python main.py --mode compare

Offline mode requires no packages, credentials, or API calls. A normal run
contains two requests and two verified replies per architecture (4 messages).
The output lists the same two evidence IDs in the same order; mediated trace
includes broker_dispatch, direct trace does not. The queue is synchronous.

    python main.py --mode mediated --scenario broadcast
    python main.py --mode direct --scenario duplicate
    python main.py --mode mediated --scenario duplicate
    python main.py --mode mediated --scenario denied
    python main.py --mode mediated --scenario spoof
    python main.py --mode mediated --scenario expired
    python main.py --mode mediated --scenario hop
    python main.py --mode mediated --scenario unavailable
    python main.py --mode mediated --limit 1
    python main.py --mode mediated --deadline 0

Broadcast sends one approved revision notice to two authorized same-tenant
endpoints; the CLI always uses the mediated path for broadcast. Neither sends
a policy lookup request. Duplicate repeats the exact original request;
four message deliveries occur (including the duplicate request and reply),
but there is only one worker execution and same reply ID. Changing the content
under the same verified sender/tenant/message key is rejected. Notice revisions
never regress. Denial, spoof, expiration, hop limit, and budget violations
block processing; worker failures produce a typed error, not a result.
Non-verified scenarios exit 1, intentionally.

## Optional provider-neutral intelligence

    python -m pip install -r requirements-live.txt

Configure OPENAI_API_KEY plus OPENAI_MODEL, or ANTHROPIC_API_KEY plus
ANTHROPIC_MODEL with credentials and models available to you. Never hardcode keys.
The GPT and Claude providers propose only an evidence reference from synthetic
data. The backend controls message identity, scopes, IDs, lifetime, correlation
and routing. They use application-mediated JSON, not native tool calls.
No live API tests were run. SDK calls are mocked in tests. Real calls may cost
money. SDK minimum versions are not a locked production environment.

    python main.py --mode mediated --provider openai
    python main.py --mode mediated --provider claude

Use one mode to avoid doubling model calls in compare mode. Both paths
make up to two worker model calls on the normal task.

## CHECK

42 tests (actual run): wire roundtrip, direct and mediated paths,
strict decoding, version, spoofing, tenant/scope boundaries, deadline,
hop guard, shared message count, replay and conflict, reply correlation,
evidence check, scoped broadcast, monotone revisions, worker errors,
malformed model proposals, payload-free trace and mocked GPT/Claude.

## Independent exercise

Implement a durable request/reply outbox and inbox using SQLite transactions:
1. Persist a scoped deduplication key and digest before dispatching.
2. Record the response and processing state in a transaction.
3. Simulate lost response and restart, then replay the same key.
4. Reject a conflicting key and ensure out-of-order replies cannot enter the
   wrong conversation.
5. Protect state across expiry and concurrent delivery; make retry policy explicit.
6. Add bounded retries and a true circuit breaker for transient failures.
7. Test crash recovery, replay, stale replies, permission denial and budgets.

SEND ME: tests, direct/mediated trace difference, broadcast recipient results,
duplicate execution count and reply ID result, spoofed/denied traces,
budget-blocked trace and your SQLite extension tests. No real employee data.

## Limitations

- Synthetic identity is provided out-of-band by trusted fixture code, not
  cryptographic authentication; tenant/scope checks demonstrate contract
  boundaries, not real IAM. Endpoints keyed by role for this simple one-tenant
  topology; broadcast filtering is illustrative, not a full multi-tenant registry.
- In-memory synchronous callback and queue, no network, broker, genuine
  asynchronous transport, TLS, signing, service discovery, durable state,
  distributed ordering or exactly-once delivery. Replay records live only
  for one process and have no eviction policy. No write operations.
- Message count counts dispatched request/reply or notice deliveries, not
  internal trace events or real cost. There is no durable global budget service.
  Deadline is cooperative plus SDK timeout, not forced interruption.
- Fixed request/reply hop rules and a maximum hop check illustrate loop
  protection; there is no arbitrary multi-hop routing engine or circuit breaker.
- Toy evidence IDs checked against trusted fixture map, not factual verification
  of arbitrary model content. Worker intelligence offline is scripted; optional
  live model providers are narrow bounded evidence selectors.
- This does not change InfinWright registry, roadmap, or production code.

References:
https://a2a-protocol.org/latest/
https://a2a-protocol.org/latest/topics/a2a-and-mcp/
https://modelcontextprotocol.io/specification/2026-07-28/basic
