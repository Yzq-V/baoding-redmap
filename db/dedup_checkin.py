# -*- coding: utf-8 -*-
"""清掉打卡表里同一用户、同一文物的重复记录（测试期反复打卡留下的）。

每个 (user_id, site_id) 只保留 id 最大的一条，其余删除。
真实使用中同一处可以多次参观，但演示数据要干净，否则时间轴满屏重复。
"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, r"D:\redmap")
os.chdir(r"D:\redmap")

from app import create_app
from models import AppUser, Checkin, db

app = create_app()

with app.app_context():
    groups = defaultdict(list)
    for c in Checkin.query.order_by(Checkin.id):
        groups[(c.user_id, c.site_id)].append(c)

    removed = 0
    for (uid, sid), rows in groups.items():
        if len(rows) <= 1:
            continue
        keep = rows[-1]
        for r in rows[:-1]:
            db.session.delete(r)
            removed += 1
        print(f"  user={uid} site={sid}：{len(rows)} 条 -> 保留 id={keep.id}")
    db.session.commit()
    print(f"\n删除重复 {removed} 条")

    print("\n=== 清理后 ===")
    for u in AppUser.query.order_by(AppUser.id):
        rows = Checkin.query.filter_by(user_id=u.id).all()
        sites = {c.site_id for c in rows}
        print(f"  {u.username:<10} {len(rows):>2} 条 / {len(sites):>2} 处")
