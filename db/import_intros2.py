# -*- coding: utf-8 -*-
"""简介批量导入器（支持 kind 区分 intro / history）。

用法：
  .venv\\Scripts\\python.exe db\\import_intros2.py <json1> <json2> ...

规则：
  - 顶层可为数组，或 {"items"/"found"/"data"/"records": [...]} 对象；
  - site_id 必须在 site 表内；
  - summary 为空跳过（宁可没有，不可编造）；
  - 已存在的 site_id 不覆盖。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from app import create_app
from extensions import db
from models import SiteIntro, Site


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    for k in ("items", "found", "data", "records"):
        v = data.get(k)
        if isinstance(v, list):
            return v
    return []


def main(paths):
    app = create_app()
    with app.app_context():
        cols = [r[0] for r in db.session.execute(text("SHOW COLUMNS FROM site_intro")).fetchall()]
        if "kind" not in cols:
            db.session.execute(text(
                "ALTER TABLE site_intro ADD COLUMN kind VARCHAR(20) NOT NULL DEFAULT 'intro' AFTER extra"
            ))
            db.session.commit()
            print("已新增 kind 列")

        valid = {r[0] for r in db.session.query(Site.id).all()}
        existing = {r[0] for r in db.session.query(SiteIntro.site_id).all()}
        total_added = 0

        for p in paths:
            if not Path(p).exists():
                print(f"{Path(p).name} -> 不存在，跳过")
                continue
            try:
                items = load(p)
            except Exception as e:
                print(f"{Path(p).name} -> 解析失败：{e}")
                continue
            added = 0
            for it in items:
                if not isinstance(it, dict):
                    continue
                sid = it.get("site_id")
                if not isinstance(sid, int) or sid not in valid or sid in existing:
                    continue
                summary = (it.get("summary") or "").strip()
                if not summary:
                    continue
                db.session.add(SiteIntro(
                    site_id=sid,
                    summary=summary,
                    source_note=(it.get("source_note") or "")[:200],
                    source_url=(it.get("source_url") or "")[:300],
                    extra=(it.get("extra") or "")[:300],
                    kind=(it.get("kind") or "intro")[:20],
                ))
                existing.add(sid)
                added += 1
            db.session.commit()
            total_added += added
            print(f"{Path(p).name} -> 新增 {added}，跳过 {len(items) - added}")

        n_intro = db.session.query(SiteIntro).filter(SiteIntro.kind == "intro").count()
        n_hist = db.session.query(SiteIntro).filter(SiteIntro.kind == "history").count()
        total = db.session.query(SiteIntro).count()
        print(f"\n合计新增 {total_added}")
        print(f"site_intro 现 {total} 条（本体简介 {n_intro}，史事背景 {n_hist}）/ 106 处文物")

        miss = db.session.execute(text(
            "SELECT s.id, s.name, s.county FROM site s "
            "LEFT JOIN site_intro i ON i.site_id = s.id "
            "WHERE i.id IS NULL ORDER BY s.county, s.id"
        )).fetchall()
        print(f"仍缺 {len(miss)} 条：")
        for r in miss:
            print(f"  {r[0]:>3} {r[2]:<8} {r[1]}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1:])
