# -*- coding: utf-8 -*-
"""对比数据库记录与 static/uploads 磁盘文件，列出孤儿与缺失。"""
from pathlib import Path

from app import create_app
from models import Checkin, Photo

app = create_app()


def norm(p):
    """库里存的是 uploads/xxx/yyy.jpg，磁盘相对 static/uploads 是 xxx/yyy.jpg。"""
    return p[len("uploads/"):] if p.startswith("uploads/") else p


with app.app_context():
    photos = {norm(p.file_path) for p in Photo.query.all()}
    checks = {norm(c.photo_path) for c in Checkin.query.all() if c.photo_path}

print(f"photo 表 {len(photos)} 条；checkin 带图 {len(checks)} 条")

root = Path("static/uploads")
disk = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
print(f"磁盘 {len(disk)} 个文件")

keep = photos | checks
orphan = sorted(disk - keep)
missing = sorted(keep - disk)

print(f"\n孤儿文件 {len(orphan)} 个（磁盘有、库里没有）")
size = 0
for o in orphan:
    f = root / o
    size += f.stat().st_size
    print(f"   {o:<40} {f.stat().st_size:>9,}")
print(f"   合计 {size:,} 字节")

print(f"\n缺失文件 {len(missing)} 个（库里有、磁盘没有）")
for m in missing:
    print("   ", m)
