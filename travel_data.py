"""定期采集，页面和对话共享最新的有效快照。"""
import json
import logging
import os
import sys
import time
from threading import Lock
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pymysql
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))
CITIES = {
    "北京": ("101010100",39.9,116.4), "上海": ("101020100",31.23,121.47),
    "杭州": ("101210101",30.27,120.15), "西安": ("101110101",34.26,108.94),
    "广州": ("101280101",23.13,113.26), "成都": ("101270101",30.57,104.07),
    "南京": ("101190101",32.06,118.8), "苏州": ("101190401",31.3,120.59),
    "深圳": ("101280601",22.54,114.06), "郑州": ("101180101",34.75,113.62),
    "武汉": ("101200101",30.59,114.31), "长沙": ("101250101",28.23,112.94),
    "重庆": ("101040100",29.56,106.55), "青岛": ("101120201",36.07,120.38),
    "天津": ("101030100",39.13,117.2), "厦门": ("101230201",24.48,118.09),
    "哈尔滨": ("101050101",45.8,126.53), "桂林": ("101300501",25.27,110.29),
    "丽江": ("101291401",26.86,100.23), "大理": ("101290201",25.61,100.27),
    "香港": ("101320101",22.32,114.17),
}
ROUTES = {"西安 → 北京":"xian-beijing","北京 → 上海":"beijing-shanghai",
          "上海 → 杭州":"shanghai-hangzhou","广州 → 深圳":"guangzhou-shenzhen",
          "成都 → 重庆":"chengdu-chongqing","南京 → 杭州":"nanjing-hangzhou",
          "郑州 → 北京":"zhengzhou-beijing","北京 → 郑州":"beijing-zhengzhou",
          "郑州 → 西安":"zhengzhou-xian","上海 → 苏州":"shanghai-suzhou",
          "广州 → 长沙":"guangzhou-changsha","武汉 → 北京":"wuhan-beijing"}
ZONE = ZoneInfo("Asia/Shanghai")


def database():
    return pymysql.connect(host=os.getenv("MYSQL_HOST","localhost"), user=os.getenv("MYSQL_USER","root"),
                           password=os.environ["MYSQL_PASSWORD"], database=os.getenv("MYSQL_DATABASE","travel_rag"),
                           charset="utf8mb4", autocommit=True, connect_timeout=5)


def reserve_request():
    """跨会话原子计数，限制公开演示站每天触发的模型问答轮次。"""
    with database() as db, db.cursor() as cursor:
        day = datetime.now(ZONE).date()
        cursor.execute("INSERT IGNORE INTO voyage_usage VALUES (%s,0)", (day,))
        cursor.execute("UPDATE voyage_usage SET calls=calls+1 WHERE day_key=%s AND calls<%s",
                       (day,int(os.getenv("VOYAGE_DAILY_LIMIT","100"))))
        return cursor.rowcount == 1


_live_cache = {}
_live_locks = {(kind, name): Lock() for kind, items in (("weather", CITIES), ("tickets", ROUTES)) for name in items}


def live_snapshot(kind, name):
    key = kind, name
    if key not in _live_locks:
        raise LookupError("不支持的城市或线路")
    with _live_locks[key]:
        cached = _live_cache.get(key)
        if cached and time.monotonic() < cached[0] and cached[1][2].date() == datetime.now(ZONE).date():
            return cached[1]
        try:
            rows, source = weather(CITIES[name], False) if kind == "weather" else trains(ROUTES[name])
        except (requests.RequestException, LookupError, ValueError, TypeError, AttributeError) as exc:
            logging.warning("获取 %s 数据失败 %s", kind, type(exc).__name__)
            return [], "", None
        result = rows, source, datetime.now(ZONE).replace(microsecond=0)
        if rows:
            _live_cache[key] = time.monotonic() + 900, result
        return result


def snapshot(kind, name):
    if os.getenv("SMARTVOYAGE_FEED") == "live":
        return live_snapshot(kind, name)
    if not os.getenv("MYSQL_PASSWORD"):
        raise LookupError("未配置 MySQL")
    with database() as db, db.cursor() as cursor:
        cursor.execute("SELECT payload,source,updated FROM voyage_feed WHERE kind=%s AND name=%s", (kind,name))
        row = cursor.fetchone()
        if row:
            return json.loads(row[0]), row[1], row[2]
    return [], "", None


def trains(slug):
    url = f"https://trains.ctrip.com/trainbooking/{slug}/"
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    script = BeautifulSoup(response.content,"html.parser").find(id="__NEXT_DATA__")
    data = json.loads(script.string)["props"]["pageProps"]["initialState"]["trainSearchInfo"]
    rows = []
    for item in data["trainInfoList"]:
        rows.append({"车次":item["trainNumber"],"出发站":item["departureStationName"],
                     "出发时间":item["departureTime"],"到达站":item["arrivalStationName"],
                     "到达时间":item["arrivalTime"],"历时":item["duration"],
                     "参考起价（元）":item.get("startPrice")})
    return rows, url


def condition(code):
    if code == 0:
        return "晴"
    if code <= 3:
        return "多云" if code < 3 else "阴"
    if code in (45,48):
        return "雾"
    if code >= 95:
        return "雷雨"
    if 71 <= code <= 77 or code in (85,86):
        return "雪"
    return "雨"


def weather(coords, use_qweather):
    location, lat, lon = coords
    if use_qweather:
        host = os.environ["QWEATHER_HOST"]
        reply = requests.get(f"https://{host}/v7/weather/3d",params={"location":location},
                             headers={"X-QW-Api-Key":os.environ["QWEATHER_KEY"]},timeout=8)
        reply.raise_for_status()
        rows = [{"日期":r["fxDate"],"白天":r["textDay"],"夜间":r["textNight"],
                 "最低温 °C":int(r["tempMin"]),"最高温 °C":int(r["tempMax"]),
                 "降水 mm":float(r["precip"]),"湿度 %":int(r["humidity"]),
                 "风向":r["windDirDay"],"风力":r["windScaleDay"],
                 "紫外线":int(r["uvIndex"])} for r in reply.json()["daily"]]
        return rows,"https://www.qweather.com/"
    response = requests.get("https://api.open-meteo.com/v1/forecast", timeout=12, params={
        "latitude":lat,"longitude":lon,"timezone":"Asia/Shanghai","forecast_days":3,
        "daily":"weather_code,temperature_2m_min,temperature_2m_max,precipitation_sum,"
                "wind_speed_10m_max,uv_index_max,relative_humidity_2m_mean"})
    response.raise_for_status()
    d = response.json()["daily"]
    return [{"日期":day,"白天":condition(d["weather_code"][i]),"夜间":condition(d["weather_code"][i]),
             "最低温 °C":d["temperature_2m_min"][i],"最高温 °C":d["temperature_2m_max"][i],
             "降水 mm":d["precipitation_sum"][i],"湿度 %":round(d["relative_humidity_2m_mean"][i]),
             "风力":f"{round(d['wind_speed_10m_max'][i])} km/h","紫外线":round(d["uv_index_max"][i])}
            for i,day in enumerate(d["time"])],"https://open-meteo.com/"


def refresh(kind):
    records = CITIES if kind == "weather" else ROUTES
    primary = bool(os.getenv("QWEATHER_HOST") and os.getenv("QWEATHER_KEY"))
    failures = []
    with database() as db, db.cursor() as cursor:
        cursor.execute("CREATE TABLE IF NOT EXISTS voyage_usage (day_key DATE PRIMARY KEY,calls INT NOT NULL)")
        cursor.execute("""CREATE TABLE IF NOT EXISTS voyage_feed (
            kind VARCHAR(16), name VARCHAR(64), payload JSON NOT NULL, source VARCHAR(255),
            updated DATETIME NOT NULL, PRIMARY KEY(kind,name)) DEFAULT CHARSET=utf8mb4""")
        for name, value in records.items():
            try:
                if kind == "weather":
                    try:
                        rows, source = weather(value, primary)
                    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
                        if not primary:
                            raise
                        logging.warning("和风天气 %s，切换备用源",type(exc).__name__)
                        primary = False
                        rows, source = weather(value, False)
                else:
                    rows, source = trains(value)
                if not rows:
                    raise ValueError("空数据")
                cursor.execute("""INSERT INTO voyage_feed VALUES (%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE payload=VALUES(payload),source=VALUES(source),updated=VALUES(updated)""",
                    (kind,name,json.dumps(rows,ensure_ascii=False),source,datetime.now(ZONE)))
                print(name,len(rows),source,flush=True)
            except Exception as exc:
                failures.append(name)
                logging.error("%s %s",name,type(exc).__name__)
            time.sleep(1)
    if failures:
        raise SystemExit("更新失败 " + ", ".join(failures))


if __name__ == "__main__":
    if sys.argv[1:] not in (["weather"],["tickets"]):
        raise SystemExit("python travel_data.py weather|tickets")
    refresh(sys.argv[1])
