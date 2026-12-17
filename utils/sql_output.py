"""解析天气和票务模型输出的追问 JSON、票种及查询语句。"""
import json
import re


def parse_sql_output(output, *, ticket=False):
    # 小模型有时在正确的 SELECT 之后继续生成下一轮提示词示例。
    output = re.split(r"\n\s*-\s*对话\s*[:：]", output, maxsplit=1)[0]
    # 模型可能把 JSON 和 SQL 分别包裹，也可能把两者放在同一块。
    text = re.sub(r"^\s*```(?:json|sql)?[ \t]*|```\s*$", "", output,
                  flags=re.I | re.M).strip()
    metadata = {}
    if text.startswith("{"):
        metadata, end = json.JSONDecoder().raw_decode(text)
        if metadata.get("status") == "input_required":
            if not metadata.get("message"):
                raise ValueError("缺少追问内容")
            return metadata
        text = metadata.get("sql", text[end:]).strip()
    # 部分模型会原样重复整个查询。仅对完全相同的语句去重。
    parts = re.split(r"\n\s*(?=SELECT\b)", text, flags=re.I)
    if len(parts) > 1 and all(part.strip() == parts[0].strip() for part in parts):
        text = parts[0].strip()
    if not re.match(r"SELECT\b", text, re.I) or ";" in text.removesuffix(";"):
        raise ValueError("需要一条 SELECT 语句")
    result = {"status": "sql", "sql": text}
    if ticket:
        if metadata.get("type") not in ("train", "flight", "concert"):
            raise ValueError("缺少有效票种")
        result["type"] = metadata["type"]
    return result
