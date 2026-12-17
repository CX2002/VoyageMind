"""VoyageMind（智途） Web API。"""
import json
import hmac
import os
import secrets
import threading
import uuid
from pathlib import Path

import pymysql
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel, Field

from a2a_client import SERVICES, agent_card
from config import Config, MissingDeepSeekKey
from workflow import run_workflow
import accounts
import conversations
from fastapi.exceptions import RequestValidationError
from create_logger import logger
from intent import recognize_intent
from memory import Conflict, MemoryStore, history, preferences
from travel_pages import feed, guides, options, selected

BASE = os.getenv("SMARTVOYAGE_BASE_PATH", "").rstrip("/")
EXAMPLES = [
    ("本地搜索", "/搜索 杭州看水鸟"),
    ("景点路线", "北京故宫只有半天，怎样少走回头路？"),
    ("出行天气", "明天上海会下雨吗？出门要带伞吗？"),
    ("车票查询", "查一下西安到北京的高铁时刻和参考起价"),
    ("亲子出游", "杭州有哪些适合带小朋友看水鸟的地方？"),
]

ROOT = Path(__file__).parent
app = FastAPI(title="VoyageMind（智途）")
view = APIRouter(prefix=BASE)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SMARTVOYAGE_SECRET") or secrets.token_hex(32),
                   session_cookie="voyage_session", same_site="lax", max_age=90*86400)
app.mount(BASE + "/assets", StaticFiles(directory=ROOT / "assets"))
templates = Jinja2Templates(directory=ROOT / "templates")
store = MemoryStore()
accounts.init()
app.include_router(accounts.router, prefix=BASE)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    # 校验失败时不回显用户输入、密码。
    return JSONResponse({"error":"请检查输入格式及长度。"},status_code=422)


@app.middleware("http")
async def protect(request, call_next):
    if request.method == "POST" and request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"error":"不支持跨站提交。"}, status_code=403)
    response = await call_next(request)
    if "/api/" in request.url.path:
        response.headers["Cache-Control"] = "no-store"
    return response


_llm = None
_llm_lock = threading.Lock()


def llm():
    """对话模型进程内只初始化一次。"""
    global _llm
    with _llm_lock:
        if _llm is None:
            _llm = Config().chat_model()
        return _llm


def search(query):
    from rag import retrieve, NO_MATCH

    keywords = query[3:].strip()
    if not keywords:
        return "请输入搜索内容，例如 /搜索 杭州看水鸟"
    try:
        hits = retrieve(keywords)
    except Exception:
        logger.exception("本地检索失败")
        return "本地检索失败，请检查 Ollama 服务和本地嵌入模型。"
    return "\n\n".join(g.text[:400] for g in hits) or NO_MATCH

@view.get("/api/services")
def services():
    cards = []
    for name, (label, url) in SERVICES.items():
        card = agent_card(name)
        cards.append({
            "name": name,
            "label": label,
            "url": url,
            "description": card.get("description", ""),
            "skills": [s.get("name", "") for s in card.get("skills") or []],
        })
    return cards


@view.get("/api/feed")
def records(request: Request):
    kind = "weather" if request.query_params.get("kind") == "weather" else "tickets"
    names = options(kind)
    name = request.query_params.get("name") or names[0]
    try:
        rows, source, updated = feed(kind, name)
    except LookupError:
        return ({"options": names, "name": name, "rows": [], "error": "该城市或线路暂时没有数据，请稍后重试。"})
    except pymysql.MySQLError:
        logger.exception("读取 %s 快照失败", kind)
        return ({"options": names, "name": name, "rows": [], "error": "数据服务暂时不可用，请稍后刷新。"})
    return ({
        "options": names,
        "name": name,
        "rows": rows,
        "source": source,
        "updated": updated.strftime("%Y-%m-%d %H:%M") if updated else "",
    })


@view.get("/api/places")
def places():
    return guides()



class Profile(BaseModel):
    budget: str = Field("", max_length=50)
    transport: str = Field("", max_length=50)
    interests: str = Field("", max_length=100)
    notes: str = Field("", max_length=300)


class Question(BaseModel):
    conversation: str = ""
    progress: bool = False
    message: str = Field(min_length=1, max_length=500)
    city: str = ""
    places: list[str] | None = Field(None, max_length=3)


class Plan(BaseModel):
    origin: str = Field("", max_length=100, description="出发城市、车站、酒店或地标")
    conversation: str = ""
    city: str
    places: list[str] = Field(min_length=1, max_length=3)
    preference: str = Field("", max_length=100)


def identity(request):
    user = accounts.current(request)
    if user:
        return "user:" + user[0]
    return request.session.setdefault("sid", uuid.uuid4().hex)


def version(sid, record):
    return hmac.digest(accounts.KEY, f"{sid}:{record['revision']}".encode(), "sha256").hex()


def checked(request, sid):
    record = store.load(sid)
    expected = request.headers.get("X-Voyage-Version")
    if expected and expected != version(sid, record):
        raise Conflict()
    return record


@app.exception_handler(Conflict)
async def conflict(request, exc):
    return JSONResponse({"error":"对话已在其他窗口更新，请刷新后重试。"}, status_code=409)


@view.get("/")
def index(request: Request):
    request.session.setdefault("sid", uuid.uuid4().hex)
    return templates.TemplateResponse(request=request, name="index.html", context={"base":BASE,"examples":EXAMPLES})


@view.get("/api/memory")
def memory(request: Request):
    sid = identity(request)
    record = checked(request,sid)
    return dict(conversations.public(record), version=version(sid,record))


class ConversationEdit(BaseModel):
    action: str
    target: str = ""
    title: str = Field("",max_length=60)


@view.post("/api/conversations")
def edit(request: Request, body: ConversationEdit):
    sid = identity(request)
    record = checked(request,sid)
    conversations.change(record,body.action,body.target,body.title)
    store.save(sid,record)
    return dict(conversations.public(record),version=version(sid,record))


@view.post("/api/memory/profile")
def profile(request: Request, body: Profile):
    sid = identity(request)
    record = checked(request,sid)
    record["profile"] = {k:v.strip() for k,v in body.model_dump().items() if v.strip()}
    store.save(sid, record)
    return JSONResponse(record["profile"],headers={"X-Voyage-Version":version(sid,record)})


@view.post("/api/reset")
def reset(request: Request, forget: bool = False):
    sid = identity(request)
    record = checked(request,sid)
    record["messages"] = []
    record["title"] = ""
    if forget:
        record.update(profile={}, archive={}, active=uuid.uuid4().hex)
    store.save(sid, record)
    return JSONResponse({"ok":True},headers={"X-Voyage-Version":version(sid,record)})


def answer_parts(body, record, stream):
    query = body.message.strip()
    if query == "/搜索" or query.startswith("/搜索 "):
        if body.progress:
            yield {"stage":"本地知识库检索"}
        yield search(query)
        return
    if query == "/记住" or query.startswith("/记住 "):
        if body.progress:
            yield {"stage":"保存旅行偏好"}
        note = query[3:].strip()
        notes = "；".join(filter(None, [record["profile"].get("notes"), note]))
        if not note or len(notes) > 300:
            yield "示例：/记住 带长辈出行。其他偏好合计限 300 字，可在旅行偏好中编辑。"
        else:
            record["profile"]["notes"] = notes
            yield "已保存到旅行偏好。新对话也会使用，可随时查看和删除。"
        return
    if os.getenv("SMARTVOYAGE_COMPACT") == "1":
        from travel_data import reserve_request
        if not reserve_request():
            yield "今日智能问答额度已用完，仍可浏览天气、票务和景点资料。"
            return
    if body.progress:
        yield {"stage":"意图识别" if not body.places else "读取所选景点"}
    model = llm()
    pref = preferences(record)
    if body.places:
        from rag import recommend, stream_recommend
        picks = selected(body.city, body.places)
        if stream:
            yield from stream_recommend(query, model, picks, pref)
        else:
            yield recommend(query, model, picks, pref)
        return
    yield from run_workflow(query, history(record), pref, stream, model, recognize_intent, body.progress)


def finish(sid, record, query, reply):
    record["messages"].extend([{"role":"user","content":query}, {"role":"assistant","content":reply}])
    store.save(sid, record)
    return {"answer":reply, "messages":record["messages"],"version":version(sid,record),"conversations":conversations.public(record)["conversations"]}


def events(sid, body, stream, record):
    try:
        conversations.check(record,body.conversation)
        chunks = []
        for part in answer_parts(body, record, stream):
            if isinstance(part,dict):
                yield part
                continue
            chunks.append(part)
            yield {"delta":part}
        yield {"done":finish(sid, record, body.message.strip(), "".join(chunks))}
    except HTTPException as exc:
        yield {"error":exc.detail}
    except (MissingDeepSeekKey, Conflict) as exc:
        yield {"error":str(exc) or "对话已更新，请刷新重试。"}
    except Exception as exc:
        logger.error("对话处理失败 %s", type(exc).__name__)
        yield {"error":"回答未完成，请检查模型或数据服务后重试。"}


@view.post("/api/chat")
def chat(request: Request, body: Question):
    if not body.message.strip():
        raise HTTPException(400, "请输入旅行需求")
    sid = identity(request)
    for event in events(sid, body, False, checked(request,sid)):
        if "done" in event:
            return event["done"]
        if "error" in event:
            return JSONResponse(event, status_code=503)


@view.post("/api/chat/stream")
def stream(request: Request, body: Question):
    if not body.message.strip():
        raise HTTPException(400, "请输入旅行需求")
    sid = identity(request)
    record = checked(request,sid)
    def encode():
        yield ': connected\n\n'
        for event in events(sid, body, True, record):
            yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
    return StreamingResponse(encode(), media_type="text/event-stream",
                             headers={"Cache-Control":"no-store", "X-Accel-Buffering":"no"})


@view.post("/api/plan")
def plan(request: Request, body: Plan):
    from rag import plan as route_plan
    sid = identity(request)
    record = checked(request,sid)
    conversations.check(record,body.conversation)
    origin = " ".join(body.origin.split())
    city = body.city.strip()
    titles = list(dict.fromkeys(body.places))
    picks = selected(city, titles)
    if len(picks) != len(titles):
        raise HTTPException(400, "请重新选择目的地城市内的景点。")
    start = f"从{origin}出发，" if origin else ""
    query = f"{start}推荐{city}的游览路线，想去{'、'.join(titles)}。{body.preference}"
    reply, stops = route_plan(query + preferences(record), picks, llm(), origin=origin)
    return dict(finish(sid, record, query, reply), origin=origin, stops=stops)


app.include_router(view)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("SMARTVOYAGE_PORT","8517")))
