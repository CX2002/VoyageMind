"""小内存部署的 A2A 专家，共享一个进程和已经采集的 MySQL 快照。"""
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from python_a2a import A2AServer, AgentCard, AgentSkill, TaskState, TaskStatus, run_server

from travel_data import CITIES, ROUTES, snapshot

SERVICES = [
    ("WeatherQueryAssistant", 5005, "城市三日天气"),
    ("TicketQueryAssistant", 5006, "列车时刻与参考起价"),
    ("TicketOrderAssistant", 5007, "模拟列车预订"),
]
ZONE = ZoneInfo("Asia/Shanghai")
DAY_WORDS = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2, "大后天": 3}


def requested_day(query, rows):
    """把问题中的相对日期或具体日期定位到快照里的某一行。"""
    today = datetime.now(ZONE).date()
    for word, offset in DAY_WORDS.items():
        if word in query:
            target = (today + timedelta(days=offset)).isoformat()
            return next((row for row in rows if row["日期"] == target), None), target
    full = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", query)
    if full:
        target = f"{int(full.group(1)):04d}-{int(full.group(2)):02d}-{int(full.group(3)):02d}"
        return next((row for row in rows if row["日期"] == target), None), target
    short = re.search(r"(\d{1,2})[-/月](\d{1,2})", query)
    if short:
        month, day = int(short.group(1)), int(short.group(2))
        row = next((item for item in rows if item["日期"][5:7] == f"{month:02d}"
                    and item["日期"][8:10] == f"{day:02d}"), None)
        return row, row["日期"] if row else f"{month}月{day}日"
    return None, ""


def weather_reply(city, query):
    rows, url, updated = snapshot("weather", city)
    if not rows:
        return "该城市暂时没有预报。"
    row, target = requested_day(query, rows)
    if target and not row:
        return f"快照只覆盖 {'、'.join(r['日期'] for r in rows)}，{target} 超出了预报范围。"
    if row:
        return "\n\n".join([
            f"**{city} · {row['日期']}**",
            f"白天 {row.get('白天', '')}，夜间 {row.get('夜间', row.get('白天', ''))}，"
            f"{row['最低温 °C']} ~ {row['最高温 °C']} °C",
            f"降水 {row['降水 mm']} mm · 湿度 {row.get('湿度 %', '—')}% · "
            f"{row.get('风向', '')}{' ' if row.get('风向') else ''}{row.get('风力', '')} · 紫外线 {row.get('紫外线', '—')}",
            f"[天气来源]({url}) · {updated}",
        ])
    data = [f"{r['日期']}　{r.get('白天', r.get('天气'))}，{r['最低温 °C']}–{r['最高温 °C']} °C，"
            f"降水 {r['降水 mm']} mm" for r in rows]
    return f"**{city} · 三日预报**\n\n" + "  \n".join(data) + f"\n\n[天气来源]({url}) · {updated}"


def lookup(name, query):
    if name == "WeatherQueryAssistant":
        city = next((c for c in CITIES if c in query), None)
        if not city:
            return "请指定城市，可查询 " + "、".join(CITIES)
        return weather_reply(city, query)
    if any(word in query for word in ("飞机", "航班", "机票", "演唱会")):
        return "当前在线票务页提供列车时刻与参考起价，暂无该类票源。"
    route = next((r for r in ROUTES if all(c in query for c in r.split(" → "))
                  and query.index(r.split(" → ")[0]) < query.index(r.split(" → ")[1])), None)
    if not route:
        return "请提供已收录的出发地和目的地。可查线路有 " + "、".join(ROUTES)
    rows, url, updated = snapshot("tickets", route)
    number = re.search(r"[GDKTZCV]\d{1,5}", query.upper())
    if number:
        rows = [r for r in rows if r["车次"] == number.group()]
    elif "高铁" in query:
        rows = [r for r in rows if r["车次"].startswith("G")]
    if not rows:
        return "当前快照中没有匹配车次。"
    if name == "TicketOrderAssistant":
        if not number:
            return "请补充车次、出发地和目的地以模拟预订。"
        return f"模拟预订 · {route} {number.group()}，仅作演示，未出票或扣款。"
    data = [f"{r['车次']}　{r['出发站']} {r['出发时间']} → {r['到达站']} {r['到达时间']}，"
            f"¥{r['参考起价（元）']} 起" for r in rows[:5]]
    return f"**{route} · 参考时刻**\n\n" + "  \n".join(data) + f"\n\n[携程线路页]({url}) · {updated}，具体日期和余票以售票平台为准。"


class FeedAgent(A2AServer):
    def handle_task(self, task):
        query = task.message["content"]["text"].split("User:")[-1].strip()
        text = lookup(self.agent_card.name, query)
        task.artifacts = [{"parts":[{"type":"text", "text":text}]}]
        task.status = TaskStatus(state=TaskState.COMPLETED)
        return task


def serve(name, port, label):
    card = AgentCard(name=name, description=label, url=f"http://localhost:{port}",
                     skills=[AgentSkill(name=label, description=label)])
    run_server(FeedAgent(agent_card=card), host="127.0.0.1", port=port)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=3) as pool:
        for future in as_completed([pool.submit(serve,*s) for s in SERVICES]):
            future.result()
