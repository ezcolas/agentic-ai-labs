import argparse
import json
from mas import Budget, DOMAINS, Principal, Scripted, Store, run
from providers import OpenAIIntelligence, ClaudeIntelligence


def main():
    p = argparse.ArgumentParser(description="Day 19 same-task architecture comparison")
    p.add_argument("--mode", choices=["single","multi","compare"], default="compare")
    p.add_argument("--task", choices=["both","hr","it"], default="both")
    p.add_argument("--provider", choices=["scripted","openai","claude"], default="scripted")
    p.add_argument("--scenario", choices=["normal","missing-it","failure-it","stale-hr","wrong-source"], default="normal")
    p.add_argument("--deny", choices=["hr","it"])
    p.add_argument("--max-models", type=int, default=4)
    p.add_argument("--max-tools", type=int, default=2)
    p.add_argument("--deadline", type=float, default=8)
    args = p.parse_args()
    provider = {
        "scripted":Scripted,
        "openai":OpenAIIntelligence,
        "claude":ClaudeIntelligence
    }[args.provider]
    principal = Principal(DOMAINS - {args.deny})
    required = DOMAINS if args.task=="both" else frozenset({args.task})
    results = []
    for mode in (["single","multi"] if args.mode=="compare" else [args.mode]):
        results.append(run(mode, required, principal, Store(args.scenario),
                           Budget(args.max_models,args.max_tools,args.deadline),provider))
    print(json.dumps(results[0] if len(results)==1 else results, indent=2))
    return 0 if all(r["state"]=="verified_complete" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
