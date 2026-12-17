import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import accounts
import app
from memory import MemoryStore


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(accounts, "DB", Path(tmp) / "accounts.db"))
        accounts.init()
        self.enterContext(patch.object(app, "store", MemoryStore(Path(tmp) / "memory.db")))
        self.client = TestClient(app.app)
        self.details = {"username":"旅行者", "password":"test-only-12345"}

    def state(self):
        return self.client.get("/api/memory").json()

    def post(self, path, data):
        response = self.client.post("/api/"+path, json=data)
        self.assertEqual(response.status_code,200,response.text[:100])
        return response.json()

    def test_revoke_and_isolate(self):
        self.post("chat",{"message":"/记住 访客"})
        self.post("auth/register",self.details)
        self.assertFalse(self.state()["messages"])
        token = self.client.cookies.get(accounts.COOKIE)
        self.post("chat",{"message":"/记住 账号"})
        self.post("auth/logout",{})
        self.assertEqual(self.state()["profile"]["notes"],"访客")
        other = TestClient(app.app)
        other.cookies.set(accounts.COOKIE,token)
        self.assertEqual(other.get("/api/memory").status_code,401)
        self.post("auth/login",self.details)
        self.assertEqual(self.state()["profile"]["notes"],"账号")
        self.assertEqual(TestClient(app.app).get("/api/memory").json()["profile"],{})

    def test_credentials(self):
        self.post("auth/register",self.details)
        self.assertEqual(self.client.post("/api/auth/register",json=self.details).status_code,409)
        self.assertEqual(self.client.post("/api/auth/login",json=dict(self.details,password="incorrect")).status_code,401)
        reply=self.client.post("/api/auth/login",json=dict(self.details,password="abcxyz"))
        self.assertEqual(reply.status_code,422)
        self.assertNotIn("abcxyz",reply.text)

    def test_threads(self):
        self.post("chat",{"message":"/记住 亲子"})
        self.post("conversations",{"action":"rename","title":"杭州"})
        result=self.post("conversations",{"action":"new"})
        key=result["conversations"][0]["id"]
        self.assertEqual(result["messages"],[])
        self.assertEqual(result["profile"]["notes"],"亲子")
        self.assertNotIn("archive",result)
        self.assertEqual(self.client.post("/api/conversations",json={"action":"switch","target":"foreign"}).status_code,404)
        restored=self.post("conversations",{"action":"switch","target":"default"})
        self.assertEqual(restored["conversations"][0]["title"],"杭州")
        self.assertEqual(len(restored["messages"]),2)
        self.assertEqual(self.client.post("/api/conversations",json={"action":"delete","target":key}).status_code,409)
        self.post("conversations",{"action":"delete","target":"default"})
        self.assertEqual(self.state()["messages"],[])
        self.post("conversations",{"action":"new"})
        self.post("reset?forget=true",{})
        self.assertFalse(self.state()["profile"])
        self.assertEqual(len(self.state()["conversations"]),1)

    def test_stage_events(self):
        with patch("app.llm"),patch("app.recognize_intent",return_value=(["attraction"],{},"")), \
                patch("rag.stream_recommend",return_value=["回答"]):
            r=self.client.post("/api/chat/stream",json={"message":"杭州","progress":True})
        events=[json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
        self.assertEqual([e["stage"] for e in events if "stage" in e],["意图识别","核对上下文","景点检索"])
        self.assertEqual(events[-1]["done"]["answer"],"回答")

    def test_stale_tab(self):
        version = self.state()["version"]
        headers = {"X-Voyage-Version":version}
        self.post("auth/register",self.details)
        self.assertEqual(self.client.post("/api/chat/stream",json={"message":"/记住 测试"},headers=headers).status_code,409)
        self.assertFalse(self.state()["profile"])
        version = self.state()["version"]
        self.post("conversations",{"action":"new"})
        self.assertEqual(self.client.post("/api/reset",headers={"X-Voyage-Version":version}).status_code,409)

    def test_route_origin(self):
        from langchain_core.messages import AIMessage
        from langchain_core.runnables import RunnableLambda
        from rag import Guide
        guides = [Guide("杭州", "西湖", ("白堤",)), Guide("杭州","灵隐寺",("寺院",))]
        prompts = []
        def model(prompt):
            prompts.append(prompt.to_string())
            return AIMessage(content=json.dumps({"summary":"建议先到西湖", "stops":[
                {"name":"杭州·西湖"},{"name":"西湖"},{"name":"灵隐寺"},{"name":"其他"}]}))
        with patch("app.llm",return_value=RunnableLambda(model)), patch("app.selected",return_value=guides):
            body = {"city":"杭州","places":["西湖","灵隐寺"]}
            result = self.post("plan",dict(body,origin=" 杭州东站 "))
            self.assertIn("从杭州东站出发",prompts[0])
            self.assertEqual([s["name"] for s in result["stops"]],["杭州东站","西湖","灵隐寺"])
            self.assertIn("杭州东站 → 西湖",self.state()["messages"][-1]["content"])
            self.assertFalse(self.post("plan",body)["stops"][0].get("origin"))
            same = self.post("plan",dict(body,origin="西湖"))
            self.assertEqual(len(same["stops"]),2)
            self.assertTrue(same["stops"][0]["visit"])
            self.assertEqual(self.post("plan",dict(body,origin="灵隐寺"))["stops"][0]["name"],"灵隐寺")
