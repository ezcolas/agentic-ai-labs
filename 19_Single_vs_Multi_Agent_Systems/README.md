# InfinWright Day 19 — Single vs Multi-Agent Systems

## WHY and DESIGN

Compare the same synthetic remote-onboarding question across two architectures:
- Single: one generalist plans, retrieves both policies, reports references.
- Multi: deterministic coordinator runs two scoped specialist instances in
  parallel. Each plans, retrieves its own domain policy, reports references.
- Both use the same trusted fixture documents, user authorization, output
  validation and deterministic rendering. No external writes and no real
  employee data. The coordinator and verifier are ordinary code, not LLMs.

The architecture is deliberately bounded: plan, read, report, verify. Offline
the Scripted intelligence interface simulates decisions (not an LLM).
Optional GPT and Claude providers generate JSON proposals, not native function
calls. This lab tests coordination boundaries, not natural-language
understanding, retrieval quality or autonomous problem solving.

## DO (Mac/Linux, Python 3.10+)

From the extracted folder:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m unittest discover -s tests -v
    python main.py --mode compare

No dependencies are needed offline. Both architectures should return
verified_complete and the same two synthetic policy documents. Single uses
2 simulated model attempts and 2 tool attempts. Multi uses 4 and 2. Latency
is measured locally but is not a model/network benchmark.

Other experiments:

    python main.py --mode compare --task hr
    python main.py --mode compare --scenario missing-it
    python main.py --mode compare --scenario stale-hr
    python main.py --mode compare --scenario wrong-source
    python main.py --mode compare --deny hr
    python main.py --mode compare --max-models 2
    python main.py --mode compare --max-tools 1
    python main.py --mode compare --deadline 0

For missing-it the single design intentionally uses an all-or-nothing report,
whereas the independently verified multi specialist can return a partial HR
answer, explicitly marking IT missing. This is a design choice, not an
inherent limitation of single agents. Either design could support partial
results with an appropriate state contract. Code exits 1 for non-complete
workflows, intentionally.

## Optional live models

    python -m pip install -r requirements-live.txt

Set OPENAI_API_KEY and OPENAI_MODEL or ANTHROPIC_API_KEY and ANTHROPIC_MODEL
using model IDs and credentials available to your account. Do not commit
secrets. The code sends only synthetic task labels and toy policy evidence.
Live calls may cost money and are not tested in this reference. API SDK
transports are mocked for unit tests. Requirements are lower bounds, not
locked production versions.

    python main.py --mode single --provider openai
    python main.py --mode multi --provider openai
    python main.py --mode single --provider claude
    python main.py --mode multi --provider claude

Avoid compare mode if you only want to pay for one run. The model-call budget
is per architecture run: a live default compare can send six requests
across the two modes. The deadline is a cooperative client budget, not a
guaranteed worker kill; threads may wait for the provider to return.
The application rejects any proposal inconsistent with the normalized task,
scope or source references. SDK errors return a redacted model_unavailable.

## CHECK (33 tests)

Same answer, call counts, actual parallel worker barrier, separate
specialist instances, context isolation, authorization before dispatch,
scope restrictions on reads, shared budgets, deadline, independent failure,
invalid proposals, stale/altered/unexpected evidence, mocked providers.

## Independent assignment

Implement a hybrid dispatcher that sends one-domain requests to the
single-agent path and two-domain requests to either path according to a
trusted configuration and shared budget. Preserve user authorization, exact
task semantics and failure reporting. Add benchmark cases: simple HR, simple
IT, normal mixed, denied, missing, wrong-source, stale.

Add a partial-report policy to the single agent, then objectively compare
both systems under the same failure-handling contract. Write tests that prove
equivalent authorized answers and no unverified content; compare model
attempts, tool attempts, completion rates and measured local latency. Optional
live trials should separately record provider-reported token use and actual
pricing; do not infer costs from offline timings.

SEND ME: your test results, both normal outputs, a partial result, the denied
trace, the constrained budget test, your hybrid dispatcher tests and an ADR
explaining which topology you recommend and why. No credentials or real
employee data.

## Limitations

- This is a controlled standalone lesson and proposed capability, not changes
  to AskHR-IT/ECO or their roadmap.
- Fixed, typed synthetic tasks and fixtures; not real HR/IT policy or a full
  RAG pipeline. Fixture equality is a toy integrity check, not a general
  semantic factuality verifier. No authentic IAM, tenant isolation, sandbox,
  network tool, real writes, durable messaging or persistent agent memory.
- A specialist role is a separately instantiated, scoped decision workflow.
  Offline it is deterministic, not evidence of real independent LLM reasoning.
  Optional model paths use strict bounded JSON messages, no tool-call API.
- ThreadPoolExecutor actually executes independent specialist tasks
  concurrently; deadlines and SDK timeouts do not force-cancel arbitrary
  blocked threads. Production needs bounded transports and resource isolation.
- Counts include attempted simulated model decisions, not actual tokens or
  fees. No live quality, cost, scalability or latency claims.

Sources:
https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/
https://www.anthropic.com/research/multi-agent-research-system
https://docs.langchain.com/oss/python/learn
