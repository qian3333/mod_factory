"""单机托管工作台的账户、配额与持久任务。每个连接只处理一个短事务。"""
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .provider import ProviderError, strict_json
from .runner import json_text, sha256
from .workbench_policy import Busy


SESSION_SECONDS = 12 * 3600
DEFAULT_QUOTA = {"calls": 120, "tokens": 1_000_000, "images": 16, "jobs": 250, "storage_mib": 512}
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, access_hash TEXT UNIQUE, quota TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id), expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meters (
    owner TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL,
    calls INTEGER DEFAULT 0, tokens INTEGER DEFAULT 0, images INTEGER DEFAULT 0, jobs INTEGER DEFAULT 0,
    PRIMARY KEY(owner,day)
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id), operation TEXT NOT NULL,
    digest TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL, payload TEXT,
    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, result TEXT, error TEXT,
    UNIQUE(owner,operation)
);
CREATE INDEX IF NOT EXISTS queue ON jobs(status,created);
CREATE INDEX IF NOT EXISTS lookup ON jobs(owner,target,created);
CREATE UNIQUE INDEX IF NOT EXISTS single_writer ON jobs(owner,target) WHERE status IN ('queued','running');
"""


class QuotaExceeded(ValueError):
    pass


def day():
    return datetime.now(timezone.utc).date().isoformat()


def token_digest(token):
    if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    return sha256(token.encode("ascii"))


@contextmanager
def connect(path, *, write=False):
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def meter(db, owner, today):
    account = db.execute("SELECT quota FROM accounts WHERE id=? AND access_hash IS NOT NULL", (owner,)).fetchone()
    if not account:
        raise QuotaExceeded("账户已停用。")
    limit = strict_json(account["quota"])
    row = db.execute("SELECT * FROM meters WHERE owner=? AND day=?", (owner, today)).fetchone()
    return limit, {k: row[k] if row else 0 for k in ("calls", "tokens", "images", "jobs")}


def charge(db, owner, field, amount=1, *, today=None):
    today = today or day()
    limit, used = meter(db, owner, today)
    # 已发送请求的用量总要入账。额度在发出下一次请求前检查。
    if field != "tokens" and (used[field] >= limit[field] or
                              field in ("calls", "images") and used["tokens"] >= limit["tokens"]):
        label = {"jobs": "操作", "calls": "模型调用", "images": "补图"}[field]
        raise QuotaExceeded(f"今日{label}额度或 Token 额度已用完。请在 UTC 次日重试或联系管理员。")
    db.execute("INSERT OR IGNORE INTO meters(owner,day) VALUES(?,?)", (owner, today))
    db.execute(f"UPDATE meters SET {field}={field}+? WHERE owner=? AND day=?", (amount, owner, today))
    return today


def model_charge(scope, field, amount=1, today=None, *, include_image=False):
    path, owner = scope
    try:
        with connect(path, write=True) as db:
            today = charge(db, owner, field, amount, today=today)
            if include_image:
                # 同一张图的首次请求须同时满足两项额度。任一失败时回滚整笔预扣。
                charge(db, owner, "images", today=today)
            return today
    except (QuotaExceeded, sqlite3.Error) as exc:
        message = str(exc) if isinstance(exc, QuotaExceeded) else "暂时无法核对账户额度。"
        raise ProviderError(message, "budget") from None


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / "hosted.sqlite3"
        if self.path.resolve() != self.path:
            raise ValueError("托管数据文件路径无效。")
        with connect(self.path) as db:
            db.executescript(SCHEMA)

    def accounts(self):
        with connect(self.path) as db:
            rows = db.execute("SELECT id,name,access_hash IS NOT NULL AS enabled,quota FROM accounts ORDER BY name")
            return [{"name": row["name"], "enabled": bool(row["enabled"]), "limits": strict_json(row["quota"])}
                    for row in rows]

    def account(self, name, *, rotate=False, disable=False, quota=None, adjust=False):
        if not re.fullmatch("[a-zA-Z0-9_-]{1,40}", name):
            raise ValueError("账户名须为 1 至 40 个英文字母、数字、下划线或连字符。")
        key = None if disable or adjust else secrets.token_urlsafe(32)
        with connect(self.path, write=True) as db:
            found = db.execute("SELECT id,quota FROM accounts WHERE name=?", (name,)).fetchone()
            if bool(found) != bool(rotate or disable or adjust):
                raise ValueError("账户已存在。要替换访问码，请指定 --rotate。" if found else "找不到这个账户。")
            values = (strict_json(found["quota"]) if found else DEFAULT_QUOTA.copy()) | (quota or {})
            if values.keys() != DEFAULT_QUOTA.keys() or any(type(v) is not int or not 0 <= v <= 10**12
                                                            for v in values.values()):
                raise ValueError("账户配额须为非负整数，且不超过 10¹²。")
            if adjust:
                if not quota:
                    raise ValueError("请指定至少一项要调整的额度。")
                owner = found["id"]
                db.execute("UPDATE accounts SET quota=? WHERE id=?", (json_text(values), owner))
            elif found:
                owner = found["id"]
                db.execute("UPDATE accounts SET access_hash=?,quota=? WHERE id=?",
                           (token_digest(key), json_text(values), owner))
                db.execute("DELETE FROM sessions WHERE owner=?", (owner,))
                if disable:
                    db.execute("UPDATE jobs SET status='cancelled',payload=NULL,updated=? "
                               "WHERE owner=? AND status='queued'", (time.time(), owner))
            else:
                owner = uuid.uuid4().hex
                db.execute("INSERT INTO accounts VALUES(?,?,?,?)", (owner, name, token_digest(key), json_text(values)))
        return owner, key

    def login(self, key):
        with connect(self.path, write=True) as db:
            row = db.execute("SELECT id FROM accounts WHERE access_hash=?", (token_digest(key),)).fetchone()
            if not row:
                return None
            session = secrets.token_urlsafe(32)
            now = time.time()
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute("DELETE FROM sessions WHERE owner=? AND digest NOT IN "
                       "(SELECT digest FROM sessions WHERE owner=? ORDER BY expires DESC LIMIT 7)", (row[0], row[0]))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (token_digest(session), row[0], now + SESSION_SECONDS))
            return session

    def identity(self, session):
        digest = token_digest(session)
        if not digest:
            return None
        with connect(self.path) as db:
            row = db.execute("SELECT id,name FROM accounts JOIN sessions ON accounts.id=sessions.owner "
                             "WHERE digest=? AND expires>? AND access_hash IS NOT NULL", (digest, time.time())).fetchone()
            return dict(row) if row else None

    def logout(self, session):
        with connect(self.path, write=True) as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (token_digest(session),))

    def folder(self, owner):
        path = self.root / ".users" / owner
        if not re.fullmatch("[a-f0-9]{32}", owner) or path.resolve() != path:
            raise ValueError("工作区无效。")
        return path

    def usage(self, owner):
        today = day()
        with connect(self.path) as db:
            limits, used = meter(db, owner, today)
        return {"limits": limits, "used": used, "day": today}

    def submit(self, owner, operation, target, action, payload, validate):
        if not isinstance(operation, str) or not re.fullmatch("[a-f0-9]{32}", operation):
            raise ValueError("请提供有效的操作编号。")
        encoded = json_text(payload)
        if len(encoded.encode()) > 256_000:
            raise ValueError("操作内容过长。请先上传素材，再提交引用。")
        digest = sha256(json_text([target, action, payload]).encode())
        def existing(db):
            row = db.execute("SELECT id,digest FROM jobs WHERE owner=? AND operation=?", (owner, operation)).fetchone()
            if row:
                if row["digest"] != digest:
                    raise Busy("同一操作编号不能用于其他内容。")
                return row["id"]
            if db.execute("SELECT 1 FROM jobs WHERE owner=? AND status IN ('queued','running')", (owner,)).fetchone():
                raise Busy("账户已有任务在执行或排队。请稍后重试。")
        # 引用素材需要读取并校验文件。此时不要持有其他账户也要使用的数据库写锁。
        with connect(self.path) as db:
            if key := existing(db):
                return key
        validate()
        with connect(self.path, write=True) as db:
            if key := existing(db):
                return key
            charge(db, owner, "jobs")
            key, now = uuid.uuid4().hex, time.time()
            db.execute("INSERT INTO jobs(id,owner,operation,digest,target,action,payload,status,created,updated) "
                       "VALUES(?,?,?,?,?,?,?,'queued',?,?)", (key, owner, operation, digest, target, action, encoded, now, now))
            return key

    def recover(self):
        # 服务独占数据目录。已开始的请求可能已产生费用，重启后由用户决定是否继续。
        with connect(self.path, write=True) as db:
            db.execute("UPDATE jobs SET status='interrupted',error=?,updated=?,payload=NULL WHERE status='running'",
                       ("服务中断。请核对项目进度或草稿后再继续。", time.time()))

    def claim(self):
        with connect(self.path, write=True) as db:
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE jobs SET status='running',updated=? WHERE id=?", (time.time(), row["id"]))
            return {**row, "payload": strict_json(row["payload"])}

    def finish(self, job, *, result=None, error=None, start=None):
        with connect(self.path, write=True) as db:
            changed = db.execute("UPDATE jobs SET status=?,updated=?,payload=NULL,result=?,error=? "
                       "WHERE id=? AND owner=? AND status='running'",
                       ("failed" if error else "succeeded", time.time(), json_text(result), error, job["id"], job["owner"])).rowcount
            if changed and start and not error:
                now = time.time()
                db.execute("INSERT INTO jobs(id,owner,operation,digest,target,action,payload,status,created,updated) "
                           "SELECT ?,id,?,'',?,'@start','{}','queued',?,? FROM accounts "
                           "WHERE id=? AND access_hash IS NOT NULL",
                           (uuid.uuid4().hex, uuid.uuid4().hex, start, now, now, job["owner"]))

    def job(self, owner, *, key=None, target=None):
        with connect(self.path) as db:
            column, value = ("id", key) if key else ("target", target)
            row = db.execute("SELECT id,action,status,result,error,created,updated FROM jobs "
                             f"WHERE owner=? AND {column}=? ORDER BY created DESC,rowid DESC LIMIT 1",
                             (owner, value)).fetchone()
            if row:
                return {**row, "result": strict_json(row["result"]) if row["result"] else None}
            if key:
                raise FileNotFoundError("找不到任务。")

    def cancel(self, owner, target, key):
        with connect(self.path, write=True) as db:
            updated = db.execute("UPDATE jobs SET status='cancelled',updated=?,payload=NULL "
                                 "WHERE owner=? AND target=? AND id=? AND status='queued'",
                                 (time.time(), owner, target, key)).rowcount
            if not updated:
                raise Busy("任务状态已改变。请刷新后重试。")
