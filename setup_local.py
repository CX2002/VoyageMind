"""VoyageMind（智途） 本机配置。管理员密码只在本次建库时使用。"""
from contextlib import closing
from getpass import getpass
from pathlib import Path
import argparse
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile

from dotenv import dotenv_values, set_key
import pymysql
from redis import Redis

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
DB = "smartvoyage_local"
HOST = "127.0.0.1"
URL = "redis://127.0.0.1:6379/0"


def save(values):
    with tempfile.NamedTemporaryFile(dir=ROOT, prefix=".env.setup-", delete=False) as f:
        tmp = Path(f.name)
        f.write(ENV.read_bytes())
    try:
        for k, v in values.items():
            set_key(str(tmp), k, v, quote_mode="always")
        updated = dotenv_values(tmp)
        if any(updated.get(k) != v for k,v in values.items()):
            raise ValueError("配置校验失败")
        os.replace(tmp, ENV)
    finally:
        tmp.unlink(missing_ok=True)


def setup_redis():
    cmd = ["docker", "compose", "-f", str(ROOT / "deploy/redis.compose.yml")]
    subprocess.run(cmd + ["up", "-d", "--wait", "--wait-timeout", "90", "redis"], check=True, cwd=ROOT)
    client = Redis.from_url(URL, socket_timeout=3)
    key = "voyage:check:" + secrets.token_hex(12)
    if not (client.ping() and client.set(key,b"ok",ex=30,nx=True) and client.get(key)==b"ok" and client.ttl(key)>0):
        raise RuntimeError("Redis 校验失败")
    client.delete(key)
    save({"SMARTVOYAGE_REDIS_URL":URL})
    print("Docker Redis 读写和过期时间验证通过。")


def migrate(db, path):
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as source:
        rows = source.execute("SELECT sid,revision,payload FROM voyage_memory").fetchall()
    with db.cursor() as cur:
        added = 0
        for sid,rev,payload in rows:
            cur.execute("SELECT revision FROM voyage_memory WHERE sid=%s",(sid,))
            if cur.fetchone() is None:
                cur.execute("INSERT INTO voyage_memory (sid,revision,payload) VALUES (%s,%s,%s)",(sid,rev,payload))
                added += 1
    db.commit()
    return added


def setup_mysql(interactive):
    env = dotenv_values(ENV)
    user, password = env.get("MYSQL_USER"), env.get("MYSQL_PASSWORD")
    configured = env.get("SMARTVOYAGE_MEMORY")=="mysql" and env.get("MYSQL_DATABASE")==DB and (user or "").startswith("sv_")
    if not configured:
        if not password and interactive:
            user = input("本机 MySQL 管理员用户名（默认 root）：").strip() or "root"
            password = getpass("请输入本机 MySQL 密码（输入不回显）：")
        if not password:
            raise ValueError("缺少 MySQL 本机登录信息")
        with closing(pymysql.connect(host=HOST,port=3306,user=user or "root",password=password,
                                     connect_timeout=5,autocommit=True)) as admin:
            with admin.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(DB,))
                if cur.fetchone()[0]:
                    raise RuntimeError("数据库已存在，为避免修改其他项目已停止")
                user = "sv_" + secrets.token_hex(6)
                password = "Sv9!" + secrets.token_urlsafe(32)
                cur.execute("CREATE DATABASE smartvoyage_local CHARACTER SET utf8mb4")
                cur.execute("CREATE TABLE smartvoyage_local.voyage_memory (sid VARCHAR(64) PRIMARY KEY, revision INTEGER NOT NULL, payload MEDIUMTEXT NOT NULL) DEFAULT CHARSET=utf8mb4")
                cur.execute("CREATE USER %s@'localhost' IDENTIFIED BY %s", (user,password))
                cur.execute("GRANT SELECT,INSERT,UPDATE ON smartvoyage_local.voyage_memory TO %s@'localhost'",(user,))
    with closing(pymysql.connect(host=HOST, user=user, password=password, database=DB,
                                 connect_timeout=5, charset="utf8mb4")) as db:
        with db.cursor() as cur:
            sid = secrets.token_hex(16)
            cur.execute("INSERT INTO voyage_memory VALUES (%s,1,'{}')",(sid,))
            cur.execute("UPDATE voyage_memory SET revision=2 WHERE sid=%s",(sid,))
            cur.execute("SELECT revision FROM voyage_memory WHERE sid=%s",(sid,))
            if cur.fetchone() != (2,):
                raise RuntimeError("读写校验失败")
            db.rollback()
        added = 0 if configured else migrate(db, ROOT/"data"/"memory.sqlite3")
    save(dict(MYSQL_USER=user,MYSQL_PASSWORD=password,MYSQL_HOST=HOST,MYSQL_PORT="3306",
              MYSQL_DATABASE=DB,SMARTVOYAGE_MEMORY="mysql",SMARTVOYAGE_FEED="live"))
    print(f"MySQL 已验证，新增迁移 {added} 条会话，保留 SQLite 原文件。")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--only",choices=["redis","mysql"])
    parser.add_argument("--interactive",action="store_true")
    opt=parser.parse_args()
    failed=False
    for name, task in [("redis",setup_redis), ("mysql",lambda:setup_mysql(opt.interactive))]:
        if opt.only and opt.only!=name:
            continue
        try:
            task()
        except Exception as exc:
            failed=True
            print(name, "未完成", type(exc).__name__,exc.args[0] if isinstance(exc,(pymysql.MySQLError,ValueError,RuntimeError)) else "")
    sys.exit(int(failed))
