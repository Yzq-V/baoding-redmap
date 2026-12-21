# -*- coding: utf-8 -*-
r"""清理 static/uploads 下没有任何数据库记录引用的孤儿文件。

photo.file_path 与 checkin.photo_path 存的都是 `uploads/YYYYMM/<name>` 形式
（相对 static 目录）。测试上传的照片在数据库记录被删掉后会留在磁盘上，
进而被打进整站 zip，所以交包前跑一遍。

用法：D:\redmap\.venv\Scripts\python.exe db\clean_uploads.py [--dry]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from models import Photo, Checkin

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_DIR = os.path.join(BASE, "static", "uploads")


def main():
    dry = "--dry" in sys.argv
    app = create_app()
    with app.app_context():
        referenced = set()
        for p in Photo.query.all():
            if p.file_path:
                referenced.add(p.file_path.replace("\\", "/"))
        for c in Checkin.query.filter(Checkin.photo_path.isnot(None)).all():
            if c.photo_path:
                referenced.add(c.photo_path.replace("\\", "/"))

        print("数据库引用 %d 个文件" % len(referenced))

        orphans = []
        for root, _dirs, files in os.walk(UPLOAD_DIR):
            for fn in files:
                if fn.startswith("."):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, os.path.join(BASE, "static")).replace("\\", "/")
                if rel not in referenced:
                    orphans.append((rel, full))

        total_kb = sum(os.path.getsize(f) for _r, f in orphans) / 1024.0
        print("孤儿文件 %d 个，共 %.1f KB" % (len(orphans), total_kb))
        for rel, _f in orphans:
            print("  " + rel)

        if dry:
            print("\n--dry 模式，未删除")
            return

        for _rel, full in orphans:
            try:
                os.remove(full)
            except OSError as e:
                print("  删除失败 %s: %s" % (full, e))
        print("\n已删除 %d 个" % len(orphans))

        # 清掉空目录
        for root, dirs, files in os.walk(UPLOAD_DIR, topdown=False):
            if root == UPLOAD_DIR:
                continue
            if not os.listdir(root):
                os.rmdir(root)
                print("  移除空目录 %s" % os.path.relpath(root, UPLOAD_DIR))


if __name__ == "__main__":
    main()
