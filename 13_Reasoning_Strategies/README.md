# InfinWright | Day 13 — Reasoning strategies lab

Python 3.10+. Every scenario and policy is synthetic. Do not use this agent to
diagnose actual employee accounts or execute production changes. No credentials,
real data, external actions, or dependencies are needed for the default lab.

## WHY
Compare bounded strategies on the same support-routing task. The goal is verified
recommendation, not exposure of a model's private chain of thought.

## DESIGN
- One shared protocol: choose(task, payload, allowed) -> JSON action.
- Read-only synthetic service/account/policy tools.
- Independent deterministic policy verifier. No model-generated final prose or writes.
- Action schema, allowlist, no repeated reads, combined model-call/tool-read budget.
- ReAct: adaptively request observations and select a verified route.
- Direct: collect all observations, choose once (benchmark).
- Consistency: three independent requests, majority, independent verifier.
- Reflection: draft, verify, one revision if rejected.
- Debate: two role prompts, one peer review per role, judge, verifier.
- Plan: explicit hierarchical task tree, depth guard, execute reads then verify.
- Math: exact Decimal calculation with public formula and inputs, not CoT extraction.

The offline backend is a scripted test double, NOT an LLM. It deliberately
produces a wrong draft and one wrong sample to exercise controls. This does not
measure reasoning quality, and offline comparisons are not empirical LLM benchmarks.
Recursive planning uses a hand-authored tree, not an autonomous planner.
Debate uses separate calls to the selected backend, not separate agent processes
or independent providers. Each call receives the observations and task data;
no hidden thinking tokens are captured, and no native tool-calling API is used.

## DO
On macOS/Linux after unzip:
```sh
cd day13_reasoning
python3 -m venv .venv
source .venv/bin/activate
python -m unittest discover -s tests -v
python agent.py --strategy all --scenario locked
python agent.py --strategy react --scenario outage
python agent.py --strategy react --scenario locked --budget 2
python agent.py --strategy math
```
Windows: activate with .venv\Scripts\activate instead.

Expected: 22 unit tests pass. Locked fixtures resolve to recovery, outage to
incident, unknown/unverified to escalate. The low-budget run halts safely. For
outage, ReAct makes 2 model-decision requests and 1 fixture read; direct makes
1 decision request and 3 fixture reads. These are counts, not measured costs.
The math example returns 3840.00 in gross monthly savings.

## Optional live integrations (not exercised against real providers)
```sh
python -m pip install -r requirements-live.txt
export OPENAI_API_KEY='your-key'
export OPENAI_MODEL='a-model-available-to-your-account'
python agent.py --provider openai --strategy react --scenario locked
export ANTHROPIC_API_KEY='your-key'
export ANTHROPIC_MODEL='a-model-available-to-your-account'
python agent.py --provider claude --strategy react --scenario locked
```
Both adapters implement the same contract. Model IDs are user-configured; API
access and billing are not guaranteed by a ChatGPT or Claude subscription.
Use a model that supports these API parameters. OpenAI uses Responses and
store=False; Claude uses Messages and extracts text blocks only. Calls use
a 30-second SDK timeout, no SDK retries, and an output token cap. These are
per-request limits, not an overall workflow wall-clock deadline. Providers can
return malformed/empty JSON, refuse, exceed output budget, or be unavailable;
the workflow halts. No automatic provider fallback. The lab uses app-mediated
JSON action selection rather than native function calls for portability.
Adapter tests mock SDK responses; API compatibility and real model behavior
require separate live verification. Do not commit keys or real user data.

## CHECK
1. Compare calls and reads across five fixture scenarios.
2. Force an incorrect majority (see tests) and verify rejection.
3. Show early completion on outage and a step-budget safe halt.
4. Extend the fixture with a second knowledge-policy revision. Reject stale
   policy and add an independent test rather than having the model accept it.
5. Add a human-review route for unknown authorization before any write action
   is considered (do not implement real writes here).

## Production gaps
No real identity/tenant boundaries, evidence provenance/expiry, concurrency,
durable checkpoints, monetary budgets, cancellation, overall deadline, native
structured output, or real tools. Fixture policy and recommendation text are
deliberately tiny. Production requires these controls and evaluation using
representative labeled tasks. Synthetic outputs do not establish accuracy,
savings, or business ROI. No InfinWright production code or roadmap is changed.
