"""命令行和网页共用的多意图路由。"""
import os
from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="voyage")

from a2a_client import send_task
from config import Config
from create_logger import logger
from main_prompts import VoyageMindPrompts

AGENTS = Config().intent
SUMMARIZERS = {
    "WeatherQueryAssistant": VoyageMindPrompts.summarize_weather_prompt,
    "TicketQueryAssistant": VoyageMindPrompts.summarize_ticket_prompt,
}


def agent_parts(name, query, history, llm, preference="", stream=False):
    prior_turns = "\n".join(history.split("\n")[-7:-1])
    state, text = send_task(name, f"{prior_turns}\nUser: {query}")
    if state == "completed" and name in SUMMARIZERS and os.getenv("SMARTVOYAGE_COMPACT") != "1":
        chain = SUMMARIZERS[name]() | llm
        inputs = {"query": query + preference, "raw_response": text}
        if stream:
            for chunk in chain.stream(inputs):
                if chunk.text:
                    yield chunk.text
        else:
            yield chain.invoke(inputs).text.strip()
    else:
        yield text


def ask_agent(name, query, history, llm, preference=""):
    return "".join(agent_parts(name, query, history, llm, preference))


def route_parts(prompt, intent_result, history, llm, preference="", stream=False):
    from rag import recommend, stream_recommend
    intents, queries, follow_up = intent_result
    if follow_up or "out_of_scope" in intents:
        yield follow_up or "暂不支持此意图。"
        return
    tasks = list(dict.fromkeys(intents))
    if not tasks:
        yield "请补充具体的旅行需求。"
        return

    def run(intent):
        query = queries.get(intent) or prompt
        try:
            if intent == "attraction":
                return recommend(query, llm, preference=preference) if preference else recommend(query, llm)
            if intent in AGENTS:
                return ask_agent(AGENTS[intent], query, history, llm, preference)
            return "暂不支持此意图。"
        except Exception as exc:
            logger.error("代理 %s 调用失败 %s", intent, type(exc).__name__)
            return f"{AGENTS.get(intent, '景点推荐')} 暂不可用，请稍后重试。"

    # 首项可直接流式返回，其余独立查询提前并发发起。预订按原顺序执行。
    jobs = {i: POOL.submit(run, task) for i, task in enumerate(tasks) if i and task != "order"}
    for i, task in enumerate(tasks):
        if i:
            yield "\n\n"
        if stream and not i and (task == "attraction" or task in AGENTS):
            query = queries.get(task) or prompt
            try:
                if task == "attraction":
                    yield from stream_recommend(query, llm, preference=preference)
                else:
                    yield from agent_parts(AGENTS[task], query, history, llm, preference, True)
            except Exception as exc:
                logger.error("流式响应失败 %s", type(exc).__name__)
                if len(tasks) == 1:
                    raise
                yield "该项暂不可用，请稍后重试。"
        else:
            yield jobs[i].result() if i in jobs else run(task)


def route(prompt, intent_result, history, llm):
    return "".join(route_parts(prompt, intent_result, history, llm))
