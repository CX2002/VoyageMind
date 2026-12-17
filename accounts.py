"""本机账号，服务器端可撤销的 JWT 登录。"""
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import jwt
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from werkzeug.security import generate_password_hash, check_password_hash

router = APIRouter(prefix="/api/auth")
DB = Path(__file__).with_name("data") / "accounts.sqlite3"
COOKIE = "sv_login"
LIFE = 7 * 86400
KEY = hmac.digest(os.getenv("SMARTVOYAGE_SECRET", secrets.token_hex(32)).encode(), b"voyage-access-v1", "sha256")
DUMMY = generate_password_hash(secrets.token_hex(20), method="scrypt")


def init():
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(uid TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS logins(jti TEXT PRIMARY KEY, uid TEXT NOT NULL, expires INTEGER NOT NULL);
        """)


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_\u4e00-\u9fff]{3,32}$")
    password: SecretStr = Field(min_length=8, max_length=128)


def current(request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        claims = jwt.decode(token, KEY, algorithms=["HS256"], issuer=["voyagemind", "smartvoyage"],
                            options={"require":["sub","iat","exp","jti"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "登录已失效，请重新登录。") from None
    with closing(sqlite3.connect(DB)) as db:
        row = db.execute("""SELECT users.uid,users.name,logins.jti FROM users
            JOIN logins ON users.uid=logins.uid WHERE logins.jti=? AND users.uid=? AND expires>?""",
            (claims["jti"], claims["sub"], time.time())).fetchone()
    if not row:
        raise HTTPException(401, "登录已失效，请重新登录。")
    return row


def issue(db, response, uid, name):
    now = int(time.time())
    jti = secrets.token_hex(20)
    db.execute("DELETE FROM logins WHERE expires<=?",(now,))
    db.execute("INSERT INTO logins VALUES (?,?,?)",(jti,uid,now+LIFE))
    token = jwt.encode(dict(sub=uid, jti=jti, iss="voyagemind", iat=now, exp=now+LIFE),KEY,algorithm="HS256")
    response.set_cookie(COOKIE,token,max_age=LIFE,httponly=True,samesite="strict",
                        secure=os.getenv("SMARTVOYAGE_HTTPS")=="1")
    return {"username":name}


@router.post("/register")
def register(body: Credentials, response: Response):
    name = body.username.lower()
    uid = secrets.token_hex(16)
    digest = generate_password_hash(body.password.get_secret_value(), method="scrypt")
    with closing(sqlite3.connect(DB)) as db, db:
        try:
            db.execute("INSERT INTO users VALUES(?,?,?)",(uid,name,digest))
        except sqlite3.IntegrityError:
            raise HTTPException(409,"用户名已被使用。") from None
        return issue(db,response,uid,name)


@router.post("/login")
def login(body: Credentials, response: Response):
    name = body.username.lower()
    with closing(sqlite3.connect(DB)) as db, db:
        row = db.execute("SELECT uid,digest FROM users WHERE name=?", (name,)).fetchone()
        if not check_password_hash(row[1] if row else DUMMY,body.password.get_secret_value()) or not row:
            raise HTTPException(401,"用户名或密码错误。")
        return issue(db,response,row[0],name)


@router.post("/logout")
def logout(request: Request,response: Response):
    try:
        user = current(request)
    except HTTPException:
        user = None
    if user:
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute("DELETE FROM logins WHERE jti=?",(user[2],))
    response.delete_cookie(COOKIE)
    return {"ok":True}


@router.get("/me")
def me(request: Request):
    user = current(request)
    return {"username":user[1] if user else None}
