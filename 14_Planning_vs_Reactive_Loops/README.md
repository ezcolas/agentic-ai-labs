# InfinWright | Day 14 — Planning vs. reactive loops

Python 3.10+. No dependencies, credentials or API calls for the default lab.
This is a synthetic, read-only onboarding readiness checker, NOT employee
onboarding automation or provisioning. No actual accounts, identity, devices,
VPN or HR records are accessed.

## WHY
Compare reactive next-action selection, explicit closed-loop planning, and
deterministic hybrid routing with the same task, fixtures and verifier.

## DESIGN
- Reactive mode: one model decision per allowed read. Stop on goal or blocker.
- Planning mode: propose ordered remaining steps; validate exact coverage,
  uniqueness and dependency order; execute until completion, blocker or
  requirement change. When request reveals a remote employee, VPN becomes
  required and invalidates the remaining plan. Completed checks are retained.
- Hybrid mode: direct deterministic policy lookup for a simple policy task,
  planning for onboarding readiness. The educational router uses explicit
  typed task selection, not natural-language intent classification.
- A shared gateway validates every step and rejects duplicate, unknown,
  mutating or out-of-order actions. Only observed fixture evidence is trusted.
- A deterministic independent verifier returns ready, verified_policy, blocked,
  needs_review, or halted. Ready is a synthetic readiness result, not approval
  to execute actual provisioning. Policy lookup returns current/stale status,
  not full company policy text.
- Combined decision/read budget and plan-version limit protect execution.
- Provider-neutral JSON decision schema; no native function calls or private
  chain-of-thought requested. Trace stores selected actions and observations.

The offline backend is a deterministic test double, NOT a real LLM. It sees
the current observed state and a developer-defined dependency graph, not
hidden fixture values. The dependency graph is fixed except for adding a VPN
requirement after the remote observation. This is not a general-purpose
autonomous planner. Independent steps execute sequentially for simplicity.

## DO
```sh
cd day14_planning
python3 -m venv .venv
source .venv/bin/activate
python -m unittest discover -s tests -v
python agent.py --strategy all --scenario remote
python agent.py --strategy planning --scenario onsite
python agent.py --strategy all --scenario denied
python agent.py --strategy all --task policy
python agent.py --strategy planning --scenario remote --max-plans 1
python agent.py --strategy reactive --scenario remote --budget 2
python agent.py --strategy planning --scenario tool_error
```
On Windows use .venv\Scripts\activate.

Expected reference counts (scripted decision requests, fixture reads):
- Remote readiness: reactive (6,6), planning (2,6), hybrid (2,6).
- Onsite: reactive (5,5), planning (1,5), hybrid (1,5).
- Denied approval: reactive (2,2), planning (1,2), hybrid (1,2); all blocked.
- Policy status: reactive (1,1), planning (1,1), hybrid (0,1).
- Remote with max-plans=1 and low budget: controlled halt without ready status.
- Failures, incomplete evidence, stale policy, denied approval: no ready status.
Counts are architectural observations, not empirical latency, cost or model quality.
The 24 unit tests include multiple fixture/strategy subtests.

## Optional live provider mode (not tested with live credentials)
```sh
python -m pip install -r requirements-live.txt
export OPENAI_API_KEY='your-key'
export OPENAI_MODEL='model-available-to-your-account'
python agent.py --provider openai --strategy planning --scenario remote
export ANTHROPIC_API_KEY='your-key'
export ANTHROPIC_MODEL='model-available-to-your-account'
python agent.py --provider claude --strategy planning --scenario remote
```
The same contract supports reactive, planning and hybrid (direct lookup skips
LLM). OpenAI uses Responses; Claude uses Messages. Model IDs are environment
variables. Live API access and billing are not guaranteed by subscriptions.
The adapters use SDK timeouts of 30s and no retries per request, not a global
execution deadline. They use an output token cap. A malformed, empty, forbidden
or incomplete model response or unavailable provider halts execution. The
application validates JSON rather than relying on native structured output.
SDK adapter tests only mock request/response shape. The live SDK dependencies
are not pinned; confirm compatible versions for reproducible deployment.
Never commit keys, secrets or real company records.

## CHECK and independent extension
1. Compare traces, number of reads, decisions and plan versions.
2. Add a rule for hardware requiring an extra security review. Model the
   newly discovered dependency and show that only pending work gets replanned.
3. Add a regression test for unauthorized write attempts and invalid ordering.
4. Implement a selected strategy router based on task type and risk, fail
   closed on uncertainty. No real write actions.
5. Add a checkpoint format and test safe resume in a separate exercise;
   do not infer exactly-once guarantees from an in-memory state.

## Production gaps
No real identity/tenant enforcement, external tool integrations, persistence,
concurrent execution, monetary budget, overall deadline, cancellation, retries,
idempotency store, or approval UI. Tool errors halt rather than auto-retry.
Production must use authoritative policy, identity and task evidence, freshness
checks, safe resumability, monitoring and representative evaluation. No
InfinWright production code, architecture decisions or roadmap were changed.
