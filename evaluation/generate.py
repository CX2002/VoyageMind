"""采集实际检索与生成结果，单独保存以便复核和重评。"""
import csv
import json
from pathlib import Path


from config import Config
from rag import EMBED_MODEL, generate, retrieve

ROOT = Path(__file__).parent


def main():
    conf = Config()
    llm = conf.chat_model(timeout=90, max_retries=1)
    with (ROOT / "questions.tsv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    # 先完成所有检索，减少小内存设备上嵌入与生成模型的交替装载。
    matches = [retrieve(row["user_input"]) for row in rows]
    for row, guides in zip(rows, matches):
        row["sources"] = [g.source for g in guides]
        row["retrieved_contexts"] = [g.text for g in guides]
        row["response"] = generate(row["user_input"], guides, llm)
        print(row["user_input"], row["sources"], row["response"], flush=True)
    report = dict(model=conf.model_name, embedding=EMBED_MODEL, rows=rows)
    dest = ROOT / "samples.json"
    temp = dest.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(dest)


if __name__ == "__main__":
    main()
