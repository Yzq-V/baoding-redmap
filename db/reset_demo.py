# -*- coding: utf-8 -*-
r"""演示数据固化脚本：把 checkin 重置为干净、可复现的演示口径（幂等，可反复执行）。

口径（2026-12-15 拍板）：
  - 仅保留 admin、testuser 两个账号（删除其余测试账号及其打卡/照片）。
  - testuser（演示主角）：13 条打卡，覆盖 13 处文物、9 个县区、8 张照片，
    集齐 留法勤工俭学 / 党中央进京赶考 / 地道战 三条主题线路 → 护照 3/6 枚。
  - admin（对照）：5 条打卡 —— 冉庄地道战遗址 2 次（不同日期）、布里留法工艺学校 1 次、
    晋察冀边区政府及军区司令部旧址 1 次、五勇士跳崖处 1 次；
    与 testuser 叠加后「打卡最多的地点」Top5 有层次：冉庄 3、布里 2、其余 1。
  - 同账号同文物同日期的重复打卡一律不保留（与 P1-2 防重规则一致）。
  - 只动 app_user / checkin / trip / trip_item 表；site / source / photo 等基础数据不碰。
  - 演示行程（第 5 轮）：清空 trip_item / trip 后用真实 planner 重新生成 2 条——
    testuser：「阜平唐县 · 红色旧址两日行」（候选 8 处，gov 出发 09:00–18:00 正常节奏 自驾）；
    admin：「保定城区 · 半日红色寻访」（全局池，gov 出发 09:00–13:00 轻松节奏 自驾）。

用法：D:\redmap\.venv\Scripts\python.exe db\reset_demo.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from extensions import db
from models import AppUser, Checkin, Photo, Site, Trip, TripItem
from sqlalchemy import text

# (site_id, visit_date, note, photo_path)
TESTUSER = [
    (1,   "2026-10-05", "育德中学旧址，留法预备班的教室还在，黑板前站了很久。", "uploads/202610/a8641d1b38304b9d859a7a3fcfedb9b2.jpg"),
    (99,  "2026-10-05", "保定军校旧址，同一天顺路，操场比想象中大。", "uploads/202610/fc7c8f120e4d4b5e8851e99426e66fae.jpg"),
    (2,   "2026-10-12", "河北省立第二师范，1932 年护校斗争的发生地。", "uploads/202610/de5af00c597941c89d35e0021aeb0e53.jpg"),
    (66,  "2026-10-12", "布里留法工艺学校，高阳县城外，院子很安静。", "uploads/sites/66/site_66_1.jpg"),
    (25,  "2026-11-02", "城南庄，1948 年毛主席在此住过。", None),
    (53,  "2026-11-02", "同一天到的，两处离得不远。", None),
    (95,  "2026-11-08", "涿州，党中央进京前最后一站。", "uploads/202611/f9fa950caf05439f891e0eab91c99370.jpg"),
    (4,   "2026-11-08", "顺路把这条线走完了。", "uploads/202611/bcaf3611a2be419b80643d5df256eed1.jpg"),
    (102, "2026-11-22", "地道战的第一站，地道口做得很真实。", None),
    (104, "2026-11-22", "同一天连着看的两处。", None),
    (67,  "2026-11-29", "高蠡暴动殉难烈士纪念址，院里很静。", "uploads/202611/c699995ff3b2402789c498899c37ac82.jpg"),
    (10,  "2026-12-05", "冉庄地道战遗址，钻了地道，弯腰走了几十米。", "uploads/202612/5823457605894c2d9d42618e4e261f40.jpg"),
    (86,  "2026-12-05", "匡山地道，和冉庄的不是一个村，别混。", None),
]

ADMIN = [
    (13, "2026-11-15", "晋察冀边区政府及军区司令部旧址，阜平城南庄。", None),
    (79, "2026-12-06", "狼牙山五勇士跳崖处，爬上去花了两个多小时。", None),
    (10, "2026-11-22", "陪朋友重走冉庄，地道里比上次更冷。", None),
    (10, "2026-12-01", "带学生来研学，第二次到冉庄。", None),
    (66, "2026-11-20", "到高阳调研布里留法工艺学校。", None),
]


def main():
    app = create_app()
    with app.app_context():
        # 1) 只保留 admin / testuser
        keep = {"admin", "testuser"}
        junk = AppUser.query.filter(~AppUser.username.in_(keep)).all()
        junk_ids = [u.id for u in junk]
        if junk_ids:
            Checkin.query.filter(Checkin.user_id.in_(junk_ids)).delete(synchronize_session=False)
            Photo.query.filter(Photo.user_id.in_(junk_ids)).delete(synchronize_session=False)
            for u in junk:
                db.session.delete(u)
            db.session.commit()
            print("删除测试账号 %d 个" % len(junk))

        admin = AppUser.query.filter_by(username="admin").first()
        user = AppUser.query.filter_by(username="testuser").first()
        if not admin or not user:
            print("缺少 admin 或 testuser 账号，退出")
            raise SystemExit(1)

        # 2) 清空并重置 checkin 自增，保证 id 可复现
        Checkin.query.delete()
        db.session.commit()
        db.session.execute(text("ALTER TABLE checkin AUTO_INCREMENT = 1"))
        db.session.commit()

        missing = []
        for uid, rows in ((user.id, TESTUSER), (admin.id, ADMIN)):
            for site_id, d, note, photo in rows:
                if db.session.get(Site, site_id) is None:
                    missing.append(site_id)
                    continue
                db.session.add(Checkin(
                    user_id=uid, site_id=site_id, visit_date=d, note=note, photo_path=photo))
        if missing:
            print("以下文物不存在，已跳过：%s" % sorted(set(missing)))
        db.session.commit()

        # 2b) 清空并重置 trip_item / trip（先删子表），随后用真实 planner 重建 2 条演示行程
        TripItem.query.delete()
        Trip.query.delete()
        db.session.commit()
        db.session.execute(text("ALTER TABLE trip_item AUTO_INCREMENT = 1"))
        db.session.execute(text("ALTER TABLE trip AUTO_INCREMENT = 1"))
        db.session.commit()

        # 2c) 演示行程（真实 planner 生成，幂等重建）
        from trip import service as trip_service
        demo_trips = [
            (user, "阜平唐县 · 红色旧址两日行", [13, 15, 25, 33, 49, 50, 55, 65], {
                "origin_key": "gov", "days": 2, "start_time": "09:00", "end_time": "18:00",
                "pace": "normal", "mode": "driving", "scope": "candidate",
                "only_national": False, "prefer_intro": False,
            }),
            (admin, "保定城区 · 半日红色寻访", [], {
                "origin_key": "gov", "days": 1, "start_time": "09:00", "end_time": "13:00",
                "pace": "relaxed", "mode": "driving", "scope": "global",
                "only_national": False, "prefer_intro": False,
            }),
        ]
        for owner, title, site_ids, settings in demo_trips:
            trip, err = trip_service.create_trip(owner.id, settings, site_ids, title=title)
            if err:
                print("演示行程「%s」生成失败：%s" % (title, err))
            else:
                print("演示行程：%s（%d 天，%d 站）" % (
                    trip.title, trip.days, sum(len(d["stops"]) for d in trip_service.plan_of(trip)["days"])))

        # 3) 复核
        from route.lines import LINES
        print("\n=== 演示数据复核 ===")
        for u in (user, admin):
            rows = Checkin.query.filter_by(user_id=u.id).all()
            sites = {c.site_id for c in rows}
            counties = {db.session.get(Site, sid).county for sid in sites if db.session.get(Site, sid)}
            photos = sum(1 for c in rows if c.photo_path)
            got = []
            for line in LINES:
                need = {s["site_id"] for s in line["stations"]}
                if need and need <= sites:
                    got.append(line["title"])
            print("%s: %d 条打卡 / %d 处文物 / %d 个县区 / %d 张照片 / 护照 %d/6（%s）"
                  % (u.username, len(rows), len(sites), len(counties), photos, len(got), "、".join(got) or "无"))
        top = db.session.execute(text(
            "SELECT s.name, COUNT(*) c FROM checkin c JOIN site s ON s.id=c.site_id "
            "GROUP BY s.id ORDER BY c DESC, s.id ASC LIMIT 5")).fetchall()
        print("Top5 打卡地点: " + "、".join("%s %d" % (r[0], r[1]) for r in top))
        print("checkin 总数: %d，app_user: %d，trip: %d，trip_item: %d" % (
            Checkin.query.count(), AppUser.query.count(), Trip.query.count(), TripItem.query.count()))


if __name__ == "__main__":
    main()
