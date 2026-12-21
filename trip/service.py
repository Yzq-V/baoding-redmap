# -*- coding: utf-8 -*-
"""参观计划服务层：参数解析、候选池装配、调用 planner、行程 / 候选库读写。

routes.py 只负责鉴权、HTTP 语义与渲染；所有查库、参数归一化、排程调用都在这里。
排程规则在 trip/planner.py（由 dev-algo 实现），这里严格按 SPEC §3.3 的签名调用：
    build_plan(candidates, origin=..., days=..., start_time=..., end_time=...,
               pace=..., mode=..., prefer_intro=..., must_include=...)
时间非法 / start >= end 时 planner 抛 ValueError（中文信息），这里转成页面 error。
"""
import json
import re
import secrets

from flask import url_for
from sqlalchemy import func, or_

from common.search import like_contains, like_prefix
from extensions import db
from models import Site, SiteCoord, SiteIntro, Trip, TripItem

from .planner import ORIGINS, PACES, plan as build_plan

# 起点、节奏都以 planner 里的定义为准；模板直接用这两个常量
ORIGIN_MAP = {o['key']: o for o in ORIGINS}
PACE_KEYS = ('relaxed', 'normal', 'packed')
PACE_LIST = [PACES[k] for k in PACE_KEYS if k in PACES]

DEFAULT_SETTINGS = {
    'origin_key': 'gov',
    'days': 1,
    'start_time': '09:00',
    'end_time': '18:00',
    'pace': 'normal',
    'mode': 'driving',
    'scope': 'global',
    'only_national': False,
    'prefer_intro': False,
}
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
MAX_DAYS = 5
DEFAULT_TITLE = '我的参观计划'
SITE_LEVEL_PREFIXES = ('全国重点', '省级', '市级', '县级')


# ---------------------------------------------------------------- 基础工具
def level_short(level):
    """「全国重点文物保护单位」→「全国重点」，与地图页 / markers 的简称口径一致。"""
    if not level:
        return ''
    for prefix in SITE_LEVEL_PREFIXES:
        if level.startswith(prefix):
            return prefix
    return level


def arg_int(source, key):
    """从 MultiDict / dict 里取整数参数；缺失或非法返回 None。"""
    try:
        raw = source.get(key)
    except Exception:
        return None
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _flag_in(source, key, value):
    """同名多值（hidden + checkbox）里只要有一个等于 value 就为真。"""
    if hasattr(source, 'getlist'):
        vals = source.getlist(key)
    else:
        vals = [source.get(key)]
    return any(str(v).strip() == value for v in vals)


def _site_url(site_id):
    """文物详情链接；在脚本（无请求上下文）里退化成相对路径，保证 reset_demo 也能生成计划。"""
    try:
        return url_for('browse.site_detail', site_id=site_id)
    except RuntimeError:
        return '/browse/site/%d' % site_id


def _share_url(trip):
    if not trip.share_token:
        return None
    try:
        return url_for('trip.share_view', token=trip.share_token, _external=True)
    except RuntimeError:
        return '/plan/share/%s' % trip.share_token


# ---------------------------------------------------------------- 参数解析
def parse_settings(source, base=None):
    """把查询串 / 表单字段归一化为设置字典；非法值回退 base（缺省为默认设置）。"""
    base = base or DEFAULT_SETTINGS
    s = dict(base)
    if 'origin' in source:
        v = str(source.get('origin') or '').strip()
        if v:
            s['origin_key'] = v if v in ORIGIN_MAP else 'gov'
    if 'days' in source:
        raw = source.get('days')
        try:
            d = int(str(raw).strip())
        except (TypeError, ValueError):
            d = s['days']
        s['days'] = max(1, min(MAX_DAYS, d))
    for key, field in (('start', 'start_time'), ('end', 'end_time')):
        if key in source:
            v = str(source.get(key) or '').strip()
            if TIME_RE.match(v):
                s[field] = v
    if 'pace' in source and source.get('pace') in PACES:
        s['pace'] = source.get('pace')
    if 'mode' in source and source.get('mode') in ('driving', 'walking'):
        s['mode'] = source.get('mode')
    if 'scope' in source and source.get('scope') in ('global', 'candidate'):
        s['scope'] = source.get('scope')
    # 复选框：表单里出现 level / level_present 才更新（hidden 空值 + checkbox 同 name 也能正确取到）
    if 'level_present' in source or 'level' in source:
        s['only_national'] = _flag_in(source, 'level', 'gj')
    if 'prefer_present' in source or 'prefer' in source:
        s['prefer_intro'] = _flag_in(source, 'prefer', '1')
    return s


def time_error(settings):
    """开始时间不早于结束时间时返回中文错误，否则 None。"""
    if settings['start_time'] >= settings['end_time']:
        return '结束时间需要晚于出发时间'
    return None


def parse_site_ids(source):
    """候选库参数：sites=1,2,3 或重复的 site=1&site=2，按出现顺序去重。"""
    raw = []
    if 'sites' in source:
        raw.extend(str(source.get('sites') or '').split(','))
    if 'site' in source:
        if hasattr(source, 'getlist'):
            raw.extend(source.getlist('site'))
        else:
            raw.append(source.get('site'))
    ids = []
    for x in raw:
        x = str(x).strip()
        if not x:
            continue
        try:
            sid = int(x)
        except ValueError:
            continue
        if sid not in ids:
            ids.append(sid)
    return ids


def existing_site_ids(ids):
    """过滤掉库里不存在的文物 id，保留原顺序（未知 site_id 忽略）。"""
    if not ids:
        return []
    rows = db.session.query(Site.id).filter(Site.id.in_(ids)).all()
    have = {r[0] for r in rows}
    return [i for i in ids if i in have]


def settings_of_trip(trip):
    """把数据库里的行程设置还原成设置字典（replan 的 base）。"""
    return {
        'origin_key': trip.origin_key if trip.origin_key in ORIGIN_MAP else 'gov',
        'days': max(1, min(MAX_DAYS, int(trip.days or 1))),
        'start_time': trip.start_time or '09:00',
        'end_time': trip.end_time or '18:00',
        'pace': trip.pace if trip.pace in PACES else 'normal',
        'mode': trip.mode if trip.mode in ('driving', 'walking') else 'driving',
        'scope': trip.scope if trip.scope in ('global', 'candidate') else 'global',
        'only_national': bool(trip.only_national),
        'prefer_intro': bool(trip.prefer_intro),
    }


def settings_to_query(settings, site_ids=None, site_id=None):
    """保存失败回跳工作台时把设置原样带回查询串。"""
    q = {
        'origin': settings['origin_key'],
        'days': settings['days'],
        'start': settings['start_time'],
        'end': settings['end_time'],
        'pace': settings['pace'],
        'mode': settings['mode'],
        'scope': settings['scope'],
    }
    if settings['only_national']:
        q['level'] = 'gj'
    if settings['prefer_intro']:
        q['prefer'] = '1'
    if site_ids:
        q['sites'] = ','.join(str(i) for i in site_ids)
    if site_id is not None:
        q['site_id'] = site_id
    return q


# ---------------------------------------------------------------- 候选池与排程
def _candidate_dict(site, coord, intro_ids):
    return {
        'id': site.id,
        'name': site.name,
        'county': site.county or '',
        'level_short': level_short(site.level),
        'category': site.category or '',
        'lat': float(coord.lat),
        'lng': float(coord.lng),
        'precise': coord.match_level in ('exact', 'fuzzy'),
        'has_intro': site.id in intro_ids,
        'url': _site_url(site.id),
    }


def _load_candidate_rows(ids=None, only_national=False):
    """取带坐标的文物（可按 id 集合 / 只看全国重点过滤），附带「有简介」的 id 集合。"""
    q = db.session.query(Site, SiteCoord).join(SiteCoord, SiteCoord.site_id == Site.id)
    if only_national:
        q = q.filter(Site.level.like('全国重点%'))
    if ids is not None:
        if not ids:
            return []
        q = q.filter(Site.id.in_(ids))
    rows = q.order_by(Site.id).all()
    intro_ids = {r[0] for r in db.session.query(SiteIntro.site_id).all()}
    return [(s, c, intro_ids) for s, c in rows]


def build_candidates(settings, site_ids=None, must_include=None):
    """按 scope 组装候选池：global 用全部（可只看全国重点），candidate 只用候选库。

    must_include 里的文物即使不在候选库 / 被「只看全国重点」过滤掉，也会补进候选池，
    保证必去站点能被 planner 排入（排不下时由 planner 放进 unplanned 并给 warning）。
    """
    must_include = [i for i in (must_include or []) if i is not None]
    only_national = bool(settings['only_national'])

    if settings['scope'] == 'candidate':
        ids = list(site_ids or [])
        for i in must_include:
            if i not in ids:
                ids.append(i)
        rows = _load_candidate_rows(ids=ids, only_national=only_national)
        have = {s.id for s, c, _ in rows}
        extra_ids = [i for i in must_include if i not in have]
        if extra_ids:
            rows.extend(_load_candidate_rows(ids=extra_ids))
        by_id = {s.id: (s, c, intro) for s, c, intro in rows}
        ordered = [by_id[i] for i in ids if i in by_id]
        return [_candidate_dict(s, c, intro) for s, c, intro in ordered]

    rows = _load_candidate_rows(only_national=only_national)
    have = {s.id for s, c, _ in rows}
    extra_ids = [i for i in must_include if i not in have]
    if extra_ids:
        rows.extend(_load_candidate_rows(ids=extra_ids))
    return [_candidate_dict(s, c, intro) for s, c, intro in rows]


def pool_size(settings, site_ids=None):
    """工作台展示的「可排候选总数」。"""
    if settings['scope'] == 'candidate':
        ids = [i for i in (site_ids or []) if i is not None]
        if not ids:
            return 0
        q = db.session.query(func.count(SiteCoord.site_id)).join(
            Site, Site.id == SiteCoord.site_id).filter(Site.id.in_(ids))
        if settings['only_national']:
            q = q.filter(Site.level.like('全国重点%'))
        return q.scalar() or 0
    q = db.session.query(func.count(SiteCoord.site_id)).join(
        Site, Site.id == SiteCoord.site_id)
    if settings['only_national']:
        q = q.filter(Site.level.like('全国重点%'))
    return q.scalar() or 0


def compute_plan(settings, site_ids=None, must_include=None):
    """调用 planner 排程；返回 (plan, error)。参数非法 / 排程抛 ValueError 时 plan 为 None。"""
    err = time_error(settings)
    if err:
        return None, err
    candidates = build_candidates(settings, site_ids, must_include)
    origin = ORIGIN_MAP.get(settings['origin_key'], ORIGINS[0])
    try:
        plan = build_plan(
            candidates,
            origin=origin,
            days=settings['days'],
            start_time=settings['start_time'],
            end_time=settings['end_time'],
            pace=settings['pace'],
            mode=settings['mode'],
            prefer_intro=bool(settings['prefer_intro']),
            must_include=list(must_include) if must_include else None,
        )
    except ValueError as e:
        return None, str(e) or '行程参数不合法'
    return plan, None


def candidates_selected(site_ids):
    """已选候选（工作台 chips）的展示信息。"""
    if not site_ids:
        return []
    rows = db.session.query(Site).filter(Site.id.in_(site_ids)).all()
    by_id = {s.id: s for s in rows}
    out = []
    for sid in site_ids:
        s = by_id.get(sid)
        if s is None:
            continue
        out.append({
            'id': s.id, 'name': s.name, 'county': s.county or '',
            'level_short': level_short(s.level), 'category': s.category or '',
        })
    return out


def all_sites():
    """无 JS 降级用：全部带坐标文物（按县区、名称排序）。"""
    rows = db.session.query(Site).join(
        SiteCoord, SiteCoord.site_id == Site.id).order_by(Site.county, Site.name).all()
    return [{'id': s.id, 'name': s.name, 'county': s.county or '',
             'level_short': level_short(s.level)} for s in rows]


def sites_json_items(q='', county='', level=''):
    """候选搜索接口 /plan/sites.json 的条目。"""
    query = db.session.query(Site, SiteCoord).join(SiteCoord, SiteCoord.site_id == Site.id)
    if county:
        query = query.filter(Site.county == county)
    if level:
        if level == 'gj':
            query = query.filter(Site.level.like('全国重点%'))
        else:
            query = query.filter(Site.level.like(like_prefix(level), escape='\\'))
    if q:
        pat = like_contains(q)
        query = query.filter(or_(
            Site.name.like(pat, escape='\\'),
            Site.county.like(pat, escape='\\'),
            Site.category.like(pat, escape='\\'),
        ))
    intro_ids = {r[0] for r in db.session.query(SiteIntro.site_id).all()}
    return [_candidate_dict(s, c, intro_ids) for s, c in query.order_by(Site.id).all()]


def index_context(args):
    """工作台 GET 参数解析 + 按需排程；返回模板需要的全部数据。"""
    settings = parse_settings(args)
    raw_ids = parse_site_ids(args)
    site_id = arg_int(args, 'site_id')
    if site_id is None:
        # lead 转述里曾写作 must=<site_id>，这里兼容为别名
        site_id = arg_int(args, 'must')
    if site_id is not None and site_id not in raw_ids:
        raw_ids.append(site_id)
    site_ids = existing_site_ids(raw_ids)
    if site_id is not None and site_id not in site_ids:
        site_id = None
    if site_id is not None:
        settings['scope'] = 'candidate'
    go = str(args.get('go') or '').strip() == '1' or site_id is not None

    error = time_error(settings)
    plan = None
    if not error and go:
        plan, error = compute_plan(settings, site_ids,
                                   must_include=[site_id] if site_id is not None else None)

    return {
        'settings': settings,
        'site_ids': site_ids,
        'site_id': site_id,
        'go': go,
        'error': error,
        'plan': plan,
        'candidates_selected': candidates_selected(site_ids),
        'pool_size': pool_size(settings, site_ids),
        'sites_param': ','.join(str(i) for i in site_ids),
    }


# ---------------------------------------------------------------- 行程读写
def plan_of(trip):
    """把 trip.plan_json 解析回字典；空 / 损坏返回 None。"""
    if not trip.plan_json:
        return None
    try:
        return json.loads(trip.plan_json)
    except (TypeError, ValueError):
        return None


def trip_dict(trip):
    """模板 / 分享页用的行程字典（SPEC §3.4）。"""
    return {
        'trip_id': trip.trip_id,
        'title': trip.title,
        'origin_key': trip.origin_key,
        'origin_name': trip.origin_name,
        'days': trip.days,
        'start_time': trip.start_time,
        'end_time': trip.end_time,
        'pace': trip.pace,
        'pace_label': PACES.get(trip.pace, {}).get('label', trip.pace),
        'mode': trip.mode,
        'scope': trip.scope,
        'only_national': bool(trip.only_national),
        'prefer_intro': bool(trip.prefer_intro),
        'created_at': trip.created_at,
        'updated_at': trip.updated_at,
        'share_token': trip.share_token,
        'share_url': _share_url(trip),
    }


def _stops_count(trip):
    plan = plan_of(trip)
    if isinstance(plan, dict):
        summary = plan.get('summary') or {}
        if isinstance(summary, dict) and isinstance(summary.get('stops'), int):
            return summary['stops']
    return db.session.query(func.count(TripItem.item_id)).filter(
        TripItem.trip_id == trip.trip_id, TripItem.status == 'scheduled').scalar() or 0


def trip_list_dict(trip):
    """行程列表项（SPEC §3.4）：在行程字典基础上补 stops。"""
    d = trip_dict(trip)
    d['stops'] = _stops_count(trip)
    return d


def my_trips(user_id, limit=5):
    """当前用户的行程（最近更新在前）；limit=0 表示不限条数。"""
    q = Trip.query.filter_by(user_id=user_id).order_by(
        Trip.updated_at.desc(), Trip.trip_id.desc())
    if limit:
        q = q.limit(limit)
    return [trip_list_dict(t) for t in q.all()]


def candidate_library(trip):
    """详情页候选库：当前非 removed 的项（candidate / scheduled）。"""
    rows = db.session.query(TripItem, Site).join(
        Site, Site.id == TripItem.site_id).filter(
        TripItem.trip_id == trip.trip_id, TripItem.status != 'removed').order_by(
        TripItem.sort_order, TripItem.item_id).all()
    return [{
        'id': s.id, 'name': s.name, 'county': s.county or '',
        'level_short': level_short(s.level), 'category': s.category or '',
        'status': it.status,
    } for it, s in rows]


def sync_items(trip, plan, selected_ids=None):
    """按新计划同步 trip_item：排入 → scheduled，其余非 removed 项 → candidate，removed 保持。

    scope=global 保存时把计划排入的站点也写入 trip_item（scheduled）；
    重新规划时同步 status；被用户移除的保持 removed，不重新加回。
    """
    planned = []
    for day in (plan or {}).get('days', []) or []:
        for stop in day.get('stops', []) or []:
            sid = stop.get('id')
            if isinstance(sid, int) and sid not in planned:
                planned.append(sid)
    selected = list(selected_ids or [])

    items = TripItem.query.filter_by(trip_id=trip.trip_id).all()
    existing = {it.site_id: it for it in items}
    order = max([it.sort_order or 0 for it in items] + [0])

    for sid in planned:
        it = existing.get(sid)
        if it is None:
            order += 1
            it = TripItem(trip_id=trip.trip_id, site_id=sid, status='scheduled', sort_order=order)
            db.session.add(it)
            existing[sid] = it
        else:
            it.status = 'scheduled'

    for sid in selected:
        it = existing.get(sid)
        if it is None:
            order += 1
            it = TripItem(trip_id=trip.trip_id, site_id=sid, status='candidate', sort_order=order)
            db.session.add(it)
            existing[sid] = it
        elif sid not in planned:
            it.status = 'candidate'

    # 其余非 removed 项（比如上一版计划排入、这版没排入的站点）回到 candidate，保留在候选库里
    for sid, it in existing.items():
        if it.status != 'removed' and sid not in planned:
            it.status = 'candidate'


def create_trip(user_id, settings, site_ids, title=None):
    """新建行程并排程；返回 (trip, error)。失败时返回 (None, 中文错误)。"""
    err = time_error(settings)
    if err:
        return None, err
    plan, err = compute_plan(settings, site_ids)
    if err:
        return None, err
    origin = ORIGIN_MAP.get(settings['origin_key'], ORIGINS[0])
    title = (title or '').strip()[:100] or ('保定红色足迹 · %d日计划' % settings['days'])
    trip = Trip(
        user_id=user_id,
        title=title,
        origin_key=origin['key'],
        origin_name=origin['name'],
        days=settings['days'],
        start_time=settings['start_time'],
        end_time=settings['end_time'],
        pace=settings['pace'],
        mode=settings['mode'],
        scope=settings['scope'],
        only_national=bool(settings['only_national']),
        prefer_intro=bool(settings['prefer_intro']),
        plan_json=json.dumps(plan, ensure_ascii=False),
    )
    db.session.add(trip)
    try:
        db.session.flush()
        sync_items(trip, plan, site_ids if settings['scope'] == 'candidate' else [])
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return trip, None


def replan_trip(trip, form):
    """按表单重排行程：只更新表单里出现的设置字段，缺省保留原值。

    表单里带 sites / site 时按全量同步候选库（未列出的非 removed 项置 removed）；
    extra_site_id 先加入候选库再作为必去站重排（补位建议一键加入）。
    成功返回 None，参数非法返回中文错误（不修改行程与候选库）。
    """
    settings = parse_settings(form, base=settings_of_trip(trip))
    title = trip.title
    if 'title' in form:
        t = str(form.get('title') or '').strip()[:100]
        if t:
            title = t

    items = TripItem.query.filter_by(trip_id=trip.trip_id).all()
    existing = {it.site_id: it for it in items}
    order = max([it.sort_order or 0 for it in items] + [0])

    def ensure_item(sid):
        nonlocal order
        it = existing.get(sid)
        if it is None:
            order += 1
            it = TripItem(trip_id=trip.trip_id, site_id=sid, status='candidate', sort_order=order)
            db.session.add(it)
            existing[sid] = it
        elif it.status == 'removed':
            it.status = 'candidate'
        return it

    if 'sites' in form or 'site' in form:
        new_ids = existing_site_ids(parse_site_ids(form))
        for sid in new_ids:
            ensure_item(sid)
        for sid, it in existing.items():
            if sid not in new_ids and it.status != 'removed':
                it.status = 'removed'

    extra = arg_int(form, 'extra_site_id')
    if extra is not None and db.session.get(Site, extra) is None:
        extra = None
    if extra is not None:
        ensure_item(extra)

    lib_ids = [sid for sid, it in existing.items() if it.status != 'removed']
    must_include = [extra] if extra is not None else None
    plan, err = compute_plan(settings, lib_ids, must_include=must_include)
    if err:
        db.session.rollback()
        return err

    origin = ORIGIN_MAP.get(settings['origin_key'], ORIGINS[0])
    trip.title = title
    trip.origin_key = origin['key']
    trip.origin_name = origin['name']
    trip.days = settings['days']
    trip.start_time = settings['start_time']
    trip.end_time = settings['end_time']
    trip.pace = settings['pace']
    trip.mode = settings['mode']
    trip.scope = settings['scope']
    trip.only_national = bool(settings['only_national'])
    trip.prefer_intro = bool(settings['prefer_intro'])
    trip.plan_json = json.dumps(plan, ensure_ascii=False)
    sync_items(trip, plan, lib_ids if settings['scope'] == 'candidate' else [])
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return None


def add_item(trip, site_id):
    """把文物加入候选库（已移除的恢复 candidate，已在库里的不变）；返回提示文案。"""
    items = TripItem.query.filter_by(trip_id=trip.trip_id).all()
    existing = {it.site_id: it for it in items}
    it = existing.get(site_id)
    if it is not None:
        if it.status == 'removed':
            it.status = 'candidate'
            db.session.commit()
            return '已恢复到候选库'
        return '该文物已在候选库中'
    order = max([x.sort_order or 0 for x in items] + [0]) + 1
    db.session.add(TripItem(trip_id=trip.trip_id, site_id=site_id,
                            status='candidate', sort_order=order))
    db.session.commit()
    return '已加入候选库'


def remove_item(trip, site_id):
    """从候选库移除（status=removed，不物理删除），并按剩余候选库重排计划。

    移除的站点如果原本已排入行程，会从计划里去掉（其余设置不变）；
    不在候选库返回 None。
    """
    it = TripItem.query.filter_by(trip_id=trip.trip_id, site_id=site_id).first()
    if it is None or it.status == 'removed':
        return None
    it.status = 'removed'
    db.session.flush()
    lib_ids = [x.site_id for x in TripItem.query.filter_by(trip_id=trip.trip_id).all()
               if x.status != 'removed']
    settings = settings_of_trip(trip)
    plan, err = compute_plan(settings, lib_ids)
    if not err and plan is not None:
        trip.plan_json = json.dumps(plan, ensure_ascii=False)
        sync_items(trip, plan, lib_ids if trip.scope == 'candidate' else [])
    db.session.commit()
    return '已从候选库移除'


def _new_share_token():
    for _ in range(10):
        token = secrets.token_urlsafe(12)
        if Trip.query.filter_by(share_token=token).first() is None:
            return token
    return secrets.token_urlsafe(16)


def set_share(trip, enable):
    """开启（enable=True 生成 token，已有则保留）或取消分享链接。"""
    if enable:
        if not trip.share_token:
            trip.share_token = _new_share_token()
        db.session.commit()
        return '已开启分享，分享链接已生成'
    trip.share_token = None
    db.session.commit()
    return '已取消分享'
