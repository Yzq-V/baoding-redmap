# -*- coding: utf-8 -*-
"""把 web/sql/coords.csv（106 条高德坐标）导入 site_coord 表。

用法：python db/import_coords.py（先设置 REDMAP_DB_PASSWORD 等环境变量）
可重复执行（先清空再插）。
"""
import csv
import os
import sys

import pymysql

CSV_PATH = os.environ.get("REDMAP_COORDS_CSV", "web/sql/coords.csv")
DB = dict(host=os.environ.get("REDMAP_DB_HOST", "localhost"),
          user=os.environ.get("REDMAP_DB_USER", "root"),
          password=os.environ.get("REDMAP_DB_PASSWORD", "change_me"),
          database=os.environ.get("REDMAP_DB_NAME", "red_memory"), charset="utf8mb4")


def main():
    conn = pymysql.connect(**DB)
    cur = conn.cursor()

    # 表里补三列：POI 原名 / POI 地址 / 采集备注
    cur.execute("SHOW COLUMNS FROM site_coord")
    cols = {r[0] for r in cur.fetchall()}
    for name, ddl in (
        ("poi_name", "ADD COLUMN poi_name VARCHAR(100) NULL AFTER match_level"),
        ("poi_address", "ADD COLUMN poi_address VARCHAR(200) NULL AFTER poi_name"),
        ("note", "ADD COLUMN note VARCHAR(255) NULL AFTER poi_address"),
    ):
        if name not in cols:
            cur.execute("ALTER TABLE site_coord " + ddl)
            print("已加列", name)

    with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print("CSV 行数", len(rows))

    cur.execute("DELETE FROM site_coord")
    sql = ("INSERT INTO site_coord "
           "(site_id, lat, lng, map_source, match_level, poi_name, poi_address, note) "
           "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)")
    data = [(
        int(r["site_id"]), r["lat"], r["lng"],
        (r.get("map_source") or "高德地图")[:30],
        (r.get("match_level") or "")[:20] or None,
        (r.get("poi_name") or "")[:100] or None,
        (r.get("poi_address") or "")[:200] or None,
        (r.get("note") or "")[:255] or None,
    ) for r in rows]
    cur.executemany(sql, data)
    conn.commit()

    cur.execute("""SELECT COUNT(*), SUM(lat IS NOT NULL AND lng IS NOT NULL),
                          SUM(match_level='geocode'), SUM(match_level='exact'),
                          SUM(match_level='fuzzy')
                   FROM site_coord""")
    print("入库结果 总数/有坐标/geocode/exact/fuzzy =", cur.fetchone())

    cur.execute("""SELECT COUNT(*) FROM site s
                   LEFT JOIN site_coord c ON c.site_id = s.id
                   WHERE c.id IS NULL""")
    print("site 表里没有坐标的条数 =", cur.fetchone()[0])

    conn.close()


if __name__ == "__main__":
    sys.exit(main())
