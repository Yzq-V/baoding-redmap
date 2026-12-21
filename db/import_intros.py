# -*- coding: utf-8 -*-
"""通用简介导入器：读任意 JSON（裸数组或 {"items": [...]}），去重后写入 site_intro。

用法：
  .venv\\Scripts\\python.exe db\\import_intros.py <json路径> [<json路径> ...]

规则：
  - site_id 必须在 site 表里，否则跳过；
  - summary 为空跳过（宁可没有，不可编造）；
  - 已存在的 site_id 不覆盖（想覆盖请先在库里删掉那条）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
from extensions import db
from models import SiteIntro, Site


def load_items(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items") or data.get("data") or data.get("records") or []
    return data if isinstance(data, list) else []


def main(paths):
    app = create_app()
    with app.app_context():
        valid = {r[0] for r in db.session.query(Site.id).all()}
        existing = {r[0] for r in db.session.query(SiteIntro.site_id).all()}
        for p in paths:
            if not Path(p).exists():
                print("%s -> 文件不存在，跳过" % Path(p).name)
                continue
            try:
                items = load_items(p)
            except Exception as e:
                print("%s -> 解析失败：%s" % (Path(p).name, e))
                continue
            added = skipped = 0
            for it in items:
                if not isinstance(it, dict):
                    skipped += 1
                    continue
                try:
                    sid = int(it.get("site_id") or 0)
                except (TypeError, ValueError):
                    skipped += 1
                    continue
                summary = (it.get("summary") or "").strip()
                if not sid or sid not in valid or not summary or sid in existing:
                    skipped += 1
                    continue
                db.session.add(SiteIntro(
                    site_id=sid,
                    summary=summary,
                    source_note=(it.get("source_note") or "")[:200],
                    source_url=(it.get("source_url") or "")[:300],
                    extra=(it.get("extra") or "")[:300],
                ))
                existing.add(sid)
                added += 1
            db.session.commit()
            print("%s -> 新增 %d，跳过 %d" % (Path(p).name, added, skipped))
        total = db.session.query(SiteIntro).count()
        print("site_intro 现 %d 条（%.0f%%）" % (total, total / 106 * 100))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1:])
