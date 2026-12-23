# InfinWright — Day 08 Prompt–Response Agent Cycle

## WHY
Build a bounded read-only agent with an explicit model/action boundary. The course discusses prompt assembly, generation, response evaluation, tools, memory/state, and stopping. This independent lab exercises each using synthetic AskHR-IT policies. It is NOT a deployed product.

## DESIGN
Question -> structured prompt -> backend -> strict local JSON validation -> allowlisted read-only lookup -> observed policy in working state -> another model turn -> verified policy response. The tenant comes from application configuration, not model output.

The decision contract has precisely two fields: action (lookup, final, clarify) and policy_id (password, vacation, or null for clarify).
The provider integrations use prompt-requested JSON with strict LOCAL validation, not provider-native tool calling or schema-constrained generation. Invalid output fails closed. Native tool calling and model-compatible structured outputs are suggested extensions. Provider capability is not assumed.

## DO
Python 3.10+; no dependencies for offline mode. From the extracted directory:
```bash
python3 agent.py "How do I reset my password?"
python3 agent.py "How do I request vacation?"
python3 agent.py "Help me"
python3 -m unittest discover -s tests -v
```
Expected successful trace: model_response -> lookup -> model_response -> final. Ambiguous questions clarify. Observe that the offline backend is a scripted test double (keyword routing), not LLM intelligence; offline input/output token counts are null.

## Optional live models
Only use synthetic prompts; live calls can incur charges. Set OPENAI_API_KEY or ANTHROPIC_API_KEY securely in your local shell or secret manager. Configure real models accessible to your own account. Do not commit secrets or use workplace/customer data.
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-live.txt
export OPENAI_MODEL="your-accessible-model-id"
export ANTHROPIC_MODEL="your-accessible-model-id"
python agent.py --provider openai "How do I reset my password?"
python agent.py --provider anthropic "How do I reset my password?"
```
Both share the exact instruction text, state schema, validation, policy data, step budget and tool budget. No temperature/top-p parameter is forced because availability is model-dependent. 256 nominal output tokens per turn; some models can exhaust this budget or refuse, which must be treated as failure. SDK version ranges are not a locked, tested compatibility matrix. Live calls are not tested here. No automatic retries; model errors terminate the lab.

## CHECK
The model is not authorized to reset passwords, choose the tenant, or execute arbitrary functions. Final responses use the observed fixture, not model-generated policy text.
- Inspect event traces and explain each state transition.
- Run tests for duplicate JSON fields, invalid actions, tenant tampering, missing evidence, repeating tool calls, deadlines and tool/step budgets.
- Independent assignment: implement a separate transient-error retry policy with at most one retry per request, using injectable sleep and a fake clock. Retry only explicitly categorized transient upstream errors, never validation/authorization failures. Respect the total deadline. Add tests for transient recovery, permanent error, and exhausted deadline. Do not retry side-effecting tools.
- Optionally implement native tool calling adapters for both providers after verifying model-specific API support.

## Limitations
Read-only synthetic fixtures, no external databases, no persistent memory or real auth integration. Demo tenant selection is fixed in the CLI; in production derive it from authenticated identity and enforce ACLs. Even a valid lookup can be semantically irrelevant; no independent intent relevance classifier exists. No provider token counting before invocation; byte limits and per-turn generation caps are illustrative, not full token/cost budgets. Deadline checks occur before and after model calls; SDK timeout is 10 seconds, no forcibly cancelled in-flight calls. No true circuit breaker or multi-request service state; the repetition guard and budgets are per run. Missing/invalid credentials fail at backend creation; live API calls have not been tested. Model output is rejected, not retried, on schema or business validation errors.

References:
- https://developers.openai.com/api/docs/guides/function-calling
- https://developers.openai.com/api/docs/guides/structured-outputs
- https://platform.claude.com/docs/en/about-claude/model-deprecations
