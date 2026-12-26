"""Educational scoped SQLite memory. Trusted application supplies identities.
No production authentication, encryption, vector search or backup lifecycle.
"""
import sqlite3
import time
from dataclasses import dataclass

@dataclass(frozen=True)
class Scope:
    tenant: str
    user: str
    def __post_init__(self):
        if not self.tenant or not self.user:
            raise ValueError("scope required")

class Memory:
    ALLOWED_FACTS = {"study_language", "lesson_format"}
    def __init__(self, path, clock=time.time):
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.clock=clock
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS working (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          tenant TEXT NOT NULL, user TEXT NOT NULL, session TEXT NOT NULL,
          role TEXT NOT NULL, content TEXT NOT NULL, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS facts (
          tenant TEXT NOT NULL, user TEXT NOT NULL, key TEXT NOT NULL,
          value TEXT NOT NULL, source TEXT NOT NULL, updated REAL NOT NULL,
          expires REAL NOT NULL, PRIMARY KEY(tenant,user,key));
        CREATE TABLE IF NOT EXISTS episodes (
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant TEXT NOT NULL,
          user TEXT NOT NULL, task TEXT NOT NULL, outcome TEXT NOT NULL,
          created REAL NOT NULL, expires REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS working_scope ON working(tenant,user,session,id);
        CREATE INDEX IF NOT EXISTS episode_scope ON episodes(tenant,user,created);
        """)

    def close(self): self.db.close()

    @staticmethod
    def _ttl(ttl):
        if isinstance(ttl,bool) or not isinstance(ttl,(int,float)) or not 0 < ttl <= 90*86400:
            raise ValueError("TTL must be greater than 0 and at most 90 days")
        return ttl

    @staticmethod
    def _text(value,limit):
        if not isinstance(value,str) or not value.strip() or len(value.encode("utf-8"))>limit:
            raise ValueError("invalid text")
        return value.strip()

    def append(self, s, session, role, content, *, ttl=3600, max_messages=8):
        self._text(session,128)
        if role not in ("user","assistant") or not 1 <= max_messages <= 100:
            raise ValueError("invalid role or limit")
        with self.db:
            self.db.execute("INSERT INTO working(tenant,user,session,role,content,expires) VALUES(?,?,?,?,?,?)",
              (s.tenant,s.user,session,role,self._text(content,2048),self.clock()+self._ttl(ttl)))
            self.db.execute("""DELETE FROM working WHERE tenant=? AND user=? AND session=? AND id NOT IN
                (SELECT id FROM working WHERE tenant=? AND user=? AND session=? ORDER BY id DESC LIMIT ?)""",
                (s.tenant,s.user,session,s.tenant,s.user,session,max_messages))

    def recent(self,s,session):
        rows=self.db.execute("SELECT role,content FROM working WHERE tenant=? AND user=? AND session=? AND expires>? ORDER BY id",
                (s.tenant,s.user,session,self.clock())).fetchall()
        return [dict(r) for r in rows]

    def end_session(self,s,session):
        with self.db:
            self.db.execute("DELETE FROM working WHERE tenant=? AND user=? AND session=?",(s.tenant,s.user,session))

    def remember(self,s,key,value,*,confirmed=False,ttl=30*86400):
        # Only approved preference keys; caller must verify real consent.
        if confirmed is not True or key not in self.ALLOWED_FACTS:
            raise PermissionError("explicit confirmation and permitted key required")
        now=self.clock()
        with self.db:
            self.db.execute("""INSERT INTO facts(tenant,user,key,value,source,updated,expires) VALUES(?,?,?,?,?,?,?)
              ON CONFLICT(tenant,user,key) DO UPDATE SET value=excluded.value,
              source=excluded.source,updated=excluded.updated,expires=excluded.expires""",
              (s.tenant,s.user,key,self._text(value,160),"user_confirmed",now,now+self._ttl(ttl)))

    def facts(self,s):
        rows=self.db.execute("SELECT key,value,source,updated,expires FROM facts WHERE tenant=? AND user=? AND expires>? ORDER BY key",
                    (s.tenant,s.user,self.clock())).fetchall()
        return [dict(r) for r in rows]

    def forget(self,s,key):
        with self.db:
            self.db.execute("DELETE FROM facts WHERE tenant=? AND user=? AND key=?",(s.tenant,s.user,key))

    def record_episode(self,s,task,outcome,*,approved=False,ttl=7*86400):
        if approved is not True:
            raise PermissionError("application-approved logging required")
        if outcome not in ("completed","failed","blocked"):
            raise ValueError("invalid outcome")
        now=self.clock()
        with self.db:
            self.db.execute("INSERT INTO episodes(tenant,user,task,outcome,created,expires) VALUES(?,?,?,?,?,?)",
               (s.tenant,s.user,self._text(task,128),outcome,now,now+self._ttl(ttl)))

    def episodes(self,s,limit=10):
        if not 1<=limit<=100: raise ValueError("invalid limit")
        rows=self.db.execute("""SELECT task,outcome,created FROM episodes
                   WHERE tenant=? AND user=? AND expires>? ORDER BY created DESC,id DESC LIMIT ?""",
                   (s.tenant,s.user,self.clock(),limit)).fetchall()
        return [dict(r) for r in rows]

    def snapshot(self,s,session):
        return {"working":self.recent(s,session),"semantic_facts":self.facts(s),"episodes":self.episodes(s)}

    def purge_expired(self):
        with self.db:
            now=self.clock()
            for table in ("working","facts","episodes"):
                self.db.execute(f"DELETE FROM {table} WHERE expires<=?",(now,))

    def delete_user(self,s):
        with self.db:
            for table in ("working","facts","episodes"):
                self.db.execute(f"DELETE FROM {table} WHERE tenant=? AND user=?",(s.tenant,s.user))
