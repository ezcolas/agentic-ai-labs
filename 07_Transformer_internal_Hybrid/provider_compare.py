"""Optional live provider experiment. No API calls in offline mode.
Select models available to your account through environment variables.
Only synthetic text should be used. Real API calls may incur charges.
"""
from dataclasses import dataclass, asdict
import argparse
import json
import os

from dotenv import load_dotenv
load_dotenv()

PROMPT = "In one sentence, explain why employee policy answers should cite verified sources."
OUTPUT_BUDGET = 128

@dataclass
class Result:
    provider: str
    model: str
    text: str
    input_tokens: int | None
    output_tokens: int | None
    input_cached_tokens: int | None = None
    cache_creation_input_tokens: int | None = None

def require(name):
    if not os.environ.get(name):
        raise RuntimeError(f"Set {name} before choosing live mode.")
    return os.environ[name]

def run_openai(prompt=PROMPT):
    from openai import OpenAI
    model = require("OPENAI_MODEL")
    client = OpenAI(api_key=require("OPENAI_API_KEY"), timeout=30, max_retries=0)
    r = client.responses.create(model=model, input=prompt, max_output_tokens=OUTPUT_BUDGET, store=False)
    usage = r.usage
    cached = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None)
    return Result("openai", r.model, r.output_text, getattr(usage,"input_tokens",None),
                  getattr(usage,"output_tokens",None), cached)

def run_anthropic(prompt=PROMPT):
    from anthropic import Anthropic
    model = require("ANTHROPIC_MODEL")
    client = Anthropic(api_key=require("ANTHROPIC_API_KEY"), timeout=30, max_retries=0)
    r = client.messages.create(model=model, max_tokens=OUTPUT_BUDGET,
                               messages=[{"role":"user","content":prompt}])
    text = "".join(b.text for b in r.content if b.type == "text")
    return Result("anthropic", r.model, text, r.usage.input_tokens, r.usage.output_tokens,
                  getattr(r.usage,"cache_read_input_tokens",None),
                  getattr(r.usage,"cache_creation_input_tokens",None))

def offline():
    return Result("scripted-tests-double", "none", "Verified sources support auditability.", None, None)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--provider", choices=["offline","openai","anthropic"], default="offline")
    args = p.parse_args()
    result = {"offline":offline,"openai":run_openai,"anthropic":run_anthropic}[args.provider]()
    print(json.dumps(asdict(result), indent=2))

if __name__ == "__main__":
    main()
