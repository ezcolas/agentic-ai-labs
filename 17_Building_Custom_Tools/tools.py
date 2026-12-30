"""Custom tools: strict contracts, synthetic HTTP/SQL adapters, read-only gateway."""

from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json,re,sqlite3
from threading import Thread
from time import perf_counter
from urllib.parse import urlencode,urlsplit,parse_qs

MAX_BODY = 4096

class ToolError(Exception):
    def __init__(self,code,retryable=False):
        self.code,self.retryable=code,retryable
        super().__init__(code)

@dataclass(frozen=True)
class Principal:
    tenant:str
    user:str
    scopes:frozenset[str]


DEMO=Principal("tenant-a","alice",frozenset(
    {
        "equipment:read",
        "policy:read",
        "compute"
    }
))

INVENTORY={
     "EQ-100":{
         "tenant":"tenant-a",
         "owner":"alice",
         "equipment_id":"EQ-100",
         "status":"ready",
         "version":"v1"
     },
     "EQ-101":{
         "tenant":"tenant-a",
         "owner":"bob",
         "equipment_id":"EQ-101",
         "status":"pending",
         "version":"v1"
     },
     "EQ-200":{
         "tenant":"tenant-b",
         "owner":"alice",
         "equipment_id":"EQ-200",
         "status":"pending",
         "version":"v1"
     }
}

def fixture_response(equipment_id,tenant,user):
    row=INVENTORY.get(equipment_id)
    return (
        200,
        dict(row)) if row and (row["tenant"],row["owner"])==(tenant,user) else (404,{"error":"not_found"})


class FixtureHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        u=urlsplit(self.path);q=parse_qs(u.query)
        if u.path!="/inventory/v1/equipment" or set(q)!={"equipment_id"} or len(q["equipment_id"])!=1:
            code,body=400,{"error":"bad_request"}
        else:
            code,body=fixture_response(q["equipment_id"][0],self.headers.get("X-Demo-Tenant"),self.headers.get("X-Demo-User"))
        raw=json.dumps(body).encode();self.send_response(code)
        self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)))
        self.end_headers();self.wfile.write(raw)

    def log_message(self,*args):pass


@contextmanager
def fixture_server(handler=FixtureHandler):
    s=ThreadingHTTPServer(("127.0.0.1",0),handler)
    t=Thread(
        target=s.serve_forever,
        daemon=True);t.start()
    try:yield s.server_port
    finally:s.shutdown();s.server_close();t.join(timeout=3)


def decode_json(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ValueError("duplicate key")
            out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=unique)

class HTTPInventory:
    """Loopback-only, fixed authority, no redirects or proxy; demo headers not authentication."""
    def __init__(self,port):
        if type(port) is not int or not 1<=port<=65535:raise ValueError("invalid port")
        self.port=port

    def fetch(self,equipment_id,principal):
        c=HTTPConnection("127.0.0.1",self.port,timeout=2)
        try:
            c.request(
                "GET","/inventory/v1/equipment?"+urlencode({"equipment_id":equipment_id}),
                          headers={
                              "X-Demo-Tenant":principal.tenant,
                              "X-Demo-User":principal.user
                          }
            )
            r=c.getresponse()
            if r.status!=200:return r.status,None
            if r.getheader("Content-Type","").split(";")[0].strip().lower()!="application/json":
                raise ToolError("INVALID_UPSTREAM_RESPONSE")
            raw=r.read(MAX_BODY+1)
            if len(raw)>MAX_BODY:raise ToolError("UPSTREAM_RESPONSE_TOO_LARGE")
            try:return 200,decode_json(raw.decode("utf-8"))
            except (UnicodeError,ValueError,RecursionError):raise ToolError("INVALID_UPSTREAM_RESPONSE") from None
        except (OSError,HTTPException):raise ToolError("UPSTREAM_UNAVAILABLE",True) from None
        finally:c.close()


class MemoryInventory:
    def fetch(self,equipment_id,principal):
        return fixture_response(equipment_id,principal.tenant,principal.user)


class PolicyRepository:
    def __init__(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE policy(tenant TEXT,topic TEXT,version TEXT,body TEXT,current INTEGER,PRIMARY KEY(tenant,topic,version))")
        self.db.executemany("INSERT INTO policy VALUES (?,?,?,?,?)",[
         ("tenant-a","remote_work","v1","Old remote work policy.",0),
         ("tenant-a","remote_work","v2","Remote work requires documented manager approval.",1),
         ("tenant-a","vpn","v3","Use a managed device and approved VPN client.",1),
         ("tenant-b","remote_work","v9","Tenant B confidential fixture policy.",1)])
        self.db.commit()

    def current(self,tenant,topic):
        rows=self.db.execute("SELECT version,body FROM policy WHERE tenant=? AND topic=? AND current=1",(tenant,topic)).fetchall()
        if not rows:raise ToolError("NOT_FOUND_OR_DENIED")
        if len(rows)!=1:raise ToolError("AMBIGUOUS_POLICY_VERSION")
        return rows[0]

    def close(self):self.db.close()


def schema(fields):
    return {
        "type":"object",
        "properties":{k:{"type":v} for k,v in fields.items()},
        "required":list(fields),
        "additionalProperties":False
    }

def exact(value,fields):
    return type(value) is dict and set(value)==set(fields) and all(type(value[k]) is (str if v=="string" else int) for k,v in fields.items())


@dataclass(frozen=True)
class ToolSpec:
    name:str; description:str; version:str; scope:str; inputs:dict; outputs:dict; handler:object; validate_input:object; validate_output:object
    @property
    def input_schema(self):return schema(self.inputs)
    @property
    def output_schema(self):return schema(self.outputs)


def build_registry(inventory,policies):
    def equipment(a,p):
        code,row=inventory.fetch(a["equipment_id"],p)
        if code in (403,404):raise ToolError("NOT_FOUND_OR_DENIED")
        if code==429:raise ToolError("UPSTREAM_RATE_LIMITED",True)
        if 500<=code<=599:raise ToolError("UPSTREAM_UNAVAILABLE",True)
        if code!=200:raise ToolError("UNEXPECTED_UPSTREAM_STATUS")
        if not exact(row,{
            "tenant":"string",
            "owner":"string",
            "equipment_id":"string",
            "status":"string",
            "version":"string"
        }):
            raise ToolError("INVALID_UPSTREAM_RESPONSE")
        if (row["tenant"],row["owner"],row["equipment_id"])!=(p.tenant,p.user,a["equipment_id"]):raise ToolError("NOT_FOUND_OR_DENIED")
        if row["version"]!="v1":raise ToolError("INVALID_UPSTREAM_RESPONSE")
        return {
            "equipment_id":row["equipment_id"],
            "status":row["status"],
            "source":"inventory-api:v1"
        }

    def policy(a,p):
        v,b=policies.current(p.tenant,a["topic"])
        return {
            "topic":a["topic"],
            "version":v,
            "text":b,
            "source":"policy-db"
        }

    def time_estimate(a,p):
        return {"total_minutes":a["tickets"]*a["minutes_per_ticket"],"unit":"minutes"}
    specs=[
     ToolSpec("get_equipment_status","Retrieve synthetic equipment status for an authorized equipment ID, e.g. EQ-100.","1.0","equipment:read",
       {"equipment_id":"string"},{"equipment_id":"string","status":"string","source":"string"},equipment,
       lambda a:bool(re.fullmatch(r"EQ-\d{3}",a["equipment_id"])),
       lambda d,a:d["equipment_id"]==a["equipment_id"] and d["status"] in ("ready","pending","repair") and d["source"]=="inventory-api:v1"),
     ToolSpec("get_current_policy","Retrieve the current synthetic tenant policy for remote_work or vpn.","1.0","policy:read",
       {"topic":"string"},{"topic":"string","version":"string","text":"string","source":"string"},policy,
       lambda a:a["topic"] in ("remote_work","vpn"),
       lambda d,a:d["topic"]==a["topic"] and bool(re.fullmatch(r"v\d{1,6}",d["version"])) and 0<len(d["text"])<=500 and d["source"]=="policy-db"),
     ToolSpec("calculate_support_time","Calculate total minutes from bounded, nonnegative ticket and minute counts.","1.0","compute",
       {"tickets":"integer","minutes_per_ticket":"integer"},{"total_minutes":"integer","unit":"string"},time_estimate,
       lambda a:0<=a["tickets"]<=100000 and 0<=a["minutes_per_ticket"]<=1440,
       lambda d,a:d["total_minutes"]==a["tickets"]*a["minutes_per_ticket"] and d["unit"]=="minutes")]
    return {s.name:s for s in specs}


@dataclass
class Gateway:
    principal:Principal
    registry:dict
    max_attempts:int=5
    attempts:int=field(default=0,init=False)
    trace:list=field(default_factory=list,init=False)

    def __post_init__(self):
        if type(self.max_attempts) is not int or not 1<=self.max_attempts<=20:raise ValueError("invalid budget")

    def exposed(self):
        return [s for s in self.registry.values() if s.scope in self.principal.scopes]

    def execute(self,name,args):
        if self.attempts>=self.max_attempts:
            return {
                "ok":False,
                "error":{"code":"BUDGET_EXHAUSTED","retryable":False}
            }
        self.attempts+=1;start=perf_counter()
        s=self.registry.get(name) if type(name) is str else None
        try:
            if s is None:raise ToolError("UNKNOWN_TOOL")
            if s.scope not in self.principal.scopes:raise ToolError("PERMISSION_DENIED")
            if not exact(args,s.inputs) or not s.validate_input(args):raise ToolError("INVALID_ARGUMENTS")
            data=s.handler(args,self.principal)
            if not exact(data,s.outputs) or not s.validate_output(data,args):raise ToolError("INVALID_TOOL_OUTPUT")
            result={"ok":True,"tool":s.name,"version":s.version,"data":data}
        except ToolError as e:result={
            "ok":False,
            "error":{"code":e.code,"retryable":e.retryable}
        }
        except Exception:result={
            "ok":False,
            "error":{"code":"TOOL_FAILURE","retryable":False}
        }
        self.trace.append({"tool":s.name if s else "unknown","outcome":"ok" if result["ok"] else result["error"]["code"],
                           "elapsed_ms":round((perf_counter()-start)*1000,3)})
        return result