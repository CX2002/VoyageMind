"""轻量 A2A 客户端：只用 requests 走 HTTP，避免把 python_a2a 的整条依赖链带进 Web 进程。"""
import uuid

import requests

SERVICES = {
    "WeatherQueryAssistant": ("天气查询", "http://localhost:5005"),
    "TicketQueryAssistant": ("票务查询", "http://localhost:5006"),
    "TicketOrderAssistant": ("模拟预订", "http://localhost:5007"),
}
TASK_TIMEOUT = 120


def agent_card(name, timeout=5):
    """读取专家服务的 Agent Card，服务未启动时返回空字典。"""
    url = SERVICES[name][1]
    try:
        reply = requests.get(f"{url}/.well-known/agent.json", timeout=timeout)
        reply.raise_for_status()
        return reply.json()
    except (requests.RequestException, ValueError):
        return {}


def send_task(name, text, timeout=TASK_TIMEOUT):
    """按 A2A 协议发送 tasks/send，返回 (任务状态, 文本)。"""
    url = SERVICES[name][1]
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tasks/send",
        "params": {
            "id": f"task-{uuid.uuid4()}",
            "message": {"role": "user", "content": {"type": "text", "text": text}},
        },
    }
    reply = requests.post(f"{url}/tasks/send", json=payload, timeout=timeout)
    reply.raise_for_status()
    result = reply.json().get("result") or {}
    status = result.get("status") or {}
    parts = (result.get("artifacts") or [{}])[0].get("parts") or [{}]
    message = (status.get("message") or {}).get("content") or {}
    return status.get("state", ""), parts[0].get("text") or message.get("text", "")
