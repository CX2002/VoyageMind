import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from main_prompts import VoyageMindPrompts


def recognize_intent(llm, query, history):
    chain = VoyageMindPrompts.intent_prompt() | llm
    result = chain.invoke({
        "conversation_history": "\n".join(history.split("\n")[-6:]),
        "query": query,
        "current_date": datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(),
    })
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", result.text.strip(), flags=re.I)
    data = json.loads(raw)
    intents = data.get("intents")
    if not isinstance(intents, list) or not all(isinstance(item, str) for item in intents):
        raise ValueError("意图列表格式错误")
    return intents, data.get("user_queries") or {}, data.get("follow_up_message") or ""
