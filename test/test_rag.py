import unittest
from unittest.mock import patch

import numpy as np
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

import coordinator
import main
from rag import GuideIndex, NO_MATCH, generate, split_guides
from utils.sql_output import parse_sql_output


DOC = """# 北京
## 故宫
中轴线参观。
珍宝馆看器物。
## 天坛
回音壁。
# 上海
## 外滩
沿江散步。
"""


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.guides = split_guides(DOC)

    def test_lexical_recovers_parent_and_deduplicates(self):
        def zero_scores(texts):
            return np.zeros((len(texts), 2))

        index = GuideIndex(self.guides, zero_scores)
        hits = index.search("故宫中轴线")
        self.assertEqual([g.title for g in hits], ["故宫"])
        self.assertIn("珍宝馆看器物", hits[0].text)

    def test_semantic_only_and_city_filter(self):
        def encode(texts):
            if len(texts) == 1:
                return np.array([[1., 0.]])
            return np.array([[0., 1.], [0., 1.], [0.8, 0.6], [1., 0.]])

        index = GuideIndex(self.guides, encode)
        self.assertEqual(index.search("江畔夜色")[0].title, "外滩")
        self.assertEqual(index.search("北京声学体验")[0].title, "天坛")
        self.assertEqual(index.search("  "), [])

    def test_unmatched_skips_generation(self):
        self.assertEqual(generate("其他", [], None), NO_MATCH)

    def test_mixed_intents_keep_guide_when_agent_is_down(self):
        result = (["weather", "attraction"], {"weather": "北京天气", "attraction": "北京景点"}, "")
        with patch.object(coordinator, "ask_agent", side_effect=ConnectionError), \
                patch("rag.recommend", return_value="故宫") as recommend, \
                self.assertLogs(coordinator.logger, level="ERROR"):
            response = coordinator.route("天气和景点", result, "", None)
        recommend.assert_called_once_with("北京景点", None)
        self.assertIn("暂不可用", response)
        self.assertTrue(response.endswith("故宫"))

    def test_cli_uses_rewritten_query_and_shows_sources(self):
        def respond(prompt):
            self.assertIn("北京故宫怎么走", prompt.to_string())
            self.assertIn("珍宝馆看器物", prompt.to_string())
            return AIMessage(content="沿中轴线走。")

        intents = (["attraction"], {"attraction": "北京故宫怎么走"}, "")
        with patch.object(main, "messages", []), patch.object(main, "conversation_history", ""), \
                patch.object(main, "llm", RunnableLambda(respond)), \
                patch.object(main, "intent_agent", return_value=intents), \
                patch("rag.retrieve", return_value=self.guides[:1]) as retrieve:
            main.process_user_input("那里怎么走？")
            retrieve.assert_called_once_with("北京故宫怎么走")
            self.assertIn("北京·故宫", main.messages[-1]["content"])
            self.assertIn("沿中轴线走", main.messages[-1]["content"])


class OutputTests(unittest.TestCase):
    def test_repeated_query(self):
        sql = "SELECT id FROM concert_tickets"
        raw = '{"type":"concert"}\n' + sql + "\n\n" + sql
        self.assertEqual(parse_sql_output(raw, ticket=True)["sql"], sql)

    def test_stop_at_echoed_dialogue(self):
        raw = '{"type":"train"}\nSELECT * FROM train_tickets'
        echoed = raw + "\n\n- 对话: User: 查火车票\n输出:\n" + raw
        self.assertEqual(parse_sql_output(echoed, ticket=True)["sql"], "SELECT * FROM train_tickets")

    def test_fenced_multiline_type_and_sql(self):
        raw = '```json\n{\n "type":"flight"\n}\n```\n```SQL\nSELECT *\nFROM flight_tickets\n```'
        self.assertEqual(parse_sql_output(raw, ticket=True), {
            "status": "sql", "type": "flight", "sql": "SELECT *\nFROM flight_tickets"
        })

    def test_input_required_and_plain_weather(self):
        question = '```JSON\n{"status":"input_required","message":"哪天？"}\n```'
        self.assertEqual(parse_sql_output(question, ticket=True)["message"], "哪天？")
        self.assertEqual(parse_sql_output("SELECT 1;")["sql"], "SELECT 1;")

    def test_missing_ticket_sql(self):
        with self.assertRaises(ValueError):
            parse_sql_output('{"type":"train"}', ticket=True)
