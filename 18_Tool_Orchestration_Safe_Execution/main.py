import argparse
import json
from orchestration import (ALL_SCOPES, Budget, Fixtures, Principal, Request,
                           ScriptedRouter, TicketStore, run)
from providers import OpenAIRouter, ClaudeRouter


def main():
    p = argparse.ArgumentParser(description="Day 18 synthetic VPN workflow")
    p.add_argument("--intent", choices=["status","triage","ambiguous"], default="triage")
    p.add_argument("--strategy", choices=["rule","hybrid","llm"], default="hybrid")
    p.add_argument("--provider", choices=["scripted","openai","claude"], default="scripted")
    p.add_argument("--scripted-route", choices=["status","triage","review"], default="triage")
    p.add_argument("--scenario", choices=["healthy","locked","outage","retry","fallback",
                                         "stale","unavailable","denied","malformed","duplicate","timeout"],
                   default="healthy")
    p.add_argument("--create-ticket", action="store_true")
    p.add_argument("--approve", action="store_true", help="local demo approval only")
    p.add_argument("--uncertain", action="store_true")
    p.add_argument("--request-id", default="demo-001")
    p.add_argument("--db", default="demo_tickets.sqlite3")
    p.add_argument("--employee", default="emp-001")
    p.add_argument("--deny-write", action="store_true")
    p.add_argument("--budget", type=int, default=12)
    p.add_argument("--deadline", type=float, default=5)
    args = p.parse_args()
    req = Request(args.employee, args.intent, args.request_id, args.create_ticket)
    principal = Principal("emp-001", ALL_SCOPES - {"ticket:write"} if args.deny_write else ALL_SCOPES)
    budget = Budget(args.budget, args.deadline)
    router = {
        "scripted":lambda:ScriptedRouter(args.scripted_route),
        "openai":OpenAIRouter,
        "claude":ClaudeRouter
    }[args.provider]()
    store = TicketStore(args.db) if args.create_ticket and args.approve else None
    result = run(req, principal, Fixtures(args.scenario), budget, strategy=args.strategy,
                 router=router, store=store, approved=args.approve, uncertain=args.uncertain)
    print(json.dumps(result, indent=2))
    return 1 if result["state"] in {"blocked","pending_reconciliation"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
