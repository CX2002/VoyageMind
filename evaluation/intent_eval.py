"""在与前端相同的 LCEL 链上串行评测，错误和超时样本按空集合计分。"""
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from config import Config
from intent import recognize_intent


CASES = [
    ("明天北京会不会下雨？", ["weather"]),
    ("杭州这个周末气温怎么样", ["weather"]),
    ("查一下下周一从上海去深圳的航班", ["flight"]),
    ("成都飞广州今晚还有经济舱吗", ["flight"]),
    ("明天南京到苏州的高铁余票", ["train"]),
    ("查一下周五北京到西安的卧铺", ["train"]),
    ("上海下个月有哪些演唱会有票？", ["concert"]),
    ("想看杭州的演唱会，看台票多少钱", ["concert"]),
    ("订两张明天G12次二等座", ["order"]),
    ("帮我预订明天CA1234的经济舱一张", ["order"]),
    ("给我买两张周六上海的演唱会门票", ["order"]),
    ("杭州适合亲子的景点有哪些", ["attraction"]),
    ("推荐西安古城半日游路线", ["attraction"]),
    ("写一段Python排序代码", ["out_of_scope"]),
    ("下周北京的天气和故宫游览建议", ["weather", "attraction"]),
    ("明天杭州天气如何，上海到杭州的高铁有哪些", ["weather", "train"]),
    ("查查周五成都飞北京的机票和北京的天气", ["flight", "weather"]),
    ("查周末上海的演唱会票，顺便推荐上海景点", ["concert", "attraction"]),
    ("明天北京到上海坐飞机和高铁分别多少钱", ["flight", "train"]),
    ("查周六广州到深圳的火车票，再查深圳演唱会门票", ["train", "concert"]),
    ("北京明天冷吗？帮我订一张明天G2的商务座", ["weather", "order"]),
    ("周五上海飞成都有哪些航班？成都哪里好玩？", ["flight", "attraction"]),
    ("明天去杭州，从南京坐高铁还有票吗？天气如何？西湖怎么玩？", ["train", "weather", "attraction"]),
    ("查明天厦门的天气、北京到厦门的机票和厦门的演唱会门票", ["weather", "flight", "concert"]),
]


def main():
    conf = Config()
    llm = conf.chat_model(timeout=30, max_retries=0)
    rows = []
    correct = true_positive = labels = 0
    for query, expected in CASES:
        row = {"query": query, "expected": expected}
        start = perf_counter()
        try:
            intents, rewritten, follow_up = recognize_intent(llm, query, f"\nUser: {query}")
            row.update(user_queries=rewritten, follow_up_message=follow_up)
        except Exception as exc:
            intents = []
            row["error"] = type(exc).__name__
        row.update(seconds=round(perf_counter() - start, 4), predicted=intents)
        rows.append(row)
        predicted = set(intents)
        correct += predicted == set(expected)
        true_positive += len(predicted.intersection(expected))
        labels += len(predicted) + len(expected)
        print(len(rows), row, flush=True)
    p50, p95 = np.percentile([row["seconds"] for row in rows], [50, 95])
    summary = dict(model=conf.model_name, temperature=conf.temperature, count=len(rows), exact_matches=correct,
                   exact_match=correct / len(rows), micro_f1=2 * true_positive / labels,
                   p50_seconds=p50, p95_seconds=p95, errors=sum("error" in r for r in rows))
    print(summary)
    output = Path(__file__).with_name("intent_results.json")
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=2),
                    encoding="utf-8")
    temp.replace(output)


if __name__ == "__main__":
    main()
