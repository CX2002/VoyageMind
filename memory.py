"""每个浏览器一份旅行记忆。版本检查防止旧请求覆盖清空操作。"""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pymysql


class Conflict(Exception):
    pass


class MemoryStore:
    def __init__(self, path=None):
        self.path = path or Path(__file__).with_name("data") / "memory.sqlite3"
        self.mysql = path is None and os.getenv("SMARTVOYAGE_MEMORY", "sqlite") == "mysql"
        if self.mysql:
            with closing(self.connect()) as db:
                db.cursor().execute("SELECT sid, revision, payload FROM voyage_memory LIMIT 0")
        else:
            Path(self.path).parent.mkdir(exist_ok=True, parents=True)
            with closing(self.connect()) as db:
                db.cursor().execute("""CREATE TABLE IF NOT EXISTS voyage_memory (
                    sid VARCHAR(64) PRIMARY KEY, revision INTEGER NOT NULL, payload MEDIUMTEXT NOT NULL
                )""")
                db.commit()

    def connect(self):
        if self.mysql:
            return pymysql.connect(host=os.getenv("MYSQL_HOST", "localhost"),
                port=int(os.getenv("MYSQL_PORT", "3306")), user=os.environ["MYSQL_USER"],
                password=os.environ["MYSQL_PASSWORD"], database=os.getenv("MYSQL_DATABASE", "travel_rag"),
                charset="utf8mb4", connect_timeout=5)
        return sqlite3.connect(self.path, timeout=5)

    def sql(self, text):
        return text.replace("?", "%s") if self.mysql else text

    def load(self, sid):
        with closing(self.connect()) as db:
            cur = db.cursor()
            cur.execute(self.sql("SELECT revision,payload FROM voyage_memory WHERE sid=?"), (sid,))
            row = cur.fetchone()
        if not row:
            return {"revision": 0, "profile": {}, "messages": []}
        return dict(json.loads(row[1]), revision=row[0])

    def save(self, sid, record):
        revision = record["revision"]
        record["messages"] = record["messages"][-60:]
        payload = json.dumps({k:v for k,v in record.items() if k != "revision"}, ensure_ascii=False)
        with closing(self.connect()) as db:
            cur = db.cursor()
            if revision:
                cur.execute(self.sql("UPDATE voyage_memory SET payload=?, revision=revision+1 WHERE sid=? AND revision=?"),
                            (payload, sid, revision))
                if cur.rowcount != 1:
                    raise Conflict()
            else:
                try:
                    cur.execute(self.sql("INSERT INTO voyage_memory (sid,revision,payload) VALUES (?,1,?)"), (sid,payload))
                except (pymysql.IntegrityError, sqlite3.IntegrityError) as exc:
                    raise Conflict() from exc
            db.commit()
        record["revision"] += 1


def history(record):
    turns = record["messages"]
    lines = []
    for user, bot in zip(turns[::2], turns[1::2]):
        if user["content"].startswith(("/搜索", "/记住")):
            continue
        lines.extend(("User: " + user["content"], "Assistant: " + bot["content"][:450]))
    return "\n".join(lines[-6:])[-1500:]


def preferences(record):
    profile = record["profile"]
    values = [label + "：" + profile[k] for k, label in
              (("budget","预算"), ("transport","交通"), ("interests","兴趣"), ("notes","其他"))
              if profile.get(k)]
    return "（旅行偏好，当前要求优先：" + "；".join(values) + "）" if values else ""
