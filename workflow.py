"""在线对话图。每次请求只识别一次意图，不将模型、密钥或消息写入检查点。"""
import re
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import StateGraph, START, END

from coordinator import route_parts
from travel_data import CITIES


class State(TypedDict, total=False):
    query: str
    history: str
    preference: str
    stream: bool
    progress: bool
    result: tuple


def rewrite(state):
    intents, queries, follow = state["result"]
    if follow or "out_of_scope" in intents:
        return {}
    queries = queries if isinstance(queries, dict) else {}
    query = state["query"]
    previous = [line[6:] for line in state["history"].splitlines() if line.startswith("User: ")]
    rewritten = {}
    for task in dict.fromkeys(intents):
        text = queries.get(task)
        text = text.strip() if isinstance(text, str) and text.strip() else query
        if task in ("attraction", "weather"):
            explicit = [city for city in CITIES if city in query]
            if len(intents) == 1 and len(explicit) == 1 and explicit[0] not in text:
                text = query
            if not any(city in text for city in CITIES) and not explicit and re.search(
                    r"那里|那边|当地|该市|这里|同城|那儿|^(那边|明天呢|后天呢)", query):
                cities = next(([c for c in CITIES if c in turn] for turn in reversed(previous)
                               if any(c in turn for c in CITIES)), [])
                if len(cities) == 1:
                    text = cities[0] + " " + text
                else:
                    return {"result":(intents, {}, "你指的是哪个城市或景点？")}
        rewritten[task] = text[:600]
    return {"result":(list(rewritten), rewritten, "")}


def build_graph():
    graph = StateGraph(State)

    def classify(state, config):
        ctx = config["configurable"]
        result = ctx["recognizer"](ctx["model"], state["query"], state["history"])
        return {"result":result}

    def resolve(state):
        if state["progress"]:
            get_stream_writer()({"stage":"核对上下文"})
        return rewrite(state)

    def clarify(state):
        if state["progress"]:
            get_stream_writer()({"stage":"补充信息"})
        get_stream_writer()(state["result"][2] or "请补充具体的旅行需求。")
        return {}

    def execute(state, config):
        writer = get_stream_writer()
        if state["progress"]:
            names = {"attraction":"景点检索","weather":"天气查询","train":"列车查询",
                     "flight":"航班查询","concert":"演出查询","order":"模拟预订"}
            writer({"stage":" · ".join(names.get(t,"旅行咨询") for t in state["result"][0])})
        history = state["history"] + "\nUser: " + state["query"]
        for part in route_parts(state["query"], state["result"], history,
                                config["configurable"]["model"], state["preference"], state["stream"]):
            writer(part)
        return {}

    def branch(state):
        tasks, _, follow = state["result"]
        return "clarify" if follow or not tasks or "out_of_scope" in tasks else "execute"

    graph.add_node("classify", classify)
    graph.add_node("rewrite", resolve)
    graph.add_node("clarify", clarify)
    graph.add_node("execute", execute)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "rewrite")
    graph.add_conditional_edges("rewrite", branch, ["clarify", "execute"])
    graph.add_edge("clarify", END)
    graph.add_edge("execute", END)
    return graph.compile()


workflow = build_graph()


def run_workflow(query, past, preference, stream, model, recognizer, progress=False):
    state = {"query":query, "history":past, "preference":preference, "stream":stream, "progress":progress}
    config = {"configurable":{"model":model, "recognizer":recognizer}}
    yield from workflow.stream(state, config=config, stream_mode="custom")
