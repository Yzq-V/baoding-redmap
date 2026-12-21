# -*- coding: utf-8 -*-
"""红迹长卷：滚动叙事长卷（/scroll/）。

把 ``db/timeline.json`` 里的 27 个历史事件按年份分章，串起保定 1931—1949 的红色历史；
每个事件关联到库里的不可移动革命文物，登录用户的打卡记录会在长卷里被「点亮」。

路由只有一个：``GET /scroll/``（可选 ``?year=1931`` 定位到对应年份章节）。
"""
import json
import os
from collections import OrderedDict

from flask import current_app, make_response, render_template, request, session, url_for

from models import Checkin, Site, db
from . import bp


def _load_timeline():
    """读取 db/timeline.json，按日期升序返回事件列表（不修改文件里的顺序）。"""
    path = os.path.join(current_app.root_path, 'db', 'timeline.json')
    with open(path, 'r', encoding='utf-8') as fh:
        data = json.load(fh)
    events = data.get('events') if isinstance(data, dict) else data
    events = events or []
    return sorted(events, key=lambda e: (e.get('date') or '', e.get('title') or ''))


def _level_short(level):
    """把长级别名压成短徽标文案，口径与 map.routes._level_short 保持一致。"""
    if not level:
        return ''
    if level.startswith('全国重点'):
        return '全国重点'
    if level.startswith('省级'):
        return '省级'
    if level.startswith('市级'):
        return '市级'
    if level.startswith('县级'):
        return '县级'
    return level


def _checked_site_ids(user_id):
    """当前用户已打卡的站点 id 集合（只统计库里仍存在的文物，避免脏数据虚增进度）。"""
    if not user_id:
        return set()
    rows = (
        db.session.query(Checkin.site_id)
        .join(Site, Site.id == Checkin.site_id)
        .filter(Checkin.user_id == user_id)
        .distinct()
        .all()
    )
    return {sid for (sid,) in rows}


@bp.route('/')
def index():
    events = _load_timeline()

    # 一次性取出事件关联到的文物，避免逐条查询
    site_ids = sorted({int(sid) for e in events for sid in (e.get('site_ids') or [])})
    site_map = {}
    if site_ids:
        for site in db.session.query(Site).filter(Site.id.in_(site_ids)).all():
            site_map[site.id] = site

    user_id = session.get('user_id')
    logged_in = bool(user_id)
    my_site_ids = _checked_site_ids(user_id)

    # 逐条补全事件：关联站点（含是否已点亮）、统一字段
    by_year = OrderedDict()
    seq = 0
    for e in events:
        date = (e.get('date') or '').strip()
        year = date[:4]
        sites = []
        for sid, fallback_name in zip(e.get('site_ids') or [], e.get('site_names') or []):
            site = site_map.get(sid)
            if site is None:
                continue
            sites.append({
                'id': site.id,
                'name': site.name or fallback_name or '',
                'county': site.county or '',
                'level_short': _level_short(site.level),
                'url': url_for('browse.site_detail', site_id=site.id),
                'visited': site.id in my_site_ids,
            })
        seq += 1
        item = {
            'seq': seq,
            'date': date,
            'year': year,
            'date_text': (e.get('date_text') or date).strip(),
            'title': (e.get('title') or '').strip(),
            'summary': (e.get('summary') or '').strip(),
            'county': (e.get('county') or '').strip(),
            'sites': sites,
            'visited_total': sum(1 for s in sites if s['visited']),
            'source_note': (e.get('source_note') or '').strip(),
            'source_url': (e.get('source_url') or '').strip(),
        }
        by_year.setdefault(year, []).append(item)

    chapters = []
    for idx, (year, items) in enumerate(by_year.items(), 1):
        chapters.append({
            'index': idx,
            'year': year,
            'events': items,
            'num': len(items),
            'site_total': sum(len(ev['sites']) for ev in items),
            'visited_total': sum(ev['visited_total'] for ev in items),
        })

    total_sites = db.session.query(Site).count()
    county_count = db.session.query(Site.county).distinct().count()
    global_lit = (
        db.session.query(Checkin.site_id)
        .join(Site, Site.id == Checkin.site_id)
        .distinct()
        .count()
    )
    my_count = len(my_site_ids)
    my_pct = round(my_count * 100.0 / total_sites, 1) if total_sites else 0

    years = [ch['year'] for ch in chapters]
    year_arg = (request.args.get('year') or '').strip()
    # 只接受数据里真实存在的年份；未知年份（如 1921）静默忽略，页面照常渲染
    focus_year = year_arg if year_arg in years else ''

    stats = {
        'events': seq,
        'sites': total_sites,
        'counties': county_count,
        'years': len(chapters),
        'related_sites': len(site_ids),
        'year_from': years[0] if years else '',
        'year_to': years[-1] if years else '',
    }

    html = render_template(
        'scroll/index.html',
        chapters=chapters,
        stats=stats,
        total_sites=total_sites,
        my_count=my_count,
        my_pct=my_pct,
        global_lit=global_lit,
        logged_in=logged_in,
        username=session.get('username', ''),
        focus_year=focus_year,
    )
    resp = make_response(html)
    # 页面带当前用户的打卡状态与 ?year= 定位，只允许浏览器私有缓存
    resp.headers['Cache-Control'] = 'private, no-cache'
    return resp
