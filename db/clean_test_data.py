# -*- coding: utf-8 -*-
r"""清理测试残留：测试新增的文物、测试账号、测试打卡、测试照片。可重复执行。

用法：D:\redmap\.venv\Scripts\python.exe db\clean_test_data.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from extensions import db
from models import Site, AppUser, Checkin, Photo, SiteCoord, SiteIntro
from sqlalchemy import text

app = create_app()
with app.app_context():
    extra = Site.query.filter(Site.id > 106).all()
    for s in extra:
        SiteCoord.query.filter_by(site_id=s.id).delete()
        SiteIntro.query.filter_by(site_id=s.id).delete()
        Photo.query.filter_by(site_id=s.id).delete()
        Checkin.query.filter_by(site_id=s.id).delete()
        db.session.delete(s)
    db.session.commit()
    print("删除测试文物 %d 条" % len(extra))

    keep = {'admin', 'testuser'}
    junk = AppUser.query.filter(~AppUser.username.in_(keep)).all()
    ids = [u.id for u in junk]
    if ids:
        n_ck = Checkin.query.filter(Checkin.user_id.in_(ids)).delete(synchronize_session=False)
        n_ph = Photo.query.filter(Photo.user_id.in_(ids)).delete(synchronize_session=False)
        for u in junk:
            db.session.delete(u)
        db.session.commit()
        print("删除测试账号 %d 个（连带打卡 %d 条、照片 %d 张）" % (len(junk), n_ck, n_ph))

    bad = Photo.query.filter(Photo.caption.like('%验收%')).all()
    for p in bad:
        db.session.delete(p)
    db.session.commit()
    if bad:
        print("删除测试照片 %d 张" % len(bad))

    print("\n-- 清理后 --")
    print("site       %d" % Site.query.count())
    print("site_coord %d" % SiteCoord.query.count())
    print("site_intro %d" % SiteIntro.query.count())
    print("photo      %d" % Photo.query.count())
    print("checkin    %d" % Checkin.query.count())
    print("app_user   %d" % AppUser.query.count())
    rows = db.session.execute(text(
        "SELECT category, COUNT(*) c FROM site GROUP BY category ORDER BY c DESC")).fetchall()
    print("类别分布:", "，".join("%s %d" % (r[0], r[1]) for r in rows))
    rows = db.session.execute(text(
        "SELECT level, COUNT(*) c FROM site GROUP BY level ORDER BY c DESC")).fetchall()
    print("级别分布:", "，".join("%s %d" % (r[0], r[1]) for r in rows))
    rows = db.session.execute(text(
        "SELECT county, COUNT(*) c FROM site GROUP BY county ORDER BY c DESC LIMIT 5")).fetchall()
    print("县区前五:", "，".join("%s %d" % (r[0], r[1]) for r in rows))
