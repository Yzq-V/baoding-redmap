# -*- coding: utf-8 -*-
"""薪火星图（/atlas/）：把 106 处不可移动革命文物按真实经纬度投影成一张 SVG 星图。

数据全部来自数据库：
- site / site_coord / site_intro：文物、坐标与简介
- checkin：全站打卡聚合（每处打卡次数、去重人数）与当前用户的点亮轨迹
- route.lines.LINES：6 条主题线路的站点顺序（只取站点 id，不读任何 JSON 数据文件）

设计要点：
- 星点由服务端渲染进 SVG（无 JS 时也能看到完整星图与全量名录）；
- 页面同时内嵌一份 JSON（#atlas-data），供前端做筛选、详情面板、提示与动画；
- 坐标里 geocode 级会落在县区质心，多个文物同点，这里做确定性的环形散开，
  保证每颗星都看得见、点得到、键盘 Tab 得到。
"""
import json
import math
import random

from flask import render_template, session, url_for
from sqlalchemy import func

from models import Checkin, Site, SiteCoord, SiteIntro, db
from route.lines import LINES

from . import bp

# ---- 画布与级别 ----
VIEW_W = 1000
VIEW_H = 640
VIEW_PAD = 24

LEVEL_DEFS = [
    ('gj', '全国重点'),
    ('sj', '省级'),
    ('shi', '市级'),
    ('xian', '县级'),
]
LEVEL_RADIUS = {'gj': 6.4, 'sj': 5.0, 'shi': 4.2, 'xian': 3.4}
LINE_COLORS = ['#FFD97D', '#FF9F68', '#FF7A8A', '#7FD1C1', '#8FB8FF', '#D6A6FF']

_LEVEL_KEY = {'全国重点': 'gj', '省级': 'sj', '市级': 'shi', '县级': 'xian'}


def _level_short(level):
    """把 '全国重点文物保护单位' 这类全称压成短名，与地图页口径一致。"""
    level = level or ''
    for prefix, short in (('全国重点', '全国重点'), ('省级', '省级'),
                          ('市级', '市级'), ('县级', '县级')):
        if level.startswith(prefix):
            return short
    return level or '其他'


def _projector(lngs, lats):
    """经纬度 → 固定 viewBox 的等比投影（经度向东、纬度向北），范围各外扩 5%。"""
    lng_min, lng_max = min(lngs), max(lngs)
    lat_min, lat_max = min(lats), max(lats)
    pad_x = (lng_max - lng_min) * 0.05 or 0.01
    pad_y = (lat_max - lat_min) * 0.05 or 0.01
    lng_min, lng_max = lng_min - pad_x, lng_max + pad_x
    lat_min, lat_max = lat_min - pad_y, lat_max + pad_y
    span_x = (lng_max - lng_min) or 1.0
    span_y = (lat_max - lat_min) or 1.0
    inner_w = VIEW_W - 2 * VIEW_PAD
    inner_h = VIEW_H - 2 * VIEW_PAD

    def project(lng, lat):
        x = VIEW_PAD + (lng - lng_min) / span_x * inner_w
        y = VIEW_PAD + (lat_max - lat) / span_y * inner_h
        return x, y

    return project


def _spread_overlaps(sites, threshold=5.0):
    """重合星点的确定性环形散开。

    geocode 级坐标落在县区质心，同一县区多处文物坐标完全一致；
    按 5px 聚类，簇内 n>1 时围成半径 6.5+1.3n 的圆环，起始角随簇轮换，
    只改显示坐标，保留真实 lat/lng 供详情面板与数据校验。
    """
    clusters = []  # [{'cx', 'cy', 'items': [idx]}]
    for idx, s in enumerate(sites):
        for cl in clusters:
            if math.hypot(s['x'] - cl['cx'], s['y'] - cl['cy']) <= threshold:
                cl['items'].append(idx)
                break
        else:
            clusters.append({'cx': s['x'], 'cy': s['y'], 'items': [idx]})

    for ci, cl in enumerate(clusters):
        n = len(cl['items'])
        if n < 2:
            continue
        ring = 6.5 + 1.3 * n
        start = -math.pi / 2 + (ci % 4) * 0.35
        for k, idx in enumerate(cl['items']):
            ang = start + 2 * math.pi * k / n
            s = sites[idx]
            s['x'] = round(cl['cx'] + ring * math.cos(ang), 1)
            s['y'] = round(cl['cy'] + ring * math.sin(ang), 1)
            s['spread'] = True


def _place_labels(counties, sites):
    """县区名标签：从质心出发，贪心挑选不压其他标签、尽量少压星点的位置。"""
    order = sorted(counties, key=lambda c: (-c['total'], c['name']))
    placed = []
    offsets = [
        (0, 0), (0, -15), (0, 15), (-32, 0), (32, 0),
        (-32, -15), (32, -15), (-32, 15), (32, 15),
        (0, -28), (0, 28), (-52, 0), (52, 0),
        (-52, -15), (52, -15), (-52, 15), (52, 15),
        (0, -42), (0, 42), (-72, 0), (72, 0),
    ]
    for c in order:
        w = len(c['name']) * 12.6 + 8
        h = 15
        best = None
        for rank, (dx, dy) in enumerate(offsets):
            lx = min(max(c['x'] + dx, w / 2 + 6), VIEW_W - w / 2 - 6)
            ly = min(max(c['y'] + dy, 16), VIEW_H - 12)
            box = (lx - w / 2, ly - h / 2, lx + w / 2, ly + h / 2)
            overlap = any(
                not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3])
                for b in placed
            )
            hits = sum(
                1 for s in sites
                if box[0] - 4 <= s['x'] <= box[2] + 4 and box[1] - 4 <= s['y'] <= box[3] + 4
            )
            score = (100 if overlap else 0) + hits * 8 + rank
            if best is None or score < best[0]:
                best = (score, lx, ly, box)
        _, lx, ly, box = best
        c['lx'] = round(lx, 1)
        c['ly'] = round(ly, 1)
        placed.append(box)


def _convex_hull(points):
    """单调链求凸包（用于县区星域底纹，点少于 3 个或共线时返回空）。"""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    return hull if len(hull) >= 3 else []


def _smooth_path(points, tension=0.5):
    """Catmull-Rom 样条转三次贝塞尔，给线路与轨迹一条顺滑的星轨。"""
    pts = [(round(x, 1), round(y, 1)) for x, y in points]
    if not pts:
        return ''
    if len(pts) == 1:
        return 'M %.1f %.1f' % pts[0]
    d = ['M %.1f %.1f' % pts[0]]
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2] if i + 2 < n else pts[i + 1]
        c1x = p1[0] + (p2[0] - p0[0]) * tension / 3.0
        c1y = p1[1] + (p2[1] - p0[1]) * tension / 3.0
        c2x = p2[0] - (p3[0] - p1[0]) * tension / 3.0
        c2y = p2[1] - (p3[1] - p1[1]) * tension / 3.0
        d.append('C %.1f %.1f %.1f %.1f %.1f %.1f'
                 % (c1x, c1y, c2x, c2y, p2[0], p2[1]))
    return ' '.join(d)


def _dust():
    """固定种子的装饰星尘（不是真实文物点，仅营造星空底纹）。"""
    rng = random.Random(42)
    out = []
    for _ in range(46):
        out.append({
            'x': round(rng.uniform(10, VIEW_W - 10), 1),
            'y': round(rng.uniform(10, VIEW_H - 10), 1),
            'r': round(rng.uniform(0.5, 1.4), 2),
            'o': round(rng.uniform(0.10, 0.34), 2),
        })
    return out


@bp.route('/')
def index():
    uid = session.get('user_id')
    logged_in = bool(uid)
    username = session.get('username') or ''

    rows = (
        db.session.query(Site, SiteCoord)
        .outerjoin(SiteCoord, SiteCoord.site_id == Site.id)
        .order_by(Site.id.asc())
        .all()
    )

    intros = {
        sid: (summary or '').strip()
        for sid, summary in db.session.query(SiteIntro.site_id, SiteIntro.summary).all()
    }

    agg_rows = (
        db.session.query(
            Checkin.site_id,
            func.count(Checkin.id),
            func.count(func.distinct(Checkin.user_id)),
        )
        .group_by(Checkin.site_id)
        .all()
    )
    agg = {sid: (int(cnt), int(users)) for sid, cnt, users in agg_rows}

    my_rows = []
    if logged_in:
        my_rows = (
            db.session.query(Checkin.site_id, Checkin.visit_date)
            .filter(Checkin.user_id == uid)
            .order_by(Checkin.visit_date.asc(), Checkin.id.asc())
            .all()
        )
    my_dates = {}
    for sid, vd in my_rows:
        if sid not in my_dates:
            my_dates[sid] = vd
    my_ids = set(my_dates)

    coords = [(float(c.lng), float(c.lat)) for _, c in rows if c is not None]
    if coords:
        project = _projector([p[0] for p in coords], [p[1] for p in coords])
    else:
        def project(lng, lat):
            return VIEW_W / 2.0, VIEW_H / 2.0

    sites = []
    for site, coord in rows:
        short = _level_short(site.level)
        key = _LEVEL_KEY.get(short, 'xian')
        if coord is not None:
            lng = round(float(coord.lng), 6)
            lat = round(float(coord.lat), 6)
            x, y = project(lng, lat)
            precise = (coord.match_level or '') in ('exact', 'fuzzy')
        else:
            lng = lat = None
            x, y = VIEW_W / 2.0, VIEW_H / 2.0
            precise = False
        chk, usr = agg.get(site.id, (0, 0))
        summary = intros.get(site.id, '')
        summary_short = summary[:78] + ('…' if len(summary) > 78 else '')
        sites.append({
            'id': site.id,
            'name': site.name,
            'county': site.county,
            'level': site.level,
            'level_short': short,
            'level_key': key,
            'category': site.category,
            'batch': site.batch,
            'lat': lat,
            'lng': lng,
            'x': round(x, 1),
            'y': round(y, 1),
            'precise': precise,
            'has_intro': bool(summary),
            'summary': summary_short,
            'url': url_for('browse.site_detail', site_id=site.id),
            'plan_url': url_for('trip.index', site_id=site.id, must=site.id),
            'checkin_url': url_for('footprint.checkin', site_id=site.id),
            'checkins': chk,
            'users': usr,
            'lit': chk > 0,
            'mine': site.id in my_ids,
            'visit_date': my_dates[site.id].isoformat() if site.id in my_dates else '',
            'line_keys': [],
        })

    _spread_overlaps(sites)
    for s in sites:
        s['r'] = LEVEL_RADIUS.get(s['level_key'], 3.4)
        s['halo_r'] = round(9.0 + min(s['checkins'], 6) * 2.2, 1) if s['lit'] else 0

    site_by_id = {s['id']: s for s in sites}

    # ---- 县区聚合 + 标签位置 + 星域凸包 ----
    county_map = {}
    for s in sites:
        c = county_map.get(s['county'])
        if c is None:
            c = county_map[s['county']] = {
                'name': s['county'], 'total': 0, 'lit': 0, 'checkins': 0,
                'mine': 0, 'sites': [], '_sx': 0.0, '_sy': 0.0,
            }
        c['total'] += 1
        c['lit'] += 1 if s['lit'] else 0
        c['mine'] += 1 if s['mine'] else 0
        c['checkins'] += s['checkins']
        c['sites'].append(s['id'])
        c['_sx'] += s['x']
        c['_sy'] += s['y']

    counties = []
    for c in county_map.values():
        c['x'] = round(c['_sx'] / c['total'], 1)
        c['y'] = round(c['_sy'] / c['total'], 1)
        c['pct'] = round(c['lit'] / c['total'] * 100, 1) if c['total'] else 0
        c['full'] = c['lit'] == c['total'] and c['total'] > 0
        c['hull'] = ''
        if c['total'] >= 3:
            hull = _convex_hull([(site_by_id[sid]['x'], site_by_id[sid]['y']) for sid in c['sites']])
            if hull:
                c['hull'] = ' '.join('%.1f,%.1f' % (x, y) for x, y in hull)
        c.pop('_sx', None)
        c.pop('_sy', None)
        counties.append(c)
    counties.sort(key=lambda c: (-c['total'], c['name']))
    _place_labels(counties, sites)

    county_groups = [
        {'name': c['name'], 'total': c['total'], 'lit': c['lit'],
         'sites': [site_by_id[sid] for sid in c['sites']]}
        for c in counties
    ]

    # ---- Top5 打卡最多的站点 ----
    top5 = sorted(
        [s for s in sites if s['checkins'] > 0],
        key=lambda s: (-s['checkins'], -s['users'], s['id']),
    )[:5]

    # ---- 6 条主题线路 ----
    lines = []
    for i, ln in enumerate(LINES):
        color = LINE_COLORS[i % len(LINE_COLORS)]
        stations = []
        for st in ln['stations']:
            s = site_by_id.get(st['site_id'])
            if s is None:
                continue
            s['line_keys'].append(ln['key'])
            stations.append({
                'site_id': s['id'], 'name': s['name'],
                'x': s['x'], 'y': s['y'],
                'lit': s['lit'], 'mine': s['mine'],
            })
        lit_n = sum(1 for st in stations if st['lit'])
        my_n = sum(1 for st in stations if st['mine'])
        lines.append({
            'key': ln['key'], 'no': ln['no'], 'title': ln['title'],
            'subtitle': ln.get('subtitle', ''), 'county': ln.get('county', ''),
            'theme': ln.get('theme', ''), 'color': color,
            'stations': stations,
            'total': len(stations), 'lit': lit_n, 'my': my_n,
            'pct': round(lit_n / len(stations) * 100, 1) if stations else 0,
            'path': _smooth_path([(st['x'], st['y']) for st in stations]),
        })

    # ---- 我的点亮轨迹（按参观日期先后） ----
    trail = []
    seen_trail = set()
    for sid, vd in my_rows:
        s = site_by_id.get(sid)
        if s is None or sid in seen_trail:
            continue
        seen_trail.add(sid)
        trail.append({
            'site_id': sid, 'name': s['name'], 'county': s['county'],
            'x': s['x'], 'y': s['y'], 'visit_date': vd.isoformat(),
            'url': s['url'],
        })
    trail_path = _smooth_path([(t['x'], t['y']) for t in trail]) if len(trail) >= 2 else ''

    # ---- 统计 ----
    total_sites = len(sites)
    lit_sites = sum(1 for s in sites if s['lit'])
    lit_counties = sum(1 for c in counties if c['lit'] > 0)
    total_checkins = sum(s['checkins'] for s in sites)
    my_lit = sum(1 for s in sites if s['mine'])
    stats = {
        'total_sites': total_sites,
        'lit_sites': lit_sites,
        'unlit_sites': total_sites - lit_sites,
        'lit_pct': round(lit_sites / total_sites * 100, 1) if total_sites else 0,
        'total_counties': len(counties),
        'lit_counties': lit_counties,
        'total_checkins': total_checkins,
        'my_lit': my_lit,
        'my_checkins': len(my_rows),
    }

    hulls = [{'county': c['name'], 'points': c['hull']} for c in counties if c['hull']]

    # ---- 前端数据（内嵌 JSON，供筛选/详情/提示/动画使用） ----
    data = {
        'viewBox': {'w': VIEW_W, 'h': VIEW_H},
        'stats': stats,
        'loggedIn': logged_in,
        'username': username,
        'sites': sites,
        'counties': counties,
        'lines': lines,
        'trail': trail,
        'top5': [
            {'id': s['id'], 'name': s['name'], 'county': s['county'],
             'level_short': s['level_short'], 'checkins': s['checkins'], 'users': s['users']}
            for s in top5
        ],
    }
    data_json = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')

    return render_template(
        'atlas/index.html',
        W=VIEW_W,
        H=VIEW_H,
        sites=sites,
        counties=counties,
        county_groups=county_groups,
        hulls=hulls,
        lines=lines,
        trail=trail,
        trail_path=trail_path,
        top5=top5,
        stats=stats,
        data_json=data_json,
        logged_in=logged_in,
        username=username,
        level_defs=LEVEL_DEFS,
        dust=_dust(),
        grid_x=list(range(100, VIEW_W, 100)),
        grid_y=list(range(80, VIEW_H, 80)),
    )
