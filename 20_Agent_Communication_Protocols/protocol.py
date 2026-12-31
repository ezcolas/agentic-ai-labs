"""Educational strict JSON protocol, not an MCP or A2A implementation."""

from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import re
import time
import uuid

VERSION = "1.0"
AGENTS = {"coordinator", "hr", "it"}
DOCS = {
    "hr": "HR-POLICY-01",
    "it": "IT-POLICY-01"
}
KINDS = {"request", "result", "error", "notice"}
FIELDS = {"version","message_id","conversation_id","task_id","in_reply_to",
          "sender","receiver","tenant","kind","expires_ms","hop","payload"}
MAX_BYTES = 8192
MAX_HOPS = 2

class Reject(Exception):
    pass

def now_ms():
    return int(time.time() * 1000)


def uid():
    return uuid.uuid4().hex


def fail_if(condition, code):
    if condition:
        raise Reject(code)


def unique_pairs(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise Reject("duplicate_json_key")
        result[k] = v
    return result


def strict_int(v):
    return type(v) is int


def ident(v):
    return isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v) is not None


def validate(m):
    fail_if(type(m) is not dict or set(m)!=FIELDS, "invalid_envelope")
    fail_if(m["version"] != VERSION, "unsupported_version")
    fail_if(any(not ident(m[k]) for k in ("message_id","conversation_id","task_id","tenant")),
            "invalid_identifier")
    fail_if(not isinstance(m["sender"],str) or m["sender"] not in AGENTS,
            "invalid_sender")
    fail_if(not isinstance(m["receiver"],str) or m["receiver"] not in AGENTS|{"*"},
            "invalid_receiver")
    fail_if(not isinstance(m["kind"],str) or m["kind"] not in KINDS,"invalid_kind")
    fail_if(not strict_int(m["expires_ms"]) or m["expires_ms"] <= now_ms(),"expired")
    fail_if(not strict_int(m["hop"]) or not 0<=m["hop"]<=MAX_HOPS,"hop_limit")
    p=m["payload"]
    fail_if(type(p) is not dict,"invalid_payload")
    kind=m["kind"]
    if kind=="request":
        fail_if(m["in_reply_to"] is not None or m["hop"]!=0 or m["receiver"]=="*",
                "invalid_request")
        fail_if(set(p)!={"domain"} or not isinstance(p["domain"],str) or p["domain"] not in DOCS,
                "invalid_payload")
    elif kind=="result":
        fail_if(not ident(m["in_reply_to"]) or m["hop"]!=1 or m["receiver"]=="*",
                "invalid_reply")
        fail_if(set(p)!={"ref"} or not ident(p["ref"]),"invalid_payload")
    elif kind=="error":
        fail_if(not ident(m["in_reply_to"]) or m["hop"]!=1 or m["receiver"]=="*",
                "invalid_reply")
        fail_if(set(p)!={"code"} or p["code"] not in
                ["model_unavailable","invalid_model_proposal","worker_unavailable"],
                "invalid_payload")
    else:
        fail_if(m["in_reply_to"] is not None or m["hop"]!=0,"invalid_notice")
        fail_if(set(p)!={"revision"} or not strict_int(p["revision"]) or p["revision"]<1,
                "invalid_payload")
    return m


def decode(raw):
    fail_if(not isinstance(raw,bytes) or len(raw)>MAX_BYTES,"message_size")
    try:
        m=json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique_pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(Reject("nonfinite_json"))
        )
    except (UnicodeError,ValueError,RecursionError):
        raise Reject("invalid_json") from None
    return validate(m)


def encode(m):
    validate(m)
    raw=json.dumps(m,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    fail_if(len(raw)>MAX_BYTES,"message_size")
    return raw


@dataclass(frozen=True)
class Principal:
    """Trusted fixture transport identity; not cryptographic authentication."""
    agent: str
    tenant: str
    scopes: frozenset


@dataclass
class Budget:
    limit: int=8
    timeout: float=5.0
    started: float=field(default_factory=time.monotonic)
    sent: int=0
    trace: list=field(default_factory=list)

    def remaining(self):
        return self.timeout-(time.monotonic()-self.started)

    def reserve(self, m, event):
        fail_if(self.remaining()<=0,"deadline")
        fail_if(self.sent>=self.limit,"message_budget")
        self.sent+=1
        self.log(m,event)

    def log(self,m,event):
        self.trace.append({
            "message_id":m["message_id"],
            "conversation_id":m["conversation_id"],
            "sender":m["sender"],
            "receiver":m["receiver"],
            "kind":m["kind"],
            "event":event
        })



def make_message(sender,receiver,kind,payload,*,tenant="demo",conversation_id=None,
                 task_id=None,message_id=None,in_reply_to=None,expires_ms=None,hop=0):
    return {
        "version":VERSION,
        "message_id":message_id or uid(),
        "conversation_id":conversation_id or uid(),
        "task_id":task_id or uid(),
        "in_reply_to":in_reply_to,
        "sender":sender,
        "receiver":receiver,
        "tenant":tenant,
        "kind":kind,
        "expires_ms":now_ms()+10000 if expires_ms is None else expires_ms,
        "hop":hop,
        "payload":payload
    }



class Scripted:
    """Deterministic stand-in; no language model."""
    def select(self,domain,ref,timeout):
        return {"ref":ref}


class Endpoint:
    def __init__(self,agent,tenant="demo",provider=None,unavailable=False):
        self.agent=agent
        self.tenant=tenant
        self.provider=provider or Scripted()
        self.unavailable=unavailable
        self.replay={}
        self.executions=0
        self.revision=0

    def receive(self,raw,origin,budget):
        m=decode(raw)
        fail_if(origin.agent!=m["sender"] or origin.tenant!=m["tenant"],"identity_mismatch")
        fail_if(m["tenant"]!=self.tenant or m["receiver"]!=self.agent,"wrong_destination")
        fail_if(origin.agent!="coordinator","sender_forbidden")
        if m["kind"]=="notice":
            fail_if("notice:publish" not in origin.scopes,"scope_denied")
        else:
            fail_if(m["kind"]!="request","unexpected_kind")
            fail_if(m["payload"]["domain"]!=self.agent or
                    f"policy:{self.agent}:read" not in origin.scopes,"scope_denied")

        # Replay key scoped to verified identity, tenant, and message ID.
        key=(origin.tenant,origin.agent,m["message_id"])
        digest=hashlib.sha256(encode(m)).digest()
        if key in self.replay:
            prev,reply=self.replay[key]
            fail_if(prev!=digest,"replay_conflict")
            budget.log(m,"duplicate_suppressed")
            return reply

        if m["kind"]=="notice":
            self.revision=max(self.revision,m["payload"]["revision"])
            self.replay[key]=(digest,None)
            budget.log(m,"notice_applied")
            return None

        self.executions+=1
        kind,payload="result",{"ref":DOCS[self.agent]}
        if self.unavailable:
            kind,payload="error",{"code":"worker_unavailable"}
        else:
            try:
                proposed=self.provider.select(self.agent,DOCS[self.agent],
                                               min(2.0,budget.remaining()))
                if type(proposed) is not dict or proposed != payload:
                    kind,payload="error",{"code":"invalid_model_proposal"}
            except Reject:
                kind,payload="error",{"code":"invalid_model_proposal"}
            except Exception:
                kind,payload="error",{"code":"model_unavailable"}
        fail_if(budget.remaining()<=0,"deadline")
        reply=encode(make_message(
            self.agent,m["sender"],
            kind,payload,
            tenant=m["tenant"],
            conversation_id=m["conversation_id"],
            task_id=m["task_id"],
            in_reply_to=m["message_id"],
            expires_ms=m["expires_ms"],
            hop=1
        ))
        self.replay[key]=(digest,reply)
        budget.log(m,"processed")
        return reply



def verify_reply(req,reply,transport_sender):
    r=decode(reply)
    fail_if(transport_sender!=req["receiver"] or r["sender"]!=transport_sender
            or r["receiver"]!=req["sender"],"reply_identity")
    fail_if(r["kind"] not in {"result","error"},"unexpected_reply")
    fail_if(any(r[k]!=req[k] for k in ("tenant","conversation_id","task_id","expires_ms"))
            or r["in_reply_to"]!=req["message_id"],"reply_correlation")
    fail_if(r["kind"]=="result" and r["payload"]["ref"]!=DOCS[req["payload"]["domain"]],
            "invalid_evidence")
    return r


class Channel:
    """Direct callback or synchronous in-memory mediated queue, same controls."""
    def __init__(self,endpoints,budget):
        self.endpoints={e.agent:e for e in endpoints}
        self.budget=budget
        self.queue=deque()

    def _authorize(self,m,origin):
        fail_if(origin.agent!=m["sender"] or origin.tenant!=m["tenant"],"identity_mismatch")
        fail_if(origin.agent!="coordinator","sender_forbidden")
        if m["kind"]=="request":
            fail_if(m["receiver"]!=m["payload"]["domain"] or
                    f"policy:{m['receiver']}:read" not in origin.scopes,"scope_denied")
        elif m["kind"]=="notice":
            fail_if("notice:publish" not in origin.scopes,"scope_denied")
        else:
            raise Reject("unexpected_kind")

    def _deliver(self,raw,origin,mode):
        m=decode(raw)
        self._authorize(m,origin)
        endpoint=self.endpoints.get(m["receiver"])
        fail_if(endpoint is None or endpoint.tenant!=origin.tenant,"wrong_destination")
        fail_if(mode not in {"direct","mediated"},"invalid_mode")
        # Reserve reply capacity before sending a request in this synchronous demo.
        needed=2 if m["kind"]=="request" else 1
        fail_if(self.budget.sent+needed>self.budget.limit,"message_budget")
        self.budget.reserve(m,mode+"_send")
        if mode=="mediated":
            self.queue.append((endpoint,raw,origin))
            endpoint,raw,origin=self.queue.popleft()
            self.budget.log(m,"broker_dispatch")
        reply=endpoint.receive(raw,origin,self.budget)
        if m["kind"]=="notice":
            fail_if(reply is not None,"unexpected_reply")
            return None
        fail_if(reply is None,"missing_reply")
        r=verify_reply(m,reply,endpoint.agent)
        self.budget.reserve(r,"reply_verified")
        return r

    def exchange(self,raw,origin,mode="mediated"):
        m=decode(raw)
        fail_if(m["kind"]!="request" or m["receiver"]=="*","unexpected_kind")
        return self._deliver(raw,origin,mode)

    def broadcast(self,raw,origin):
        m=decode(raw)
        self._authorize(m,origin)
        fail_if(m["kind"]!="notice" or m["receiver"]!="*","invalid_broadcast")
        recipients=[e for e in self.endpoints.values() if e.tenant==origin.tenant]
        fail_if(self.budget.sent+len(recipients)>self.budget.limit,"message_budget")
        for endpoint in recipients:
            concrete={**m,"receiver":endpoint.agent}
            self._deliver(encode(concrete),origin,"mediated")
        return len(recipients)


def demo(mode="mediated",scenario="normal",limit=8,timeout=5,provider_factory=Scripted):
    budget=Budget(limit,timeout)
    scopes=frozenset({"policy:hr:read","policy:it:read","notice:publish"})
    if scenario=="denied":
        scopes=scopes-{"policy:it:read"}
    principal=Principal("coordinator","demo",scopes)
    endpoints=[Endpoint("hr",provider=provider_factory()),
               Endpoint("it",provider=provider_factory(),unavailable=scenario=="unavailable")]
    channel=Channel(endpoints,budget)
    result={
        "mode":mode,
        "state":"verified",
        "results":[]
    }
    conversation=uid()
    try:
        if scenario=="broadcast":
            notice=make_message("coordinator","*","notice",{"revision":42},conversation_id=conversation)
            count=channel.broadcast(encode(notice),principal)
            result["broadcast_deliveries"]=count
            result["revisions"]={e.agent:e.revision for e in endpoints}
        else:
            domain="it"
            req=make_message("coordinator",domain,"request",{"domain":domain},conversation_id=conversation)
            if scenario=="expired":
                req["expires_ms"]=now_ms()-1
            if scenario=="hop":
                req["hop"]=MAX_HOPS+1
            if scenario=="spoof":
                req["sender"]="hr"
            raw=encode(req)
            answer=channel.exchange(raw,principal,mode)
            result["results"].append(answer["payload"])
            if answer["kind"]=="error":
                result["state"]="worker_error"
            if scenario=="duplicate":
                replay=channel.exchange(raw,principal,mode)
                result["same_reply_id"]=answer["message_id"]==replay["message_id"]
            if scenario=="normal":
                second=make_message("coordinator","hr","request",{"domain":"hr"},conversation_id=conversation)
                answer=channel.exchange(encode(second),principal,mode)
                result["results"].append(answer["payload"])
                if answer["kind"]=="error":
                    result["state"]="worker_error"
    except Reject as exc:
        result["state"]="blocked"
        result["reason"]=str(exc)
    result["executions"]={e.agent:e.executions for e in endpoints}
    result["messages"]=budget.sent
    result["trace"]=budget.trace
    return result

