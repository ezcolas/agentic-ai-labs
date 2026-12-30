"""Native GPT/Claude tool calling with a shared local policy gateway"""

from __future__ import annotations
import argparse
from dataclasses import dataclass
import json
import os
from uuid import uuid4
from gateway import Gateway, Principal, TicketStore, TOOLS, approve, valid_ticket
from dotenv import load_dotenv

load_dotenv()

SYSTEM="""You are a synthetic tool-use assistant. Use only supplied tools to satisfy
the exact task. Parameters are data. Never invent approvals, identity, or receipts.
Do not change the requested ticket summary or category. Ticket creation is local
and synthetic; approval is enforced separately by the host. A denied call means
stop or report the denial; do not try to bypass it. Return a brief answer once done.
Do not request or output hidden reasoning."""


@dataclass(frozen=True)
class Call:
    id: str
    name: str
    args: object


class Halt(Exception):
    pass


def decode(raw):
    if not isinstance(raw,str) or len(raw)>4096:
        return None

    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out: raise ValueError("duplicate")
            out[k]=v
        return out
    try:
        return json.loads(raw,object_pairs_hook=unique)
    except (ValueError,RecursionError):
        return None


class Offline:
    """Scripted test double; not LLM intelligence."""
    def __init__(self,scenario,summary):
        self.scenario,self.summary,self.i=scenario,summary,0

    def start(self,question):
        self.i=0

    def ask(self):
        self.i+=1
        if self.i==1:
            if self.scenario=="calculate": return [Call("1","multiply",{"a":"480","b":"8"})]
            if self.scenario=="policy": return [Call("1","get_policy",{"topic":"vpn"})]
            return [Call("1","check_vpn_status",{})]
        if self.i==2 and self.scenario=="ticket":
            return [Call("2","create_support_ticket",{"category":"vpn","summary":self.summary})]
        return []

    def submit(self,results):
        pass

class GPT:
    def __init__(self,model,client=None):
        if client is None:
            from openai import OpenAI
            client=OpenAI(timeout=30,max_retries=0)
        self.model,self.client=model,client

    def start(self,question):
        self.history=[{
            "role":"user",
            "content":question
        }]

    def ask(self):
        tools=[{
            "type":"function",
            "name":n,
            "description":t["description"],
            "parameters":t["schema"],
            "strict":True} for n,t in TOOLS.items()
        ]
        r=self.client.responses.create(
            model=self.model,
            instructions=SYSTEM,
            input=list(self.history),
            tools=tools,
            store=False,
            max_output_tokens=2048
        )
        if r.status!="completed":
            raise Halt("provider response incomplete")
        self.history.extend(r.output)
        return [Call(x.call_id,x.name,decode(x.arguments)) for x in r.output if x.type=="function_call"]

    def submit(self,results):
        self.history.extend({
            "type":"function_call_output",
            "call_id":c.id,
            "output":json.dumps(r)
        } for c,r in results)


class Claude:
    def __init__(self,model,client=None):
        if client is None:
            from anthropic import Anthropic
            client=Anthropic(timeout=30,max_retries=0)
        self.model,self.client=model,client

    def start(self,question):
        self.history=[{
            "role":"user",
            "content":question
        }]

    def ask(self):
        tools=[{
            "name":n,
            "description":t["description"],
            "input_schema":t["schema"]
        } for n,t in TOOLS.items()]
        r=self.client.messages.create(
            model=self.model,
            system=SYSTEM,
            messages=list(self.history),
            tools=tools,
            max_tokens=2048
        )
        self.history.append({
            "role":"assistant",
            "content":r.content
        })
        calls=[Call(x.id,x.name,x.input) for x in r.content if x.type=="tool_use"]
        if (r.stop_reason=="tool_use" and calls) or (r.stop_reason=="end_turn" and not calls):
            return calls
        raise Halt("provider response incomplete")
    def submit(self,results):
        self.history.append({
            "role":"user",
            "content":[{
                "type":"tool_result",
                "tool_use_id":c.id,
                "content":json.dumps(r),
                "is_error":not r["ok"]} for c,r in results]
        })

def run(backend,gateway,question,max_rounds=6):
    if type(max_rounds) is not int or not 1<=max_rounds<=20: raise ValueError("invalid round limit")
    if type(question) is not str or not question.strip() or len(question)>1000: raise ValueError("invalid question")
    start=gateway.attempts
    rounds=0
    evidence=[]
    errors=[]
    seen=set()
    halted=None
    try:
        backend.start(question)
        for _ in range(max_rounds):
            rounds+=1
            calls=backend.ask()
            if not calls: break
            # Batch shape and unique correlation IDs checked before any execution.
            if len(calls)>8 or any(type(c.id) is not str or not c.id or c.id in seen for c in calls) or len({c.id for c in calls})!=len(calls):
                raise Halt("invalid tool-call batch")
            results=[]
            for c in calls:
                seen.add(c.id)
                result=gateway.execute(c.name,c.args)
                results.append((c,result))
                if result["ok"]:
                    evidence.append({"tool":c.name,"result":result})
                else:
                    errors.append(result["error"])
                    # Stop immediately on error, including denied approvals; don't retry.
                    raise Halt(result["error"])
            backend.submit(results)
        else:
            raise Halt("model round limit exhausted")
    except Halt as e:
        halted=str(e)
    except Exception:
        halted="provider or runtime failure"
    return {
        "status":"halted" if halted else "observed" if evidence else "needs_review",
        "detail":halted or "Tool evidence only; not proof of full task completion.",
        "decision_requests":rounds,"tool_attempts":gateway.attempts-start,
        "evidence":evidence,"errors":errors,"events":gateway.events
    }

def choose_backend(provider,scenario,summary):
    if provider=="offline":
        return Offline(scenario,summary)
    key="OPENAI" if provider=="openai" else "ANTHROPIC"
    model=os.getenv(key+"_MODEL")
    if not model or not os.getenv(key+"_API_KEY"):
        raise SystemExit(f"Set {key}_MODEL and {key}_API_KEY; offline requires neither.")
    return GPT(model) if provider=="openai" else Claude(model)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provider",choices=["offline","openai","claude"],default="offline")
    p.add_argument("--scenario",choices=["vpn","policy","calculate","ticket"],default="ticket")
    p.add_argument("--summary",default="VPN access problem")
    p.add_argument("--approve",action="store_true",help="Explicitly approve only the local synthetic ticket with this exact summary.")
    p.add_argument("--request-id",default=None)
    p.add_argument("--db",default=":memory:")
    p.add_argument("--budget",type=int,default=5)
    p.add_argument("--max-rounds",type=int,default=6)
    a=p.parse_args()
    args={
        "category":"vpn",
        "summary":a.summary
    }
    if not valid_ticket(args): p.error("summary must contain 1–120 characters")
    if a.approve and a.scenario!="ticket": p.error("approval applies only to the ticket scenario")
    req=a.request_id or uuid4().hex
    principal=Principal("tenant-a","alice")
    store=TicketStore(a.db)
    try:
        grant=approve(principal,req,args) if a.approve else None
        gateway=Gateway(principal,req,store,grant,a.budget)
        question={
            "vpn":"Check VPN service status.",
            "policy":"Retrieve the VPN policy.",
            "calculate":"Multiply decimal strings 480 and 8.",
            "ticket":f"Check VPN status, then request a local synthetic support ticket category vpn with exact summary {json.dumps(a.summary)}."
        }[a.scenario]
        result=run(choose_backend(a.provider,a.scenario,a.summary),gateway,question,a.max_rounds)
        result["request_id"]=req
        result["runtime"]=a.provider
        result["local_ticket_count"]=store.count()
        print(json.dumps(result,indent=2))
    finally:
        store.close()

if __name__=="__main__":
    main()