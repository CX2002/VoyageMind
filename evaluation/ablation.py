"""python -m evaluation.ablation  使用相同候选库和标注，不调用生成模型。"""
import csv
import json
from pathlib import Path
from rag import GuideIndex, all_guides, embed, EMBED_MODEL


def evaluate(index, name, output):
    root = Path(__file__).parent
    with (root / name).open(encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    assert all(r["expected_source"] in {g.source for g in index.guides} for r in rows)
    vectors = embed([r["user_input"] for r in rows])
    report = {"model":EMBED_MODEL, "count":len(rows), "guides":len(index.guides),
              "corpus":index.fingerprint, "metrics":{}, "rows":[]}
    for row, vector in zip(rows, vectors):
        result = {"query":row["user_input"], "expected":row["expected_source"]}
        for mode in ("bm25","dense","rrf","weighted","rerank"):
            hits = index.search(row["user_input"], 5, mode, vector)
            result[mode] = [g.source for g in hits]
        report["rows"].append(result)
    for mode in ("bm25","dense","rrf","weighted","rerank"):
        ranks = [r[mode].index(r["expected"])+1 if r["expected"] in r[mode] else 0 for r in report["rows"]]
        report["metrics"][mode] = {"hit1":ranks.count(1), "hit2":sum(0 < r <= 2 for r in ranks),
            "mrr5":round(sum(1/r for r in ranks if r)/len(rows),4)}
    (root / output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(report["metrics"])


if __name__ == "__main__":
    index = GuideIndex(all_guides())
    evaluate(index, "questions.tsv", "ablation_results.json")
    evaluate(index, "extra_questions.tsv", "extra_results.json")
