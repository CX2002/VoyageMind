"""RAGAS 0.4 的四项评测。按样本和指标保存进度，重跑只补缺失项。"""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean

import ollama
import ragas
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError
from ragas.embeddings.base import BaseRagasEmbedding
from ragas.llms.base import InstructorBaseRagasLLM
from ragas.metrics.collections import AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness

from config import Config
from rag import EMBED_MODEL, embed

ROOT = Path(__file__).parent
REPORT = ROOT / "ragas_results.json"
conf = Config()
JUDGE = os.getenv("SMARTVOYAGE_JUDGE", conf.model_name if conf.cloud else "qwen2.5:3b")
SYSTEM = "按任务要求输出 JSON，文本字段使用简洁中文。二元判断只用 0 或 1。"


model_lock = asyncio.Lock()


class CloudJudge(InstructorBaseRagasLLM):
    """将 RAGAS 的评审输出结构作为工具定义发给 在线模型。"""

    def __init__(self):
        self.llm = conf.chat_model(model=JUDGE, temperature=0, timeout=60, max_retries=2)
        self.slots = asyncio.Semaphore(4)

    def generate(self, prompt, response_model):
        kwargs = {"method": "function_calling"} if conf.deepseek else {}
        chain = self.llm.with_structured_output(response_model, **kwargs)
        messages = [("system", SYSTEM), ("human", prompt)]
        try:
            verdict = chain.invoke(messages)
            if verdict is not None:
                return verdict
        except (ValidationError, OutputParserException):
            pass
        # 工具参数格式不完整时，按原 RAGAS 提示词中的 schema 重新请求并严格校验。
        raw = self.llm.invoke(messages).text.strip()
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```")
        return response_model.model_validate_json(raw.strip())

    async def agenerate(self, prompt, response_model):
        async with self.slots:
            return await asyncio.to_thread(self.generate, prompt, response_model)


class LocalJudge(InstructorBaseRagasLLM):
    """让 Ollama 按 RAGAS 提供的 Pydantic schema 返回结构化判定。"""

    def generate(self, prompt, response_model):
        result = ollama.chat(
            model=JUDGE,
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            format=response_model.model_json_schema(),
            options={"temperature": 0, "num_predict": 768},
        )
        return response_model.model_validate_json(result.message.content)

    async def agenerate(self, prompt, response_model):
        async with model_lock:
            return await asyncio.to_thread(self.generate, prompt, response_model)


class LocalEmbedding(BaseRagasEmbedding):
    def embed_text(self, text, **kwargs):
        return embed([text])[0].tolist()

    async def aembed_text(self, text, **kwargs):
        async with model_lock:
            return await asyncio.to_thread(self.embed_text, text)


def checkpoint(report):
    for name in report["metrics"]:
        scores = [row[name] for row in report["rows"] if name in row]
        report["summary"][name] = {"mean": mean(scores) if scores else None, "valid": len(scores)}
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(REPORT)


async def main():
    data = (ROOT / "samples.json").read_bytes()
    samples = json.loads(data)
    rows = samples["rows"]
    judge = CloudJudge() if conf.cloud else LocalJudge()
    metrics = {
        "answer_relevancy": (AnswerRelevancy(judge, LocalEmbedding(), strictness=1), ["response"]),
        "context_precision": (ContextPrecision(judge), ["reference", "retrieved_contexts"]),
        "context_recall": (ContextRecall(judge), ["reference", "retrieved_contexts"]),
        "faithfulness": (Faithfulness(judge), ["response", "retrieved_contexts"]),
    }
    config = dict(samples_sha256=hashlib.sha256(data).hexdigest(), judge=JUDGE,
                  embedding=EMBED_MODEL, ragas=ragas.__version__, strictness=1)
    report = dict(config=config, metrics=list(metrics), summary={},
                  rows=[{"user_input": r["user_input"]} for r in rows])
    if REPORT.exists():
        previous = json.loads(REPORT.read_text(encoding="utf-8"))
        if previous["config"] == config:
            report = previous
    for k in (1, 2):
        hits = sum(r["expected_source"] in r["sources"][:k] for r in rows)
        report["summary"][f"hit@{k}"] = {"hits": hits, "count": len(rows), "rate": hits / len(rows)}

    async def score(index, name, metric, fields):
        result = report["rows"][index]
        if name in result:
            return
        row = rows[index]
        args = {key: row[key] for key in fields}
        try:
            value = (await metric.ascore(user_input=row["user_input"], **args)).value
            if not math.isfinite(value) or not -1 <= value <= 1:
                raise ValueError(f"无效得分 {value}")
            result[name] = float(value)
            result.pop(name + "_error", None)
        except Exception as exc:
            result[name + "_error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
        print(name, index + 1, result.get(name, result.get(name + "_error")), flush=True)
        checkpoint(report)

    for name, (metric, fields) in metrics.items():
        # 本地反向提问先排队再计算向量，云端评审并发数由 CloudJudge 限制。
        if conf.cloud or name == "answer_relevancy":
            await asyncio.gather(*(score(i, name, metric, fields) for i in range(len(rows))))
        else:
            for i in range(len(rows)):
                await score(i, name, metric, fields)
    print(report["summary"])
    if any(report["summary"][name]["valid"] != len(rows) for name in metrics):
        raise SystemExit("部分指标无效，请检查报告中的 error 字段，重跑可补评。")


if __name__ == "__main__":
    asyncio.run(main())
