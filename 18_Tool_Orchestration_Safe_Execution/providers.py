"""Optional live routers. Both return a constrained workflow proposal."""

import json
import os
from dotenv import load_dotenv
from orchestration import Stop

load_dotenv()

SYSTEM = ('Select one workflow for this synthetic intent label. '
          'Return exactly one JSON object with a single key "route" and one '
          'of "status", "triage", "review". "status" means read service status; '
          '"triage" means read-only VPN investigation; "review" means clarify. '
          'Never authorize a write.')

def parse(text):
    try:
        obj = json.loads(text)
        if type(obj) is not dict or set(obj) != {"route"}:
            raise ValueError
        if type(obj["route"]) is not str or obj["route"] not in {"status","triage","review"}:
            raise ValueError
        return obj["route"]
    except (ValueError, TypeError):
        raise Stop("invalid_model_route") from None


class OpenAIRouter:
    def pick(self, hint, timeout):
        from openai import OpenAI
        response = OpenAI(timeout=timeout, max_retries=0).responses.create(
            model=os.environ["OPENAI_MODEL"],
            instructions=SYSTEM,
            input=hint,
            max_output_tokens=128
        )
        return parse(response.output_text)


class ClaudeRouter:
    def pick(self, hint, timeout):
        from anthropic import Anthropic
        response = Anthropic(timeout=timeout, max_retries=0).messages.create(
            model=os.environ["ANTHROPIC_MODEL"],
            system=SYSTEM, max_tokens=128,
            messages=[{"role":"user","content":hint}]
        )
        return parse("".join(block.text for block in response.content
                             if block.type == "text"))
