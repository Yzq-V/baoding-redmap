# -*- coding: utf-8 -*-
"""给演示打卡补现场照片：从文物照片里挑一张复制成打卡照片，写回 checkin.photo_path。

只处理 testuser 的打卡，且只挑该文物本来就有照片的那些，
这样足迹页的缩略图与文物详情页的照片是同一次实地拍的，讲得通。
"""
import os
import shutil
import sys
import uuid
from pathlib import Path

sys.path.insert(0, r"D:\redmap")
os.chdir(r"D:\redmap")

from app import create_app
from models import AppUser, Checkin, Photo, db

app = create_app()

with app.app_context():
    user = AppUser.query.filter_by(username="testuser").first()
    rows = Checkin.query.filter_by(user_id=user.id).order_by(Checkin.visit_date.desc()).all()

    # 哪些文物有照片
    by_site = {}
    for p in Photo.query.all():
        by_site.setdefault(p.site_id, []).append(p.file_path)

    root = Path("static")
    made = 0
    for c in rows:
        if c.photo_path:
            continue
        srcs = by_site.get(c.site_id)
        if not srcs:
            continue
        src = root / srcs[0]
        if not src.exists():
            print(f"  跳过 site={c.site_id}，源文件不存在 {srcs[0]}")
            continue
        ext = src.suffix.lower()
        name = f"{uuid.uuid4().hex}{ext}"
        rel = f"uploads/{c.visit_date:%Y%m}/{name}"
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        c.photo_path = rel
        made += 1
        print(f"  {c.visit_date} site={c.site_id} <- {srcs[0]}")
    db.session.commit()
    print(f"\n补照片 {made} 条")

    rows = Checkin.query.filter_by(user_id=user.id).all()
    withp = [c for c in rows if c.photo_path]
    print(f"testuser 打卡 {len(rows)} 条，其中带照片 {len(withp)} 条")
