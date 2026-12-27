# InfinWright | Day 15 — Introduction to LangChain agents

Python 3.10+ for the dependency-free simulator. Use a Python version supported by
your chosen LangChain v1 and provider packages for native mode. All data and
actions are synthetic read-only support examples. Never send real HR/IT records
to the lab.

## WHY
Understand which responsibilities belong to the framework (message transport,
agent loop and tool binding) and which belong to your application (business logic,
authorization, evidence validation and tool limits).

## DESIGN
- support.py: framework-independent gateway, explicit caller identity, exact
  tool/argument allowlist, synthetic ticket ownership and tenant checks, shared
  session tool budget, sanitized trace, evidence-only reporting.
- agent.py: native LangChain v1 create_agent integration, three decorated tools,
  optional in-memory checkpointer for a two-turn live demo, OpenAI/Claude model
  adapters, graph step limit. No raw generated answer is used as verified evidence.
- Offline mode: scripted keyword/ID tool selector, NOT an LLM or the LangChain
  runtime; it exercises the same application gateway and renderer.
- Fake-native mode: intended to exercise the actual framework with a scripted
  FakeMessagesListChatModel subclass (requires LangChain; not tested here).

## DO 1 — offline (verified)
```sh
cd day15_langchain
python3 -m venv .venv
source .venv/bin/activate
python -m unittest discover -s tests -v
python agent.py --question 'Check VPN status and ticket T-100'
python agent.py --question 'What is the VPN policy?'
python agent.py --question 'Check ticket T-200'
python agent.py --question 'Check VPN status and ticket T-100' --budget 1
```
On Windows: .venv\Scripts\activate.

Expected: 24 passed, 1 optional native test skipped if LangChain/LangGraph are
absent (25 total collected). Cross-tenant T-200 and other-owner T-101 return the
same not_found_or_denied error as absent tickets, with no evidence disclosure.
T-100 is owned by the synthetic caller. Budget=1 halts after one gateway attempt.
"observed" means fresh tool evidence, not verified complete fulfillment of an
arbitrary natural-language request. The policy tool is exact lookup, not RAG.

## DO 2 — real framework installation / no paid model request
```sh
python -m pip install -r requirements-live.txt
python -m pip check
python -m unittest discover -s tests -v
python agent.py --provider fake-native --question 'Check VPN status'
```
The optional real-framework smoke test and fake-native command were NOT executed
successfully in the authoring environment: the dependencies were missing and pip
could not retrieve the package. Treat these as instructions to validate locally.
The fake-native path uses a fixed response script and is not model intelligence.
If it fails, share the exact traceback and dependency versions. Avoid adding
legacy initialize_agent / AgentExecutor APIs to work around version mismatches.

## DO 3 — optional live model adapters (not tested)
```sh
export OPENAI_API_KEY='your-key'
export OPENAI_MODEL='model-available-to-your-account'
python agent.py --provider openai --question 'Check VPN status and ticket T-100'

export ANTHROPIC_API_KEY='your-key'
export ANTHROPIC_MODEL='model-available-to-your-account'
python agent.py --provider claude --question 'Check VPN status and ticket T-100'
```
Use tool-capable models and compatible provider packages. API access may require
separate billing. The same tool layer is used for both. Native integration uses
ChatOpenAI or ChatAnthropic (provider adapters select API transport; this lab
does not force Responses API or configure provider-native thinking options).
Sensible per-request parameters include a timeout, no SDK retries and output
token cap; exact acceptance is model/version dependent. Graph recursion_limit
is a graph-step bound, NOT an exact model call, time, token or monetary budget.
Generated outputs may be malformed or refused. If native invoke fails or a limit
triggers, the wrapper marks the result halted, without displaying raw errors or
generated prose. Some gateway evidence may already exist. No writes are allowed.

Optional continuity experiment (live only):
```sh
python agent.py --provider claude --question 'Check ticket T-100' --follow-up 'Can you check it again?'
```
Graph and checkpointer are shared within the process, server-generated thread ID
and principal stay the same; gateway budget applies to the whole session.
A second answer only reports fresh authorized tool evidence, never blindly
replays prior evidence. InMemorySaver is not durable storage or an authentication
mechanism. Do not turn this CLI into a multi-user server without true identity
enforcement, thread isolation and thread ownership checks.

## CHECK
1. Offline test summary, authorized/denied traces, budget exhaustion.
2. Installation and optional fake-native result: success counts or exact traceback.
3. Add a synthetic read-only equipment status tool with a tenant and user check;
   register it in both gateway and native tool list and add five tests.
4. Compare tool lists, graph trace and grounded observations across the two
   providers if you have credentials. Do not report costs or accuracy without
   measurements. If credentials are unavailable, complete simulator exercises.

## Production gaps and notes
The exercise uses hard-coded caller identity and synthetic rows, no real login,
tenant service, persistence, RAG, streaming, middleware approvals, native
structured final outputs, retry policy, monitoring or real APIs. Fake-native
and provider paths not runtime verified; the dependency specs intentionally
allow compatible v1 releases rather than locking an untested dependency graph.
Pin and verify versions in your own environment before deployment. Provider
package APIs and hosted model behavior may vary. The CLI disables standard
LangSmith tracing environment flags for teaching use; production telemetry needs
explicit redaction and opt-in controls. Real money/time and model-call limits
are not implemented. Tool-level gateway attempts are capped even if the model
continues requesting calls. Framework step limit bounds loops. Unknown provider
tool calls may be rejected by framework before gateway; framework events are
not included in the gateway-only trace. Model text is not equivalent to evidence.
No InfinWright production code, registry or architecture has been changed.
