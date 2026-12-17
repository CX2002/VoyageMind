import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
import coordinator
from memory import MemoryStore, Conflict, history


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "memory.db"
        self.enterContext(patch.object(app, "store", MemoryStore(self.path)))
        self.client = TestClient(app.app)

    def get(self):
        return self.client.get("/api/memory").json()

    def test_persist_isolate_and_forget(self):
        self.client.post("/api/memory/profile", json={"budget":"每天500元"})
        self.client.post("/api/chat", json={"message":"/记住 少走路"})
        app.store = MemoryStore(self.path)
        self.assertEqual(self.get()["profile"]["notes"], "少走路")
        self.assertEqual(len(self.get()["messages"]), 2)
        self.assertFalse(TestClient(app.app).get("/api/memory").json()["profile"])
        self.client.post("/api/reset")
        self.assertEqual(self.get()["messages"], [])
        self.assertEqual(self.get()["profile"]["budget"], "每天500元")
        self.client.post("/api/reset?forget=true")
        self.assertFalse(self.get()["profile"])

    def test_conflict(self):
        old = app.store.load("sid")
        app.store.save("sid", app.store.load("sid"))
        with self.assertRaises(Conflict):
            app.store.save("sid", old)
        other = app.store.load("sid")
        app.store.save("sid", app.store.load("sid"))
        with self.assertRaises(Conflict):
            app.store.save("sid", other)

    def test_stream_and_privacy(self):
        self.client.post("/api/chat", json={"message":"/记住 喜欢人文"})
        with patch("app.search", return_value="仅本地"):
            self.client.post("/api/chat", json={"message":"/搜索 旅行"})
        self.assertEqual(history(self.get()), "")
        with patch("app.llm"), patch("app.recognize_intent",return_value=(["attraction"], {}, "")), \
                patch("rag.stream_recommend",return_value=iter(["故","宫"])) as mock:
            r = self.client.post("/api/chat/stream", json={"message":"推荐北京景点"})
        events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        self.assertIn("喜欢人文", mock.call_args.kwargs["preference"])
        self.assertEqual(events[0], {"delta":"故"})
        self.assertEqual(events[-1]["done"]["answer"], "故宫")
        self.assertEqual(self.get()["messages"][-1]["content"], "故宫")

    def test_parallel_order(self):
        sync = threading.Barrier(2, timeout=3)
        def respond(name, *args):
            sync.wait()
            return name
        with patch("coordinator.ask_agent", side_effect=respond):
            value = coordinator.route("测试", (["weather","train","train"], {}, ""), "", None)
        self.assertEqual(value, "WeatherQueryAssistant\n\nTicketQueryAssistant")
