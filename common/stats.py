"""全站统计数字：模板里的 106 / 19 / 7 / 66 等一律从库里实时取，不在页面里写死。

设计要点：
- 一条聚合 SQL 取回全部计数，请求内用 flask.g 缓存，避免同一请求重复查询；
- 数据库异常时退回全 0，不让页头页脚因为统计查询失败而打不开；
- 首页 / 页头 / 线路页共用同一份数字，改库后刷新即生效，不需要改代码。
"""
from flask import g, has_request_context
from sqlalchemy import text

from extensions import db

_G_KEY = '_redmap_counts'


def _empty_counts():
    return {
        'sites': 0, 'counties': 0, 'categories': 0,
        'national': 0, 'province': 0, 'museums': 0, 'with_intro': 0,
        'sources': 0, 'designations': 0,
        'precise': 0, 'county_only': 0,
    }


def get_counts():
    """返回全站统计字典（请求内缓存）。"""
    if has_request_context():
        cached = g.get(_G_KEY)
        if cached is not None:
            return cached

    counts = _empty_counts()
    try:
        row = db.session.execute(text("""
            SELECT
              (SELECT COUNT(*) FROM site) AS sites,
              (SELECT COUNT(DISTINCT county) FROM site) AS counties,
              (SELECT COUNT(DISTINCT category) FROM site) AS categories,
              (SELECT COUNT(*) FROM site WHERE level LIKE '全国重点%%') AS national,
              (SELECT COUNT(*) FROM site WHERE level LIKE '省级%%') AS province,
              (SELECT COUNT(*) FROM museum) AS museums,
              (SELECT COUNT(*) FROM site_intro) AS with_intro,
              (SELECT COUNT(*) FROM source) AS sources,
              (SELECT COUNT(*) FROM designation) AS designations,
              (SELECT COUNT(*) FROM site_coord
                 WHERE match_level IN ('exact', 'fuzzy')) AS precise,
              (SELECT COUNT(*) FROM site_coord) AS coords
        """)).mappings().first()
        if row:
            counts.update({
                'sites': int(row['sites'] or 0),
                'counties': int(row['counties'] or 0),
                'categories': int(row['categories'] or 0),
                'national': int(row['national'] or 0),
                'province': int(row['province'] or 0),
                'museums': int(row['museums'] or 0),
                'with_intro': int(row['with_intro'] or 0),
                'sources': int(row['sources'] or 0),
                'designations': int(row['designations'] or 0),
                'precise': int(row['precise'] or 0),
            })
            counts['county_only'] = max(counts['sites'] - counts['precise'], 0)
    except Exception:  # noqa: BLE001
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass
        counts = _empty_counts()

    if has_request_context():
        try:
            setattr(g, _G_KEY, counts)
        except Exception:  # noqa: BLE001
            pass
    return counts


def inject_counts():
    """Flask context_processor：给所有模板注入页面常用的统计数字。"""
    c = get_counts()
    return {
        'site_count': c['sites'],
        'county_count': c['counties'],
        'category_count': c['categories'],
        'source_count': c['sources'],
        'museum_count': c['museums'],
        'designation_count': c['designations'],
        'precise_count': c['precise'],
        'county_only_count': c['county_only'],
    }
