"""天气、票务、景点页面的数据读取，只做数据加工，不依赖任何 Web 框架。"""
import pymysql

from travel_data import CITIES, ROUTES, snapshot


def feed(kind, name):
    """读取已采集的快照，返回 (数据行, 来源地址, 更新时间)。"""
    if name not in (CITIES if kind == "weather" else ROUTES):
        raise LookupError("未知的查询项")
    rows, url, updated = snapshot(kind, name)
    if not rows:
        raise LookupError("该选项暂时没有数据")
    return rows, url, updated


def options(kind):
    return list(CITIES if kind == "weather" else ROUTES)


def guides():
    """按城市分组的景点资料，检索依赖的模块按需加载。"""
    from rag import all_guides

    grouped = {}
    for guide in all_guides():
        grouped.setdefault(guide.city, []).append(
            {"title": guide.title, "passages": list(guide.passages), "url": guide.url}
        )
    return dict(sorted(grouped.items()))


def selected(city, titles):
    """把页面勾选的景点还原成 Guide 对象，交给检索生成路线。"""
    from rag import all_guides

    wanted = {title for title in titles if title}
    return [guide for guide in all_guides() if guide.city == city and guide.title in wanted]
