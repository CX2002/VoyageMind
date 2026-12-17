import unittest
from unittest.mock import patch, Mock
from collections import OrderedDict

import fakeredis
import numpy as np
from redis.exceptions import ConnectionError

from rag import GuideIndex, Guide, cache
from workflow import rewrite, run_workflow


class WorkflowTests(unittest.TestCase):
    def test_follow_up(self):
        state = {"query":"那里明天下雨吗", "history":"User: 北京故宫怎么玩",
                 "result":(["weather"], {"weather":"那里明天下雨吗"}, "")}
        self.assertIn("北京", rewrite(state)["result"][1]["weather"])
        state["history"] = "User: 北京和上海哪个好"
        self.assertIn("哪个城市", rewrite(state)["result"][2])
        state["query"] = "上海明天会下雨吗"
        self.assertEqual(rewrite(state)["result"][1]["weather"], state["query"])

    def test_clarification(self):
        classify = Mock(return_value=(["weather"],{},"请告诉我城市"))
        with patch("workflow.route_parts") as router:
            self.assertEqual(list(run_workflow("天气","","",True,None,classify)),["请告诉我城市"])
            router.assert_not_called()
            classify.assert_called_once()

    def test_semantic_parent(self):
        guides = [Guide("杭州","茶田",("品茗",)), Guide("杭州","古街",("杭州步行街",))]
        index = GuideIndex(guides, lambda _:np.array([[1.,0.],[0.6,0.8]]))
        hits = index.search("杭州步行街", vector=np.array([1.,0.]))
        self.assertEqual(hits[0].title, "茶田")
        self.assertEqual(len(hits),2)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.client = fakeredis.FakeRedis()
        self.enterContext(patch.multiple(cache, _client=self.client, _local=OrderedDict(), _retry_at=0))

    def test_shared(self):
        lookup = Mock(return_value=[1,0])
        cache.cached_ids("xyz", 2, lookup)
        cache._local.clear()
        self.assertEqual(cache.cached_ids("xyz",2,lookup),[1,0])
        lookup.assert_called_once()
        self.assertGreater(self.client.ttl("voyage:rag:v1:xyz"),0)

    def test_invalid_entry(self):
        self.client.set("voyage:rag:v1:test","[-1]")
        self.assertEqual(cache.cached_ids("test", 2, lambda:[0]),[0])

    def test_unavailable(self):
        lookup = Mock(return_value=[0])
        with patch.object(self.client,"get",side_effect=ConnectionError) as read:
            for _ in range(2):
                self.assertEqual(cache.cached_ids("cold", 1, lookup),[0])
            read.assert_called_once()
            lookup.assert_called_once()
