# -*- coding: utf-8 -*-
"""终版前的演示数据准备。

1. 清掉测试期自动生成的账号（acc_* / u* 这类），只保留 admin 与 testuser。
2. 给 testuser 补齐打卡记录，让「红色护照」能集齐三条线路的印章——
   否则演示时护照页是 0/6，等于这个创新点白做。
3. 给 admin 补两条，用来演示「不同用户看到各自的足迹」。

只动 app_user / checkin 两张自建表，基础数据四表不碰。
"""
import os
import sys
from datetime import date

sys.path.insert(0, r"D:\redmap")
os.chdir(r"D:\redmap")

from app import create_app
from models import AppUser, Checkin, Site, db
from route.lines import LINES

app = create_app()

# 要集齐的三条线（站点少、位置集中，讲解起来顺）
WANT = ["liufa", "gankao", "daodi"]

# 每条线按站序配一个参观日期与一句感想
PLAN = {
    "liufa": [
        (1,  "2026-10-05", "育德中学旧址，留法预备班的教室还在，黑板前站了很久。"),
        (99, "2026-10-05", "保定军校旧址，同一天顺路，操场比想象中大。"),
        (2,  "2026-10-12", "河北省立第二师范，1932 年护校斗争的发生地。"),
        (66, "2026-10-12", "布里留法工艺学校，高阳县城外，院子很安静。"),
    ],
    "gankao": [
        (25, "2026-11-02", "城南庄，1948 年毛主席在此住过。"),
        (53, "2026-11-02", "同一天到的，两处离得不远。"),
        (95, "2026-11-08", "涿州，党中央进京前最后一站。"),
        (4,  "2026-11-08", "顺路把这条线走完了。"),
    ],
    "daodi": [
        (102, "2026-11-22", "地道战的第一站，地道口做得很真实。"),
        (104, "2026-11-22", "同一天连着看的两处。"),
        (67,  "2026-11-29", "高蠡暴动殉难烈士纪念址，院里很静。"),
        (10,  "2026-12-05", "冉庄地道战遗址，钻了地道，弯腰走了几十米。"),
        (86,  "2026-12-05", "匡山地道，和冉庄的不是一个村，别混。"),
    ],
}

with app.app_context():
    # 1. 清测试账号
    junk = [u for u in AppUser.query
            if u.username.startswith("acc_") or u.username.startswith("u7")]
    for u in junk:
        Checkin.query.filter_by(user_id=u.id).delete()
        db.session.delete(u)
        print(f"删除测试账号 {u.username}")
    db.session.commit()

    # 2. 给 testuser 补打卡
    user = AppUser.query.filter_by(username="testuser").first()
    if not user:
        print("找不到 testuser，退出")
        raise SystemExit(1)

    have = {c.site_id for c in Checkin.query.filter_by(user_id=user.id)}
    added = 0
    for key in WANT:
        for site_id, d, note in PLAN[key]:
            if site_id in have:
                continue
            site = db.session.get(Site, site_id)
            if not site:
                print(f"  跳过不存在的文物 {site_id}")
                continue
            db.session.add(Checkin(
                user_id=user.id,
                site_id=site_id,
                visit_date=date.fromisoformat(d),
                note=note,
                photo_path=None,
            ))
            have.add(site_id)
            added += 1
    db.session.commit()
    print(f"\ntestuser 新增打卡 {added} 条")

    # 3. admin 补两条
    adm = AppUser.query.filter_by(username="admin").first()
    if adm:
        adm_have = {c.site_id for c in Checkin.query.filter_by(user_id=adm.id)}
        for site_id, d, note in [
            (13, "2026-11-15", "晋察冀边区政府及军区司令部旧址，阜平城南庄。"),
            (79, "2026-12-06", "狼牙山五勇士跳崖处，爬上去花了两个多小时。"),
        ]:
            if site_id not in adm_have:
                db.session.add(Checkin(user_id=adm.id, site_id=site_id,
                                       visit_date=date.fromisoformat(d), note=note))
        db.session.commit()

    # 4. 复核
    print("\n=== 复核 ===")
    for u in AppUser.query.order_by(AppUser.id):
        mine = {c.site_id for c in Checkin.query.filter_by(user_id=u.id)}
        got = []
        for line in LINES:
            need = {s["site_id"] for s in line["stations"]}
            if need and need <= mine:
                got.append(line["title"])
        print(f"  {u.username:<10} role={u.role:<6} 打卡 {len(mine):>2} 处，"
              f"护照 {len(got)}/6 枚" + (f"：{'、'.join(got)}" if got else ""))
