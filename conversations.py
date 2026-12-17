"""同一用户的对话在一个乐观锁事务中更新，旧记录仍作为默认对话。"""
import uuid
from fastapi import HTTPException


def summary(record):
    first = next((m["content"] for m in record["messages"] if m["role"]=="user"),"新对话")
    return {"id":record.get("active","default"), "title":record.get("title") or first[:24]}


def public(record):
    return {key: record[key] for key in ("profile","messages","revision")} | {
        "conversations":[summary(record)] + [{"id":i, "title":v["title"]} for i,v in record.get("archive",{}).items()]}


def check(record, expected):
    if expected and expected != record.get("active","default"):
        raise HTTPException(409, "当前对话已切换，请刷新。")


def change(record, action, target="", title=""):
    archive = record.setdefault("archive",{})
    active = record.get("active","default")
    if action == "rename":
        check(record,target)
        if not title.strip():
            raise HTTPException(400,"请填写对话标题。")
        record["title"] = title.strip()
        return
    if action == "new":
        if len(archive) >= 29:
            raise HTTPException(409,"最多保留 30 个对话，请先删除不需要的对话。")
        target = uuid.uuid4().hex
    elif action == "delete":
        check(record,target)
        target = next(iter(archive),uuid.uuid4().hex)
    elif action == "switch":
        if target == active:
            return
        if target not in archive:
            raise HTTPException(404,"找不到此对话。")
    else:
        raise HTTPException(400,"未知操作。")
    incoming = archive.pop(target, {})
    if action != "delete":
        record["archive"] = {active:{"title":summary(record)["title"],"messages":record["messages"]}, **archive}
    title = incoming.get("title","")
    if title == "新对话" and not incoming.get("messages"):
        title = ""
    record.update(active=target, messages=incoming.get("messages",[]), title=title)
