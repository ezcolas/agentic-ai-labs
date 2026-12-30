# InfinWright | Day 16 — Tools & actions

Python 3.10+. Default mode requires no dependencies or credentials.
**All data is synthetic.** Writes are only to the local SQLite store. No
real VPN, ITSM, HRIS, email, browser, shell, or company service is used.

## WHY AND DESIGN
- Tool registry describes four typed capabilities and risk classes:
  check_vpn_status, get_policy (read), multiply (pure computation),
  create_support_ticket (local write).
- One gateway validates exact string arguments, registered names, input
  lengths and execution budgets. Decimal calculator never uses eval/shell.
- Trusted synthetic principal, request ID and approval are host-owned and NOT
  tool arguments. Local --approve represents an explicit approval of the
  exact category and summary for a single request. Grant binds principal,
  tool, request ID and argument digest. The model cannot create the grant.
- SQLite transaction + unique (tenant,user,request_id) gives idempotent local
  creation under that request key; different arguments under the same key
  are rejected. Same key replay requires a matching approval each time.
- Provider adapters implement native function/tool calling: GPT Responses
  retains ordered output items and appends function_call_output by call_id;
  Claude Messages preserves assistant content and appends tool_result by
  tool_use_id. If an error occurs, execution halts rather than continuing
  an incomplete tool-call group. On successful batches all results are sent.
- The tool loop validates call IDs, caps group size, call count and model
  decision rounds, returns actual gateway evidence rather than model prose.
  It stops on errors. If a write committed before failure, its receipt remains
  visible in the evidence; halted does NOT imply no side effects.

The scripted offline backend is NOT a real LLM. It exercises the shared gateway
and result loop. It deliberately requests a ticket after a VPN read; this
sequence is a demonstration, not a business prerequisite enforced by the gateway.

## DO — offline exercises (verified)
```sh
cd day16_tools
python3 -m venv .venv
source .venv/bin/activate
python -m unittest discover -s tests -v
python agent.py --scenario vpn
python agent.py --scenario policy
python agent.py --scenario calculate
python agent.py --scenario ticket
python agent.py --scenario ticket --approve
python agent.py --scenario ticket --approve --budget 1
```
On Windows, activate using .venv\Scripts\activate.
Expected: 27 unit tests pass. No approval means halted with zero local tickets.
Explicit synthetic approval allows one local ticket. Budget=1 stops before the
write. The calculator gives 3840.

## DO — persistent local idempotency
Use a fresh test DB (do not delete or overwrite any personal database):
```sh
python agent.py --scenario ticket --approve --db day16-demo.db --request-id demo-01
python agent.py --scenario ticket --approve --db day16-demo.db --request-id demo-01
python agent.py --scenario ticket --approve --db day16-demo.db --request-id demo-01 --summary "Different request"
```
First run creates a LOCAL-* ID if request key unused; second returns same ID
with replayed=true. Third halts with idempotency_conflict. Use a new request key
for a genuinely new action. Default :memory: DB is isolated and ephemeral.
A local SQLite uniqueness guarantee is not exactly-once delivery to remote APIs.

## OPTIONAL live native providers (mocked contracts only; not live tested)
```sh
python -m pip install -r requirements-live.txt
export OPENAI_API_KEY='your-key'
export OPENAI_MODEL='tool-capable-model-available-to-your-account'
python agent.py --provider openai --scenario vpn
export ANTHROPIC_API_KEY='your-key'
export ANTHROPIC_MODEL='tool-capable-model-available-to-your-account'
python agent.py --provider claude --scenario vpn
```
Only synthetic task text and evidence are used. Both providers share the exact
tool registry and gateway. Model IDs are configured by the user; subscription
does not guarantee API access/billing. SDK parameters/model support may vary.
GPT uses Responses with store=False (does not establish universal zero retention);
Claude uses Messages API. No automatic retries, per-request SDK timeout 30 sec,
output token cap. Full request history travels to the API during each run;
no internal reasoning is logged, and any provider-native opaque items are
preserved for protocol continuity. No automatic external fallback.
SDK dependencies not pinned: resolve and pin validated versions before deploying.
No guarantee of real model tool-selection quality; malformed, denied, incomplete
or unavailable calls halt without exposing raw SDK error details. A live model
can produce no tool calls; "observed" means evidence was received, not proof of
successful completion of the whole request.

## CHECK 
1. Test summary and screenshots or JSON of denied and approved scenarios.
2. Verify persisted replay of the same request ID and payload across processes.
3. Demonstrate round and tool-call limits, malformed input and altered approval.
4. Add an equipment-read tool with authenticated ownership checks plus five tests.
5. Extend synthetic action design with time-limited single-use approval and
   reconciliation after uncertain write outcomes, without real service access.

## Production gaps
No real user authentication, signed or expiring approval, persistent workflow
checkpoints, distributed idempotency or reconciliation, external service, overall
deadline, rate limiting, monetary budget, multi-process audit store, data
retention mechanism, or tool sandbox for executing arbitrary code. SQLite is
local, sequential teaching storage; do not use against production. Host-owned
principal and CLI approval are synthetic; approval is not an external security
credential. Provider adapters are mocked, not live-verified. Results do not
demonstrate actual provider accuracy, latency, financial cost or business ROI.
No ECO or AskHR-IT production code, registry or roadmap changes.
