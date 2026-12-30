"""Tool registry and local synthetic action gateway. No real integration"""

from __future__ import annotations
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from hashlib import sha256
import json
import re
import sqlite3
from uuid import uuid4


def schema(fields):
    return {
        "type":"object",
        "properties":{
            k:{"type":"string"} for k in fields
        },
        "required":list(fields),
        "additionalProperties":False
    }


TOOLS = {
    "check_vpn_status": {
        "description":"Read synthetic VPN service health.",
        "schema":schema(()),
        "risk":"read"
    },
    "get_policy": {
        "description":"Read a synthetic policy; topic must be vpn or remote_work.",
        "schema":schema(("topic",)),
        "risk":"read"
    },
    "multiply": {
        "description":"Multiply two bounded decimal strings a and b; no code execution.",
        "schema":schema(("a","b")),
        "risk":"compute"
    },
    "create_support_ticket": {
        "description":"Request creation of a LOCAL SYNTHETIC VPN support ticket. Category must be vpn; summary must match approved request.",
        "schema":schema(("category","summary")),
        "risk":"write"
    },
}

POLICIES={
    "vpn":("IT-001:v3","Use a managed device and approved VPN client."),
    "remote_work":("HR-002:v2","Remote work requires manager approval.")
}

def canonical(args):
    return json.dumps(args,sort_keys=True,separators=(",",":"),ensure_ascii=True)


def fingerprint(args):
    return sha256(canonical(args).encode()).hexdigest()


@dataclass(frozen=True)
class Principal:
    tenant: str
    user: str
    may_create: bool = True


@dataclass(frozen=True)
class Approval:
    """Trusted host grant, never a model argument; educational fixture."""
    principal: Principal
    tool: str
    request_id: str
    args_hash: str


def approve(principal, request_id, args):
    return Approval(principal,"create_support_ticket",request_id,fingerprint(args))


class TicketStore:
    def __init__(self, path=":memory:"):
        self.db=sqlite3.connect(path,timeout=5)
        self.db.execute("""CREATE TABLE IF NOT EXISTS tickets (
          tenant TEXT NOT NULL, user_id TEXT NOT NULL, request_id TEXT NOT NULL,
          args_hash TEXT NOT NULL, ticket_id TEXT NOT NULL UNIQUE, summary TEXT NOT NULL,
          PRIMARY KEY(tenant,user_id,request_id))""")
        self.db.commit()

    def create(self, principal, request_id, args):
        digest=fingerprint(args)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT args_hash,ticket_id FROM tickets WHERE tenant=? AND user_id=? AND request_id=?",
                                (principal.tenant,principal.user,request_id)).fetchone()
            if row:
                if row[0]!=digest:
                    return {
                        "ok":False,
                        "error":"idempotency_conflict"
                    }
                return {
                    "ok":True,
                    "ticket_id":row[1],
                    "status":"created",
                    "replayed":True
                }
            tid="LOCAL-"+uuid4().hex
            self.db.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?)",
                (principal.tenant,principal.user,request_id,digest,tid,args["summary"]))
            return {
                "ok":True,
                "ticket_id":tid,
                "status":"created",
                "replayed":False
            }

    def count(self):
        return self.db.execute("SELECT count(*) FROM tickets").fetchone()[0]

    def close(self):
        self.db.close()


def valid_ticket(args):
    return args["category"]=="vpn" and 1<=len(args["summary"])<=120 and bool(args["summary"].strip())


@dataclass
class Gateway:
    principal: Principal
    request_id: str
    store: TicketStore
    approval: Approval | None = None
    max_calls: int = 5
    attempts: int = field(default=0,init=False)
    events: list = field(default_factory=list,init=False)

    def __post_init__(self):
        if type(self.max_calls) is not int or not 1<=self.max_calls<=20:
            raise ValueError("invalid tool budget")
        if type(self.request_id) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",self.request_id):
            raise ValueError("invalid request id")

    def execute(self,name,args):
        if self.attempts>=self.max_calls:
            return {
                "ok":False,
                "error":"tool_budget_exhausted"
            }
        self.attempts+=1
        safe_name=name if type(name) is str and name in TOOLS else "unregistered"
        if safe_name=="unregistered":
            result={
                "ok":False,
                "error":"tool_not_allowed"
            }
        elif type(args) is not dict or set(args)!=set(TOOLS[name]["schema"]["required"]) or any(type(v) is not str or len(v)>120 for v in args.values()):
            result={
                "ok":False,
                "error":"invalid_arguments"
            }
        else:
            result=self._dispatch(name,args)
        self.events.append({
            "tool":safe_name,
            "outcome":"ok" if result["ok"] else result["error"]
        })
        return result

    def _dispatch(self,name,args):
        if name=="check_vpn_status":
            return {
                "ok":True,
                "source":"MONITOR:VPN",
                "status":"healthy",
                "synthetic":True
            }
        if name=="get_policy":
            entry=POLICIES.get(args["topic"])
            return {
                "ok":True,
                "source":entry[0],
                "text":entry[1]} if entry else {"ok":False,"error":"policy_not_found"}
        if name=="multiply":
            # No eval, shell, arbitrary expressions or unbounded decimal inputs.
            if not all(re.fullmatch(r"-?\d{1,12}(?:\.\d{1,6})?",args[x]) for x in ("a","b")):
                return {
                    "ok":False,
                    "error":"invalid_decimal"
                }
            with localcontext() as ctx:
                ctx.prec=40
                value=Decimal(args["a"])*Decimal(args["b"])
            return {
                "ok":True,
                "value":format(value,"f")
            }
        if not valid_ticket(args):
            return {
                "ok":False,
                "error":"invalid_ticket"
            }
        if not self.principal.may_create:
            return {
                "ok":False,
                "error":"permission_denied"
            }
        if self.approval!=approve(self.principal,self.request_id,args):
            return {
                "ok":False,
                "error":"approval_required_or_mismatch"
            }
        try:
            result=self.store.create(self.principal,self.request_id,args)
            return {**result,"synthetic":True} if result["ok"] else result
        except sqlite3.Error:
            return {
                "ok":False,
                "error":"storage_failure"
            }
