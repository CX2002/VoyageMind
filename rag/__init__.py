"""旅行资料的父子分块、混合检索与引用生成。"""
import hashlib
import json
import logging
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import ollama
from rank_bm25 import BM25Okapi

from dotenv import load_dotenv
from main_prompts import VoyageMindPrompts

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
GUIDES = Path(__file__).with_name("guides.md")
EMBED_MODEL = os.getenv("SMARTVOYAGE_EMBED_MODEL", "bge-m3")
NO_MATCH = "暂无匹配的旅行资料，请补充城市或景点名称。"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Guide:
    city: str
    title: str
    passages: tuple[str, ...]
    url: str = ""

    @property
    def source(self):
        return f"{self.city}·{self.title}"

    @property
    def text(self):
        return self.source + "\n" + "\n".join(self.passages)


def split_guides(markdown):
    guides = []
    for section in re.split(r"(?m)^# ", markdown):
        if not section.strip():
            continue
        city, *sections = re.split(r"(?m)^## ", section)
        for block in sections:
            title, *lines = [line.strip() for line in block.splitlines() if line.strip()]
            if not lines:
                raise ValueError(f"{title} 缺少游览建议")
            guides.append(Guide(city.strip(), title, tuple(lines)))
    if not guides:
        raise ValueError("未找到旅行资料")
    return guides


def tokens(text):
    # 中文连续双字词保留景点名中的局部匹配，英文和数字按词切分。
    terms = []
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower()):
        if word.isascii() or len(word) == 1:
            terms.append(word)
        else:
            terms.extend(word[i:i + 2] for i in range(len(word) - 1))
    return terms


def embed(texts):
    client = ollama.Client(host="http://127.0.0.1:11434", timeout=120, trust_env=False)
    vectors = []
    for start in range(0, len(texts), 32):
        vectors.extend(client.embed(model=EMBED_MODEL, input=texts[start:start+32]).embeddings)
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if len(matrix) != len(texts) or not np.all(norms > 0):
        raise ValueError("无效的旅行资料向量")
    return matrix / norms


class GuideIndex:
    def __init__(self, guides, encoder=embed):
        self.guides = guides
        self.encoder = encoder
        self.parents = []
        children = []
        for parent, guide in enumerate(guides):
            for passage in guide.passages:
                children.append(f"{guide.source} {passage}")
                self.parents.append(parent)
        self.fingerprint = hashlib.sha256(repr((guides, EMBED_MODEL, getattr(encoder, "__name__", type(encoder).__name__))).encode()).hexdigest()
        self.bm25 = BM25Okapi([tokens(child) for child in children])
        self.vectors = encoder(children)

    def search(self, query, top_k=2, mode="rerank", vector=None):
        if not query.strip() or top_k <= 0:
            return []
        if mode not in ("bm25", "dense", "rrf", "weighted", "rerank"):
            raise ValueError(mode)
        cities = {g.city for g in self.guides if g.city in query}
        channels = []
        if mode != "dense":
            lexical = self.bm25.get_scores(tokens(query))
            channels.append((lexical, 0))
        if mode != "bm25":
            semantic = self.vectors @ (self.encoder([query])[0] if vector is None else vector)
            channels.append((semantic, 0.45))
        # 每路取前 10 个子块，按 RRF 融合。同一父块只保留最高分，避免长文占优。
        scores = defaultdict(float)
        for similarities, floor in channels:
            rank = 0
            for child in np.argsort(-similarities, kind="stable"):
                if similarities[child] <= floor:
                    break
                parent = self.parents[child]
                if cities and self.guides[parent].city not in cities:
                    continue
                rank += 1
                scores[child] += 1 / (60 + rank)
                if rank == 10:
                    break
        parents = {}
        for child in sorted(scores, key=scores.get, reverse=True):
            parents.setdefault(self.parents[child], scores[child])
        ranked = list(parents)
        if mode in ("weighted", "rerank") and len(ranked) > 1:
            # 在父文档层合并不同段落的匹配，保留两路的一致性信号。
            candidates = ranked
            rows = defaultdict(list)
            for i, parent in enumerate(self.parents):
                if parent in candidates:
                    rows[parent].append(i)
            max_lex = max(1e-8, max(lexical[rows[p]].max() for p in candidates))
            def relevance(p):
                idx = rows[p]
                dense = semantic[idx].max()
                if mode == "rerank":
                    # 语义分数优先，分数相同时保留 RRF 顺序。
                    return dense
                exact = float(self.guides[p].title in query)
                return (0.45 * dense + 0.30 * lexical[idx].max() / max_lex
                        + 0.15 * parents[p] * 30 + 0.10 * exact)
            ranked = sorted(candidates, key=relevance, reverse=True)
        return [self.guides[i] for i in ranked[:top_k]]


def compact_vectors(texts):
    """小内存部署使用带同义词扩展的字词哈希向量。"""
    from zlib import crc32

    matrix = np.zeros((len(texts), 2048), dtype=np.float32)
    aliases = ("亲子 遛娃 孩子 小朋友 儿童", "长辈 老人 老年", "拍照 摄影 拍摄",
               "夜游 夜景 灯光", "登山 爬山 登高", "散步 漫步 慢走")
    for row, text in enumerate(texts):
        for group in aliases:
            if any(word in text for word in group.split()):
                text += " " + group
        for word in tokens(text):
            matrix[row, crc32(word.encode()) % matrix.shape[1]] += 1
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1)


@lru_cache(maxsize=1)
def catalog(markdown, places):
    records = {(g.city, g.title): g for g in split_guides(markdown)}
    for item in json.loads(places):
        key = item["city"], item["name"]
        original = records.get(key)
        passages = original.passages if original else ()
        records[key] = Guide(*key, passages + tuple(item["facts"]), item["url"])
    return tuple(records.values())


def all_guides():
    extra = GUIDES.with_name("places.json")
    places = extra.read_text(encoding="utf-8") if extra.exists() else "[]"
    return catalog(GUIDES.read_text(encoding="utf-8"), places)


@lru_cache(maxsize=1)
def build_index(guides):
    encoder = compact_vectors if os.getenv("SMARTVOYAGE_COMPACT") == "1" else embed
    return GuideIndex(guides, encoder)


def retrieve(query):
    from rag.cache import cached_ids
    guides = all_guides()
    index = build_index(guides)
    mode = os.getenv("SMARTVOYAGE_RANKING", "rerank")
    def lookup():
        matches = index.search(query, mode=mode)
        cities = {g.city for g in guides if g.city in query}
        named = [g for g in guides if g.title in query and (not cities or g.city in cities)]
        # 保留显式点名的多景点请求，单个地名可能只是路线起点。
        result = list(dict.fromkeys(named + matches))[:3] if len(named) >= 2 else matches
        return [guides.index(g) for g in result]
    key = hashlib.sha256(repr((index.fingerprint, mode, query)).encode()).hexdigest()
    return [guides[i] for i in cached_ids(key, len(guides), lookup)]


def generate(query, guides, llm):
    if not guides:
        return NO_MATCH
    context = "\n\n".join(guide.text for guide in guides)
    chain = VoyageMindPrompts.attraction_prompt() | llm
    return chain.invoke({"query": query, "context": context}).text.strip()


def recommend(query, llm, selected=None, preference=""):
    try:
        guides = selected or retrieve(query)
        answer = generate(query + preference, guides, llm)
    except Exception:
        logger.exception("旅行资料检索或生成失败")
        return "旅行资料服务暂不可用，请检查嵌入模型和对话模型。"
    if not guides or NO_MATCH in answer:
        return NO_MATCH
    sources = "、".join(f"[{g.source}]({g.url})" if g.url else g.source for g in guides)
    return f"{answer}\n\n检索资料：{sources}"


def plan(query, guides, llm, *, origin=""):
    """生成可执行的游览顺序，返回 (文字回答, 站点列表)。"""
    if not guides:
        return NO_MATCH, []
    context = "\n\n".join(guide.text for guide in guides)
    summary = ""
    stops = []
    titles = {guide.title for guide in guides}
    remaining = titles.copy()
    try:
        raw = (VoyageMindPrompts.itinerary_prompt() | llm).invoke(
            {"query": query, "context": context}).text
        matched = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(matched.group() if matched else raw)
        summary = str(data.get("summary", "")).strip()
        for stop in (data.get("stops") or [])[:5]:
            name = str(stop.get("name", "")).strip().removeprefix(guides[0].city + "·")
            if name in remaining:
                remaining.remove(name)
                stops.append({"time": str(stop.get("time", "")).strip(), "name": name,
                              "stay": str(stop.get("stay", "")).strip(),
                              "tip": str(stop.get("tip", "")).strip()})
    except Exception:
        logger.exception("路线规划结果解析失败")
    if remaining or not summary or (origin in titles and stops[0]["name"] != origin):
        ordered = sorted(guides, key=lambda g: g.title != origin)
        stops = [{"name":g.title, "time":"", "stay":"", "tip":""} for g in ordered]
        summary = "未获得完整规划，先列出所选景点供参考。"
    if origin and stops[0]["name"] != origin:
        stops.insert(0, {"name":origin, "time":"", "stay":"", "tip":""})
    if origin:
        stops[0]["origin"] = True
        stops[0]["visit"] = origin in titles
    summary = " → ".join(stop["name"] for stop in stops) + "\n\n" + summary
    sources = "、".join(f"[{g.source}]({g.url})" if g.url else g.source for g in guides)
    return f"{summary}\n\n检索资料：{sources}", stops


def stream_recommend(query, llm, selected=None, preference=""):
    guides = selected or retrieve(query)
    if not guides:
        yield NO_MATCH
        return
    chain = VoyageMindPrompts.attraction_prompt() | llm
    content = ""
    for chunk in chain.stream({"query":query + preference, "context":"\n\n".join(g.text for g in guides)}):
        if chunk.text:
            content += chunk.text
            yield chunk.text
    if not content.strip():
        raise ValueError("模型没有返回内容")
    if NO_MATCH not in content:
        yield "\n\n检索资料：" + "、".join(f"[{g.source}]({g.url})" if g.url else g.source for g in guides)
