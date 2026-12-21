# -*- coding: utf-8 -*-
"""主题线路蓝图：把 106 处文物按史实串成可走的路线。

- /route/            六条线路总览
- /route/<key>       单条线路（地图连线 + 逐站讲解 + 朗读）
- /route/passport    红色护照（按打卡记录实时判定集章）
"""
from flask import Blueprint, abort, render_template, request, session

from common.responses import ok
from extensions import db
from models import Site, SiteCoord, Checkin, SiteIntro

from .lines import LINES, get_line, timeline_by_year, load_timeline

bp = Blueprint('lines', __name__, url_prefix='/route',
               template_folder='templates', static_folder='static')

# 绕路系数：两点直线距离乘上它，接近实际公路里程
DETOUR = 1.28
# 自驾平均时速，用来把里程换算成时间
KMH = 45.0


def _haversine(lng1, lat1, lng2, lat2):
    """两点球面距离，单位公里。"""
    from math import radians, sin, cos, asin, sqrt
    lng1, lat1, lng2, lat2 = map(radians, (lng1, lat1, lng2, lat2))
    dlng, dlat = lng2 - lng1, lat2 - lat1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(a))


def _site_map(ids):
    """按 id 取站点信息（含坐标），返回 {id: dict}。"""
    if not ids:
        return {}
    sites = db.session.query(Site).filter(Site.id.in_(ids)).all()
    coords = {c.site_id: c for c in
              db.session.query(SiteCoord).filter(SiteCoord.site_id.in_(ids)).all()}
    out = {}
    for s in sites:
        c = coords.get(s.id)
        out[s.id] = {
            'id': s.id,
            'name': s.name,
            'county': s.county,
            'level': s.level,
            'category': s.category,
            'tags': s.tags,
            'lat': float(c.lat) if c and c.lat is not None else None,
            'lng': float(c.lng) if c and c.lng is not None else None,
            'precise': bool(c and c.match_level in ('exact', 'fuzzy')),
        }
    return out


def _my_site_ids():
    """当前用户打过卡的文物 id 集合。"""
    uid = session.get('user_id')
    if not uid:
        return set()
    rows = db.session.query(Checkin.site_id).filter(Checkin.user_id == uid).all()
    return {r[0] for r in rows}


def _line_links_for(ev):
    """事件对应文物与六条线路站点的交集 → 所属线路（按 LINES 顺序，无交集为空）。"""
    site_ids = set(ev.get('site_ids') or [])
    if not site_ids:
        return []
    out = []
    for line in LINES:
        stations = {st['site_id'] for st in line['stations']}
        if site_ids & stations:
            out.append({'key': line['key'], 'title': line['title']})
    return out


def _attach_line_links(events):
    """给每条事件动态挂上 line_links（不改 db/timeline.json 源文件，幂等）。

    load_timeline() 返回的是缓存里的同一批 dict 引用，timeline_by_year() 只做
    排序分组、不复制 dict，所以先回填再分组，groups 里的事件也能拿到 line_links。
    """
    for ev in events:
        ev['line_links'] = _line_links_for(ev)
    return events


def _line_stats(line, smap):
    """算里程、时长、坐标序列。"""
    pts = []
    for st in line['stations']:
        info = smap.get(st['site_id'])
        if info and info['lat'] is not None:
            pts.append((info['lng'], info['lat']))

    km = 0.0
    for i in range(len(pts) - 1):
        km += _haversine(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
    km *= DETOUR

    stay = sum(st.get('stay', 30) for st in line['stations'])
    drive = km / KMH * 60 if km else 0
    minutes = stay + drive
    return {
        'km': round(km, 1),
        'stay_min': stay,
        'total_min': int(minutes),
        'hours': round(minutes / 60.0, 1),
        'path': pts,
    }


@bp.route('/')
def index():
    mine = _my_site_ids()
    # 六条线路可能共用站点，先把全部站点一次查出来，避免每条线路各查一遍
    all_ids = sorted({st['site_id'] for line in LINES for st in line['stations']})
    smap = _site_map(all_ids)
    cards = []
    for line in LINES:
        ids = [st['site_id'] for st in line['stations']]
        stats = _line_stats(line, smap)
        done = len([i for i in ids if i in mine])
        cards.append({
            'line': line,
            'stats': stats,
            'count': len(ids),
            'done': done,
            'finished': done == len(ids) and len(ids) > 0,
            'counties': sorted({smap[i]['county'] for i in ids if i in smap}),
        })

    total_done = len([c for c in cards if c['finished']])
    return render_template('route/index.html', cards=cards,
                           total_done=total_done, total_lines=len(cards))


@bp.route('/timeline')
def timeline():
    """1931—1949 保定红色历史时间线，按年份分组。"""
    events = _attach_line_links(load_timeline())
    groups = timeline_by_year()
    return render_template('route/timeline.html',
                           groups=groups, total=len(events))


@bp.route('/timeline.json')
def timeline_json():
    """只读时间线数据接口：支持 year（年份，如 1939）与 q（关键词）过滤。

    数据源与 /route/timeline 页面完全相同（db/timeline.json，27 条，均带出处），
    每条事件额外带 lines（所属线路 [{'key','title'}]，按 LINES 顺序动态计算），
    不写库、不返回任何用户数据，可放心公开缓存。
    """
    year = (request.args.get('year') or '').strip()
    kw = (request.args.get('q') or '').strip()
    events = _attach_line_links(load_timeline())
    if year:
        events = [e for e in events
                  if str(e.get('date', '')).startswith(year)
                  or str(e.get('date_text', '')).startswith(year)]
    if kw:
        k = kw.lower()
        fields = ('title', 'summary', 'date_text', 'county', 'source_note')
        events = [e for e in events
                  if any(k in str(e.get(f, '') or '').lower() for f in fields)
                  or any(k in str(n).lower() for n in (e.get('site_names') or []))]
    # 输出时把内部字段 line_links 改名成 lines，不把两份重复字段都吐给前端
    items = []
    for e in events:
        item = dict(e)
        item['lines'] = item.pop('line_links', []) or []
        items.append(item)
    resp = ok({'items': items, 'total': len(items), 'year': year, 'q': kw})
    resp.headers['Cache-Control'] = 'public, max-age=300'
    return resp


@bp.route('/passport')
def passport():
    mine = _my_site_ids()
    stamps = []
    for line in LINES:
        ids = [st['site_id'] for st in line['stations']]
        done = len([i for i in ids if i in mine])
        stamps.append({
            'line': line,
            'count': len(ids),
            'done': done,
            'finished': done == len(ids) and len(ids) > 0,
        })
    finished = len([s for s in stamps if s['finished']])
    return render_template('route/passport.html', stamps=stamps,
                           finished=finished, total=len(stamps),
                           logged_in=bool(session.get('user_id')))


@bp.route('/<key>')
def line_detail(key):
    line = get_line(key)
    if line is None:
        abort(404)

    ids = [st['site_id'] for st in line['stations']]
    smap = _site_map(ids)
    stats = _line_stats(line, smap)
    mine = _my_site_ids()

    intros = {i.site_id: i for i in
              db.session.query(SiteIntro).filter(SiteIntro.site_id.in_(ids)).all()}

    stations = []
    for idx, st in enumerate(line['stations'], start=1):
        info = smap.get(st['site_id'])
        if info is None:            # 数据里没有这处，跳过而不是崩
            continue
        stations.append({
            'no': idx,
            'stay': st.get('stay', 30),
            'note': st.get('note', ''),
            'site': info,
            'intro': intros.get(st['site_id']),
            'visited': st['site_id'] in mine,
        })

    return render_template('route/line.html', line=line, stations=stations,
                           stats=stats, logged_in=bool(session.get('user_id')))
