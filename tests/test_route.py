# -*- coding: utf-8 -*-
"""主题线路 / 红色护照 / 时间线 / 参观计划入口 验收测试。

跑法：D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_route.py
第 5 轮：旧 /map/plan 单日页已由 /plan/ 参观计划（trip 蓝图）取代，
本脚本只验证线路模块与入口跳转；参观计划细节见 tests/test_trip.py。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
from route.lines import LINES, get_line, load_timeline

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [PASS] %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s  %s" % (name, detail))


def main():
    app = create_app()
    app.config.update(TESTING=True)
    c = app.test_client()

    print("\n=== 1. 线路定义 ===")
    check("六条线路", len(LINES) == 6, len(LINES))
    ids = set()
    for line in LINES:
        for st in line["stations"]:
            ids.add(st["site_id"])
    check("线路共引用站点", len(ids) > 0, len(ids))

    from extensions import db
    from models import Site, SiteCoord
    with app.app_context():
        valid = {r[0] for r in db.session.query(Site.id).all()}
        with_coord = {r[0] for r in db.session.query(SiteCoord.site_id).all()}
    check("站点 id 全部存在", ids <= valid, sorted(ids - valid))
    check("站点全部有坐标", ids <= with_coord, sorted(ids - with_coord))

    print("\n=== 2. 线路总览页 ===")
    r = c.get('/route/')
    h = r.get_data(as_text=True)
    check("总览 200", r.status_code == 200, r.status_code)
    check("六张卡", h.count('class="rt-card') >= 6, h.count('class="rt-card'))
    check("有按时间入口", '按时间看' in h)
    for line in LINES:
        check("卡片含 %s" % line["title"], line["title"] in h)

    print("\n=== 3. 线路详情页 ===")
    for line in LINES:
        r = c.get('/route/%s' % line["key"])
        h = r.get_data(as_text=True)
        ok = r.status_code == 200
        check("%s 详情 200" % line["key"], ok, r.status_code)
        if ok:
            check("%s 含站名" % line["key"], line["stations"][0]["site_id"] and 'rt-station' in h)
            check("%s 有朗读按钮" % line["key"], '朗读' in h)

    r = c.get('/route/nonexistent')
    check("不存在的线路 404", r.status_code == 404, r.status_code)

    print("\n=== 4. 红色护照 ===")
    r = c.get('/route/passport')
    h = r.get_data(as_text=True)
    check("护照页 200", r.status_code == 200, r.status_code)
    check("六枚章", h.count('pp-item') >= 6, h.count('pp-item'))
    check("有进度显示", '/' in h and ('集齐' in h or '未集齐' in h))

    print("\n=== 5. 时间线 ===")
    events = load_timeline()
    check("时间线有事件", len(events) > 0, len(events))
    check("事件按日期升序", all(events[i]["date"] <= events[i + 1]["date"] for i in range(len(events) - 1)))
    check("每条有标题和来源", all(e.get("title") and e.get("source_note") for e in events))

    r = c.get('/route/timeline')
    h = r.get_data(as_text=True)
    check("时间线页 200", r.status_code == 200, r.status_code)
    check("显示年份", '1931' in h and '1949' in h)
    check("有事件条目", h.count('hist-ev') >= 20, h.count('hist-ev'))

    print("\n=== 6. 参观计划入口（第 5 轮迁移到 /plan/） ===")
    r = c.get('/map/plan')
    loc = r.headers.get('Location', '')
    check("旧入口 /map/plan 302 到 /plan/",
          r.status_code == 302 and '/plan/' in loc, (r.status_code, loc))
    r = c.get('/map/plan?site_id=10')
    loc = r.headers.get('Location', '')
    check("旧入口保留 site_id",
          r.status_code == 302 and '/plan/' in loc and 'site_id=10' in loc, loc)

    r = c.get('/plan/')
    h = r.get_data(as_text=True)
    check("工作台 /plan/ 200", r.status_code == 200, r.status_code)
    check("工作台含设置表单控件",
          all(k in h for k in ('name="origin"', 'name="days"', 'name="start"',
                               'name="end"', 'name="pace"', 'name="mode"',
                               'name="scope"')),
          [k for k in ('origin', 'days', 'start', 'end', 'pace', 'mode', 'scope')
           if ('name="%s"' % k) not in h])
    check("工作台含标题「参观计划」与「生成计划」按钮",
          '参观计划' in h and '生成计划' in h)

    r = c.get('/plan/?go=1&origin=gov&days=1&pace=normal&mode=driving')
    h = r.get_data(as_text=True)
    check("生成 1 天计划 200", r.status_code == 200, r.status_code)
    check("生成计划含站点详情链接", '/browse/site/' in h, h.count('/browse/site/'))
    r = c.get('/plan/?go=1&origin=east&days=2&pace=relaxed&mode=driving&prefer=1')
    h = r.get_data(as_text=True)
    check("2 天轻松计划 200 且含 Day 2", r.status_code == 200 and 'Day 2' in h, r.status_code)
    r = c.get('/plan/?go=1&origin=gov&days=1&pace=packed&mode=walking&level=gj')
    check("步行 + 只看全国重点 200", r.status_code == 200, r.status_code)

    print("\n=== 7. 导航入口 ===")
    r = c.get('/')
    h = r.get_data(as_text=True)
    check("首页有主题线路", '/route/' in h)
    check("首页有参观计划（/plan/，不再用 /map/plan）",
          '/plan/' in h and '/map/plan' not in h)
    check("首页有红迹长卷", '/scroll/' in h)
    check("首页有薪火星图", '/atlas/' in h)
    check("首页有护照", '/route/passport' in h)
    check("导航有主题线路", '主题线路' in h)
    check("导航有参观计划", '参观计划' in h)
    check("导航有护照", '护照' in h)
    check("导航无答题闯关", '答题闯关' not in h and '/quiz/' not in h)

    print("\n" + "=" * 52)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for n, d in FAIL:
        print("  FAILED: %s  %s" % (n, d))
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())
