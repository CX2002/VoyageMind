"""从携程公开城市景点目录提取名称、分类、区域等事实，保留来源。"""
import json
import re
import time
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

CITIES = {
    "杭州":"hangzhou14", "北京":"beijing1", "上海":"shanghai2", "成都":"chengdu104",
    "广州":"guangzhou152", "南京":"nanjing9", "苏州":"suzhou11", "西安":"xian7",
    "厦门":"xiamen21", "重庆":"chongqing158", "深圳":"shenzhen26", "青岛":"qingdao5",
    "武汉":"wuhan145", "长沙":"changsha148", "大理":"dali31", "丽江":"lijiang32",
    "桂林":"guilin28", "天津":"tianjin154", "哈尔滨":"harbin151", "香港":"hongkong38",
}
OUTPUT = Path(__file__).resolve().parents[1] / "rag" / "places.json"


def collect(city, slug):
    response = requests.get(f"https://you.ctrip.com/sight/{slug}.html", timeout=10)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    if not soup.title or city not in soup.title.text:
        raise ValueError("城市校验失败")
    results = []
    for card in soup.select('[class*="baseInfoModule_box"]'):
        link = card.select_one('a[href*="/sight/"]')
        if not link:
            continue
        url = link["href"].split("?")[0]
        if not url.startswith("https://you.ctrip.com/sight/"):
            continue
        tags = [t.text.strip() for t in card.select('[class*="rankInfoModule_tag_text"]')]
        district = card.select_one('[class*="distanceView_desc-text"]')
        level = card.select_one('[class*="titleModule_level-text"]')
        fields = []
        if district and not district.text.startswith("距"):
            fields.append("区域：" + district.text)
        if level and re.fullmatch("[1-5]A", level.text):
            fields.append("景区等级：" + level.text)
        if tags:
            fields.append("游览主题：" + "、".join(tags))
        if fields and link.text.strip():
            results.append(dict(city=city, name=link.text.strip(), facts=fields, url=url,
                                collected=date.today().isoformat()))
    return results


if __name__ == "__main__":
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else []
    records = {r["url"]:r for r in previous}
    for city, slug in CITIES.items():
        try:
            entries = collect(city, slug)
            records.update({r["url"]:r for r in entries})
            print(city, len(entries), flush=True)
        except (ValueError, requests.RequestException) as exc:
            print(city, type(exc).__name__, flush=True)
        time.sleep(1)
    if records:
        tmp = OUTPUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(records.values()), ensure_ascii=False, indent=2))
        tmp.replace(OUTPUT)
