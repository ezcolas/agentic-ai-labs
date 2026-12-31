import argparse,json
from protocol import demo,Scripted
from providers import GPT,Claude


def main():
    p=argparse.ArgumentParser(description="Day 20 synthetic agent messaging")
    p.add_argument("--mode",choices=["direct","mediated","compare"],default="compare")
    p.add_argument("--scenario",choices=["normal","broadcast","duplicate","denied","spoof","expired","hop","unavailable"],default="normal")
    p.add_argument("--provider",choices=["scripted","openai","claude"],default="scripted")
    p.add_argument("--limit",type=int,default=8)
    p.add_argument("--deadline",type=float,default=5)
    a=p.parse_args()
    factory={
        "scripted":Scripted,
        "openai":GPT,
        "claude":Claude
    }[a.provider]
    modes=["mediated"] if a.scenario=="broadcast" else (["direct","mediated"] if a.mode=="compare" else [a.mode])
    results=[demo(m,a.scenario,a.limit,a.deadline,factory) for m in modes]
    print(json.dumps(results[0] if len(results)==1 else results,indent=2))
    return 0 if all(r["state"]=="verified" for r in results) else 1


if __name__=="__main__":
    raise SystemExit(main())
