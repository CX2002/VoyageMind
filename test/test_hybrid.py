import json
import os
import tempfile
from pathlib import Path
from memory import MemoryStore
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
import app
from config import Config, MissingDeepSeekKey
from rag import Guide


@patch.dict(os.environ, SMARTVOYAGE_PROVIDER="deepseek", DEEPSEEK_API_KEY="test-only",
            DEEPSEEK_MODEL="deepseek-flash", SMARTVOYAGE_COMPACT="0")
class HybridTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(app, "store", MemoryStore(Path(temp.name) / "test.db")))

    def test_no_key(self):
        with patch.dict(os.environ, DEEPSEEK_API_KEY=" "):
            with self.assertRaises(MissingDeepSeekKey):
                Config().chat_model()

    def test_local_only(self):
        with patch("app.llm", side_effect=AssertionError), patch("rag.retrieve") as search:
            search.return_value = [Guide("北京", "故宫", ("午门",))]
            result = TestClient(app.app).post("/api/chat", json={"message": "/搜索 故宫"})
            search.assert_called_once_with("故宫")
            self.assertIn("午门", result.json()["answer"])

    def test_chat(self):
        calls = []
        def reply(request):
            calls.append((str(request.url), json.loads(request.content)))
            text = '{"intents":["attraction"]}' if len(calls) == 1 else "从午门进入"
            return httpx.Response(200, json={"id":"demo", "model":"deepseek-flash",
                "object":"chat.completion", "created":1, "choices":[{"index":0,
                "message":{"role":"assistant","content":text},"finish_reason":"stop"}]})

        with httpx.Client(transport=httpx.MockTransport(reply)) as client:
            model = Config().chat_model(http_client=client)
            with patch.object(app, "_llm", model), patch("rag.retrieve") as search:
                search.return_value = [Guide("北京", "故宫", ("从午门进入",))]
                result = TestClient(app.app).post("/api/chat", json={"message":"故宫怎么走"})
        self.assertIn("北京·故宫", result.json()["answer"])
        self.assertEqual(len(calls), 2)
        for url, body in calls:
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertEqual(body["thinking"]["type"], "disabled")
        self.assertIn("午门", calls[1][1]["messages"][-1]["content"])

