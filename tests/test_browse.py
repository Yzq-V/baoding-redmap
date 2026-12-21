# -*- coding: utf-8 -*-
"""browse 模块验收测试：列表 / 筛选 / 搜索 / 分页 / 详情 / 404。

跑法：D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_browse.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [PASS] %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s  %s" % (name, detail))


def rows(h):
    """列表里一条文物一个 .relic__no。"""
    return h.count('<div class="relic__no">')


def main():
    app = create_app()
    app.config.update(TESTING=True)
    c = app.test_client()

    print("\n=== 1. 列表页 ===")
    r = c.get('/browse/')
    h = r.get_data(as_text=True)
    check("列表页 200", r.status_code == 200, r.status_code)
    check("显示总数 106", "106" in h)
    check("四个筛选控件齐全", all(k in h for k in ('name="county"', 'name="level"', 'name="category"', 'name="q"')))
    check("单页 20 条", rows(h) == 20, rows(h))

    print("\n=== 2. 筛选与搜索 ===")
    r = c.get('/browse/?county=阜平县')
    h = r.get_data(as_text=True)
    check("按县区筛选 200", r.status_code == 200, r.status_code)
    check("阜平县 26 条", "26" in h)
    check("结果满一页", rows(h) == 20, rows(h))

    r = c.get('/browse/?level=全国重点文物保护单位')
    h = r.get_data(as_text=True)
    check("按级别筛选 5 条", r.status_code == 200 and rows(h) == 5, rows(h))

    r = c.get('/browse/?category=纪念馆')
    h = r.get_data(as_text=True)
    check("按类别筛选 2 条", r.status_code == 200 and rows(h) == 2, rows(h))

    r = c.get('/browse/?q=冉庄')
    h = r.get_data(as_text=True)
    # 12/15 起名称里的命中词会被 <mark> 高亮，所以不能直接断言完整名称
    check("搜索冉庄命中", r.status_code == 200 and '<mark>冉庄</mark>' in h and '地道战遗址' in h)

    r = c.get('/browse/?q=zzz不存在zzz')
    h = r.get_data(as_text=True)
    check("搜索无结果有空状态", r.status_code == 200 and rows(h) == 0
          and '没有找到匹配的文物' in h, rows(h))

    r = c.get('/browse/?county=阜平县&category=旧址')
    h = r.get_data(as_text=True)
    check("组合筛选可用", r.status_code == 200 and rows(h) > 0, rows(h))

    print("\n=== 3. 分页 ===")
    r = c.get('/browse/?page=2')
    h = r.get_data(as_text=True)
    check("第 2 页 200", r.status_code == 200, r.status_code)
    check("第 2 页有内容", rows(h) > 0, rows(h))
    check("分页条存在", 'pager' in h or 'page=2' in h)

    r = c.get('/browse/?page=99')
    check("超范围页不报错", r.status_code == 200, r.status_code)

    print("\n=== 4. 文物详情 ===")
    r = c.get('/browse/site/10')
    h = r.get_data(as_text=True)
    check("冉庄详情 200", r.status_code == 200, r.status_code)
    check("有简介块", 'intro-block' in h)
    check("有来源链接", 'http' in h and ('wenwu.hebei.gov.cn' in h or 'hebnews' in h))
    check("有属性表", 'facts' in h)
    check("有坐标", '38.6' in h or '115.3' in h)
    check("有照片", 'photo-grid' in h or 'uploads/sites' in h)
    check("有侧栏", 'side-card' in h)

    r = c.get('/browse/site/1')
    h = r.get_data(as_text=True)
    check("育德中学详情 200", r.status_code == 200, r.status_code)
    check("显示全国重点", '全国重点' in h)

    r = c.get('/browse/site/9999')
    check("不存在文物 404", r.status_code == 404, r.status_code)

    print("\n=== 5. 纪念馆详情 ===")
    r = c.get('/browse/museum/1')
    h = r.get_data(as_text=True)
    check("馆详情 200", r.status_code == 200, r.status_code)
    check("三段内容都在", '设施' in h and '藏品' in h and '陈列' in h)

    r = c.get('/browse/museum/9999')
    check("不存在馆 404", r.status_code == 404, r.status_code)

    print("\n=== 6. 无简介条目 ===")
    from extensions import db
    from models import Site, SiteIntro
    with app.app_context():
        with_intro = {r[0] for r in db.session.query(SiteIntro.site_id).all()}
        bare = [r[0] for r in db.session.query(Site.id).order_by(Site.id).all() if r[0] not in with_intro]
    check("库里仍有未补简介的条目", len(bare) > 0, len(bare))
    if bare:
        r = c.get('/browse/site/%d' % bare[0])
        h = r.get_data(as_text=True)
        check("无简介如实提示", r.status_code == 200 and ('intro-none' in h or '暂无' in h), r.status_code)

    print("\n" + "=" * 52)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for n, d in FAIL:
        print("  FAILED: %s  %s" % (n, d))
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())
