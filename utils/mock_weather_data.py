#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件名: mock_weather_data.py
描述: 生成未来30天的模拟天气数据并写入 weather_data 表
     （和风天气 API Key 欠费时的替代方案，数据结构与其一致）
"""
import random
from datetime import datetime, timedelta

import mysql.connector

db_config = {
    "host": "localhost",
    "user": "root",
    "password": "root",
    "database": "travel_rag",
    "charset": "utf8mb4"
}

# 各城市 10 月气候特征的合理范围: (白天高温范围, 夜间低温范围, 常见天气)
CITY_PROFILES = {
    "北京": ((12, 22), (2, 10), ["晴", "多云", "阴", "小雨"]),
    "上海": ((18, 26), (12, 19), ["多云", "晴", "阴", "小雨", "阵雨"]),
    "西安": ((15, 24), (7, 14), ["晴", "多云", "阴", "小雨"]),
    "广州": ((24, 32), (19, 25), ["多云", "阵雨", "雷阵雨", "晴"]),
    "深圳": ((25, 32), (21, 26), ["多云", "阵雨", "雷阵雨", "晴"]),
}

WIND_DIRS = ["北风", "东北风", "东风", "东南风", "南风", "西南风", "西风", "西北风"]
MOON_PHASES = [("新月", "800"), ("蛾眉月", "801"), ("上弦月", "802"), ("盈凸月", "803"),
               ("满月", "804"), ("亏凸月", "805"), ("下弦月", "806"), ("残月", "807")]
# 天气描述 -> 图标代码 简单映射
ICON_MAP = {"晴": "100", "多云": "101", "少云": "102", "阴": "104",
            "小雨": "305", "阵雨": "300", "雷阵雨": "302"}


def gen_day(city, fx_date, day_index):
    hi_range, lo_range, weathers = CITY_PROFILES[city]
    text_day = random.choice(weathers)
    text_night = random.choice(weathers)
    temp_max = random.randint(*hi_range)
    temp_min = random.randint(*lo_range)
    # 降水: 雨天有降水量
    precip = round(random.uniform(0.5, 15.0), 1) if "雨" in text_day else 0.0
    sunrise_h = 6 + day_index // 30  # 粗略模拟日出逐渐变晚
    moon_phase, moon_icon = MOON_PHASES[day_index % len(MOON_PHASES)]
    wind_dir = random.choice(WIND_DIRS)
    return (
        city, fx_date,
        f"0{sunrise_h}:{random.randint(0, 59):02d}", f"18:{random.randint(0, 59):02d}",
        f"2{random.randint(0, 3)}:{random.randint(0, 59):02d}", f"0{random.randint(5, 9)}:{random.randint(0, 59):02d}",
        moon_phase, moon_icon,
        temp_max, temp_min,
        ICON_MAP.get(text_day, "100"), text_day,
        ICON_MAP.get(text_night, "150"), text_night,
        random.randint(0, 359), wind_dir, random.choice(["1-3", "3-4"]), random.randint(3, 20),
        random.randint(0, 359), random.choice(WIND_DIRS), "1-3", random.randint(3, 16),
        precip, random.randint(1, 11),
        random.randint(30, 90), random.randint(1000, 1030),
        random.randint(8, 30), random.randint(0, 80),
        datetime.now()
    )


def main():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()
    today = datetime.now().date()
    insert_query = """
    INSERT INTO weather_data (
        city, fx_date, sunrise, sunset, moonrise, moonset, moon_phase, moon_phase_icon,
        temp_max, temp_min, icon_day, text_day, icon_night, text_night,
        wind360_day, wind_dir_day, wind_scale_day, wind_speed_day,
        wind360_night, wind_dir_night, wind_scale_night, wind_speed_night,
        precip, uv_index, humidity, pressure, vis, cloud, update_time
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON DUPLICATE KEY UPDATE
        text_day = VALUES(text_day), text_night = VALUES(text_night),
        temp_max = VALUES(temp_max), temp_min = VALUES(temp_min),
        precip = VALUES(precip), humidity = VALUES(humidity), update_time = VALUES(update_time)
    """
    total = 0
    for city in CITY_PROFILES:
        for i in range(30):
            fx_date = today + timedelta(days=i)
            cursor.execute(insert_query, gen_day(city, fx_date, i))
            total += 1
        conn.commit()
        print(f"{city} 30天模拟天气数据写入完成")
    cursor.close()
    conn.close()
    print(f"共写入 {total} 条记录")


if __name__ == "__main__":
    main()
