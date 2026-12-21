# -*- coding: utf-8 -*-
"""第 5 轮：参观计划（trip 蓝图，/plan/）验收测试。

对应 SPEC §3 与 PM 需求 §4.C（C1–C14、C17），可重复运行：
    - 注册临时用户 acc_trip_<tag> / acc_trip2_<tag>（强密码 + 注入验证码摘要走生产校验）；
    - 所有写库操作（保存/重排/候选/分享/删除）只作用于临时用户的行程；
    - finally 清理临时用户的 trip_item / trip / 用户，并对比跑前跑后全表计数；
    - 同时复核演示数据（testuser 1 条 2 天行程、admin 1 条 1 天行程）。

跑法：D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_trip.py
"""
import json
import re
import sys
import time
import traceback
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import func  # noqa: E402

from app import create_app  # noqa: E402
from auth.captcha import _digest  # noqa: E402
from extensions import db  # noqa: E402
from models import (AppUser, Checkin, Designation, Museum, Photo, Site,  # noqa: E402
                    SiteCoord, SiteIntro, Source, Trip, TripItem)

PWD = 'Kp7!mQ2#vR'          # 合规强密码：≥8 位、含字母数字符号、无连续序列、不含用户名
CAPTCHA = 'ABCD'
TAG = uuid.uuid4().hex[:6]
USER1 = 'acc_trip_' + TAG
USER2 = 'acc_trip2_' + TAG

app = create_app()
app.config.update(TESTING=True)
RESULTS = []                # [(name, state)]
CLEAN = {'usernames': [USER1, USER2], 'trip_ids': set()}


# --------------------------------------------------------------------------- 工具
def check(name, cond, detail=''):
    state = 'PASS' if cond else 'FAIL'
    RESULTS.append((name, state))
    line = '  [%s] %s' % (state, name)
    if detail != '':
        line += '  -> %s' % (detail,)
    print(line)
    return bool(cond)


def make_captcha(client, code=CAPTCHA):
    with client.session_transaction() as sess:
        sess['captcha_hash'] = _digest(code)
        sess['captcha_at'] = int(time.time())


def register(client, username, password=PWD):
    make_captcha(client, CAPTCHA)
    return client.post('/auth/register', data={
        'username': username, 'password': password,
        'password2': password, 'captcha': CAPTCHA,
    }, follow_redirects=False)


def uid_of(username):
    with app.app_context():
        u = AppUser.query.filter_by(username=username).first()
        return u.id if u else None


def snapshot():
    with app.app_context():
        tables = [Site, Source, Photo, Checkin, AppUser, Museum, SiteCoord,
                  SiteIntro, Designation, Trip, TripItem]
        return {m.__tablename__: db.session.query(m).count() for m in tables}


def cleanup():
    """删除临时用户及其全部行程（trip_item 外键 CASCADE，显式删更稳）与用户。"""
    with app.app_context():
        uids = [u.id for u in AppUser.query.filter(
            AppUser.username.in_(CLEAN['usernames'])).all()]
        tids = set(CLEAN['trip_ids'])
        if uids:
            tids |= {t.trip_id for t in Trip.query.filter(
                Trip.user_id.in_(uids)).all()}
        if tids:
            TripItem.query.filter(TripItem.trip_id.in_(list(tids))).delete(
                synchronize_session=False)
            Trip.query.filter(Trip.trip_id.in_(list(tids))).delete(
                synchronize_session=False)
        if uids:
            AppUser.query.filter(AppUser.id.in_(uids)).delete(
                synchronize_session=False)
        db.session.commit()


def strip_tags(s):
    return re.sub(r'<[^>]+>', '', s)


def stop_ids(h):
    """从时间线 <ol> 块中提取站点 id（SPEC：时间线用 <ol>）。"""
    blocks = re.findall(r'<ol[^>]*>(.*?)</ol>', h, re.S)
    if not blocks:
        return set()
    ids = set()
    for b in blocks:
        ids |= {int(x) for x in re.findall(r'/browse/site/(\d+)', b)}
    return ids


def trip_row(trip_id):
    with app.app_context():
        t = db.session.get(Trip, trip_id)
        if t is None:
            return None
        return {
            'trip_id': t.trip_id, 'user_id': t.user_id, 'title': t.title,
            'origin_key': t.origin_key, 'days': t.days,
            'start_time': t.start_time, 'end_time': t.end_time,
            'pace': t.pace, 'mode': t.mode, 'scope': t.scope,
            'only_national': t.only_national, 'prefer_intro': t.prefer_intro,
            'plan_json': t.plan_json, 'share_token': t.share_token,
        }


def trip_items(trip_id):
    with app.app_context():
        return {i.site_id: i.status for i in
                TripItem.query.filter_by(trip_id=trip_id).all()}


def plan_of(trip_id):
    row = trip_row(trip_id)
    if not row or not row['plan_json']:
        return None
    try:
        return json.loads(row['plan_json'])
    except ValueError:
        return None


def plan_stop_ids(plan):
    ids = []
    for d in (plan or {}).get('days') or []:
        for st in d.get('stops') or []:
            if st.get('id') is not None:
                ids.append(int(st['id']))
    return ids


def db_ids(sql_filter=None):
    with app.app_context():
        q = db.session.query(Site.id)
        if sql_filter is not None:
            q = q.filter(sql_filter)
        return {r[0] for r in q.all()}


# --------------------------------------------------------------------------- C1 工作台（游客）
def group_workbench(guest):
    r = guest.get('/plan/')
    h = r.get_data(as_text=True)
    check('C1 游客 GET /plan/ 200', r.status_code == 200, r.status_code)
    check('C1 标题「参观计划」与 eyebrow PLAN A VISIT',
          '参观计划' in h and 'PLAN A VISIT' in h)
    need_fields = ('origin', 'days', 'start', 'end', 'pace', 'mode',
                   'scope', 'level', 'prefer')
    miss = [k for k in need_fields if ('name="%s"' % k) not in h]
    check('C1 设置表单字段齐全（origin/days/start/end/pace/mode/scope/level/prefer）',
          not miss, miss)
    check('C1 四个出发地预设齐全',
          all(n in h for n in ('保定市人民政府', '保定东站', '保定站', '直隶总督署')))
    check('C1 三档节奏与两种出行方式齐全',
          all(n in h for n in ('轻松', '适中', '紧凑', '自驾', '步行')))
    check('C1 提交按钮「生成计划」与候选池计数（106）',
          '生成计划' in h and '106' in h)
    check('C1 无 JS 候选库 checkbox 列表（name="site"，≥106 项）',
          h.count('name="site"') >= 106 and 'type="checkbox"' in h,
          h.count('name="site"'))
    check('C1 默认不生成预览（无 Day 1）', 'Day 1' not in h)
    # 空工作台（尚未预览）不渲染保存块；页头登录入口可用；预览页的 next 回跳见 C8
    check('C1 游客工作台含登录入口（/auth/login）且不显示保存表单',
          '/auth/login' in h and '登录' in h and '保存这个行程' not in h)
    check('C1 底部说明含「不估算费用」「不编造票价」',
          '不估算费用' in h and '不编造票价' in h)
    check('C1 工作台无答题闯关残留', '答题闯关' not in h and '/quiz/' not in h)

    # 候选文物列表 JSON
    r = guest.get('/plan/sites.json')
    j = r.get_json() or {}
    items = (j.get('data') or {}).get('items') or []
    check('C1 /plan/sites.json 200、code=0、items 106 条',
          r.status_code == 200 and j.get('code') == 0 and len(items) == 106,
          (r.status_code, j.get('code'), len(items)))
    need = {'id', 'name', 'county', 'level_short', 'category', 'lat', 'lng',
            'precise', 'has_intro', 'url'}
    bad_shape = [i.get('id') for i in items if not need <= set(i.keys())]
    check('C1 sites.json 每项字段符合契约（含 lat/lng/precise/has_intro/url）',
          not bad_shape, bad_shape[:5])
    bad_url = [i.get('id') for i in items if i.get('url') != '/browse/site/%s' % i.get('id')]
    check('C1 sites.json url 均为 /browse/site/<id>', not bad_url, bad_url[:5])
    check('C1 sites.json 的 id 集合与库内 106 处文物一致',
          {int(i['id']) for i in items} == db_ids())

    r = guest.get('/plan/sites.json', query_string={'q': '冉庄'})
    items_q = ((r.get_json() or {}).get('data') or {}).get('items') or []
    check('C1 sites.json?q=冉庄 命中 1 条且为 id=10',
          len(items_q) == 1 and int(items_q[0]['id']) == 10, [i.get('id') for i in items_q])
    with app.app_context():
        fp_cnt = Site.query.filter_by(county='阜平县').count()
    r = guest.get('/plan/sites.json', query_string={'county': '阜平县'})
    items_c = ((r.get_json() or {}).get('data') or {}).get('items') or []
    check('C1 sites.json?county=阜平县 条数与库一致（%d）' % fp_cnt,
          len(items_c) == fp_cnt and all(i['county'] == '阜平县' for i in items_c),
          len(items_c))
    r = guest.get('/plan/sites.json', query_string={'q': 'zzz不存在zzz'})
    items_n = ((r.get_json() or {}).get('data') or {}).get('items') or []
    check('C1 sites.json 无匹配关键词返回空列表', items_n == [], len(items_n))
    # level 过滤：兼容「全国重点」与「gj」两种传参
    r = guest.get('/plan/sites.json', query_string={'level': '全国重点'})
    items_l = ((r.get_json() or {}).get('data') or {}).get('items') or []
    if not items_l:
        r = guest.get('/plan/sites.json', query_string={'level': 'gj'})
        items_l = ((r.get_json() or {}).get('data') or {}).get('items') or []
    with app.app_context():
        gj_cnt = Site.query.filter(Site.level.like('全国重点%')).count()
    check('C1 sites.json?level=全国重点 只返回全国重点（%d 条）' % gj_cnt,
          len(items_l) == gj_cnt
          and all(str(i.get('level_short', '')).startswith('全国重点') for i in items_l),
          (len(items_l), {i.get('level_short') for i in items_l}))


# --------------------------------------------------------------------------- C2/C3/C4/C6/C7 预览
def group_preview(guest):
    base = '/plan/'
    # 1 天 normal driving
    r = guest.get(base, query_string={'go': '1', 'origin': 'gov', 'days': '1',
                                      'start': '09:00', 'end': '18:00',
                                      'pace': 'normal', 'mode': 'driving'})
    h = r.get_data(as_text=True)
    ids = stop_ids(h)
    check('C2 1 天 normal 预览 200 且仅 Day 1',
          r.status_code == 200 and 'Day 1' in h and 'Day 2' not in h, r.status_code)
    check('C2 1 天 normal 站数 3–5（pace normal）', 3 <= len(ids) <= 5, sorted(ids))
    check('C2 汇总条含公里与耗时信息', '公里' in h and ('分钟' in h or '小时' in h))
    check('C2/C3 时间线含出发/到站与停留信息',
          ('出发' in h) and ('停留' in h) and '/browse/site/' in h)
    check('C3 告警含「名录未收录开放时间」提醒', '名录未收录开放时间' in h)
    # 1 天 normal 已排满候选池顺位，补位建议为空；2 天 normal 才有未排入的候选可补位
    r7 = guest.get(base, query_string={'go': '1', 'origin': 'gov', 'days': '2',
                                       'start': '09:00', 'end': '18:00',
                                       'pace': 'normal', 'mode': 'driving'})
    h7 = r7.get_data(as_text=True)
    check('C7 预览含补位建议与「加入候选并重排」入口（2 天 normal 预览）',
          r7.status_code == 200 and '补位建议' in h7 and '加入候选并重排' in h7
          and 'name="sites"' in h7,
          (r7.status_code, h7.count('加入候选并重排')))
    check('C8 游客预览页提示登录后保存（/auth/login?next=/plan/）',
          '/auth/login' in h and 'next=' in h)

    # 三档节奏（1 天）
    r = guest.get(base, query_string={'go': '1', 'days': '1', 'pace': 'relaxed'})
    ids_r = stop_ids(r.get_data(as_text=True))
    check('C2 1 天 relaxed 站数 2–3', r.status_code == 200 and 2 <= len(ids_r) <= 3,
          sorted(ids_r))
    r = guest.get(base, query_string={'go': '1', 'days': '1', 'pace': 'packed'})
    ids_p = stop_ids(r.get_data(as_text=True))
    check('C2 1 天 packed 站数 4–7', r.status_code == 200 and 4 <= len(ids_p) <= 7,
          sorted(ids_p))

    # 2 天 relaxed + 出发地 east + prefer
    r = guest.get(base, query_string={'go': '1', 'origin': 'east', 'days': '2',
                                      'pace': 'relaxed', 'mode': 'driving',
                                      'prefer': '1'})
    h2 = r.get_data(as_text=True)
    ids2 = stop_ids(h2)
    check('C2 2 天 relaxed 预览含 Day 1/Day 2 且无 Day 3',
          r.status_code == 200 and 'Day 1' in h2 and 'Day 2' in h2 and 'Day 3' not in h2,
          r.status_code)
    check('C2 2 天 relaxed 总站数 4–6（每天 2–3）', 4 <= len(ids2) <= 6, sorted(ids2))
    check('C2 出发地为保定东站时页面显示该预设', '保定东站' in h2)

    # 5 天 packed（C6 天数不缩水）
    r = guest.get(base, query_string={'go': '1', 'days': '5', 'pace': 'packed',
                                      'mode': 'driving'})
    h5 = r.get_data(as_text=True)
    ids5 = stop_ids(h5)
    days_present = [n for n in range(1, 7) if ('Day %d' % n) in h5]
    check('C6 请求 5 天返回 Day 1..Day 5 全部 5 个 day 块（无 Day 6）',
          r.status_code == 200 and days_present == [1, 2, 3, 4, 5], days_present)
    check('C2 5 天 packed 总站数 ≤ 35 且 > 0', 0 < len(ids5) <= 35, len(ids5))

    # 步行
    r = guest.get(base, query_string={'go': '1', 'days': '1', 'pace': 'normal',
                                      'mode': 'walking'})
    hw = r.get_data(as_text=True)
    idsw = stop_ids(hw)
    check('C2 步行模式 200、页面显示步行、站数 1–5',
          r.status_code == 200 and '步行' in hw and 1 <= len(idsw) <= 5,
          sorted(idsw))

    # 只看全国重点
    national = db_ids(Site.level.like('全国重点%'))
    r = guest.get(base, query_string={'go': '1', 'days': '2', 'level': 'gj',
                                      'pace': 'normal'})
    hg = r.get_data(as_text=True)
    idsg = stop_ids(hg)
    check('C2 只看全国重点：计划站点均来自全国重点（5 处）',
          r.status_code == 200 and len(idsg) >= 1 and idsg <= national,
          (sorted(idsg), sorted(idsg - national)))

    # 候选模式
    r = guest.get(base, query_string={'go': '1', 'scope': 'candidate',
                                      'sites': '10,1', 'days': '1', 'pace': 'normal'})
    hc = r.get_data(as_text=True)
    idsc = stop_ids(hc)
    check('C2 候选模式（sites=10,1）站点只来自候选库且至少排入 1 处',
          r.status_code == 200 and 1 <= len(idsc) and idsc <= {10, 1}, sorted(idsc))
    check('C2 候选模式页面显示候选「冉庄地道战遗址」',
          '冉庄地道战遗址' in hc)

    # site_id 带入：自动并入候选、scope=candidate、自动预览、必去
    r = guest.get(base, query_string={'site_id': '10'})
    hs = r.get_data(as_text=True)
    idss = stop_ids(hs)
    check('C2 site_id=10 自动预览且只排候选库（仅 site 10）',
          r.status_code == 200 and 'Day 1' in hs and idss == {10}, sorted(idss))
    check('C2 site_id=10 页面出现冉庄地道战遗址/清苑区/必去标记',
          '冉庄地道战遗址' in hs and '清苑区' in hs and '必去' in hs)

    # 多个 site 参数
    r = guest.get(base, query_string=[('go', '1'), ('scope', 'candidate'),
                                      ('site', '10'), ('site', '1'),
                                      ('days', '1'), ('pace', 'normal')])
    hm = r.get_data(as_text=True)
    idsm = stop_ids(hm)
    check('C2 多个 site 参数（site=10&site=1）均并入候选库',
          r.status_code == 200 and idsm <= {10, 1}
          and '冉庄地道战遗址' in hm and '育德中学旧址' in hm, sorted(idsm))

    # 非法时间：start >= end → 中文错误且不排程
    for st, en in (('18:00', '09:00'), ('09:00', '09:00')):
        r = guest.get(base, query_string={'go': '1', 'start': st, 'end': en})
        he = r.get_data(as_text=True)
        check('C4 start=%s end=%s 显示中文错误且不排程' % (st, en),
              r.status_code == 200 and '结束时间' in he
              and ('晚于' in he or '早于' in he or '不正确' in he)
              and 'Day 1' not in he, r.status_code)

    # 非法参数回退默认，不 500
    r = guest.get(base, query_string={'go': '1', 'days': '99', 'origin': 'xxx',
                                      'pace': 'yyy', 'mode': 'zzz'})
    hbad = r.get_data(as_text=True)
    check('C4 非法 origin/pace/mode/days 回退默认不 500（days=99 → 5 天）',
          r.status_code == 200 and 'Day 5' in hbad and 'Day 6' not in hbad,
          r.status_code)
    r = guest.get(base, query_string={'go': '1', 'days': '0'})
    h0 = r.get_data(as_text=True)
    check('C4 days=0 回退为 1 天', r.status_code == 200 and 'Day 1' in h0
          and 'Day 2' not in h0, r.status_code)

    # 未知 site_id 忽略
    r = guest.get(base, query_string={'site_id': '999999'})
    hu = r.get_data(as_text=True)
    check('C4 未知 site_id 被忽略（不出现 999999、不自动预览）',
          r.status_code == 200 and '999999' not in hu and 'Day 1' not in hu,
          r.status_code)


# --------------------------------------------------------------------------- C8/C9/C10 保存/我的行程/权限
def group_save_and_perm(guest, user1, user2):
    uid1, uid2 = uid_of(USER1), uid_of(USER2)
    check('准备：临时用户 1/2 已创建', uid1 is not None and uid2 is not None,
          (uid1, uid2))
    if uid1 is None or uid2 is None:
        return None

    with app.app_context():
        trip_cnt0 = Trip.query.count()
    # 未登录
    r = guest.post('/plan/save', data={'days': '1', 'origin': 'gov'})
    loc = r.headers.get('Location', '')
    check('C8 游客 POST /plan/save → 302 登录页（带 next=/plan/）',
          r.status_code == 302 and '/auth/login' in loc and 'next=' in loc,
          (r.status_code, loc))
    with app.app_context():
        check('C8 游客保存未落库', Trip.query.count() == trip_cnt0)
    r = guest.get('/plan/trips')
    loc = r.headers.get('Location', '')
    check('C10 游客 GET /plan/trips → 302 登录页（带 next）',
          r.status_code == 302 and '/auth/login' in loc and 'next=' in loc,
          (r.status_code, loc))
    r = guest.get('/plan/1')
    loc = r.headers.get('Location', '')
    check('C10 游客 GET /plan/1 → 302 登录页（带 next）',
          r.status_code == 302 and '/auth/login' in loc and 'next=' in loc,
          (r.status_code, loc))
    r = guest.post('/plan/1/delete')
    check('C10 游客 POST /plan/1/delete → 302 登录页',
          r.status_code == 302 and '/auth/login' in r.headers.get('Location', ''),
          r.status_code)

    # 登录后跳回 next
    c_next = app.test_client()
    r = c_next.get('/plan/trips')
    loc = r.headers.get('Location', '')
    nxt = parse_qs(urlsplit(loc).query).get('next', [''])[0]
    r = c_next.post('/auth/login', data={'username': USER1, 'password': PWD,
                                         'next': nxt})
    check('C10 登录后跳回 next（/plan/trips）',
          r.status_code == 302 and r.headers.get('Location', '').rstrip('/').endswith('/plan/trips'),
          (r.status_code, r.headers.get('Location'), nxt))

    # 登录后保存（global 2 天）
    r = user1.post('/plan/save', data={
        'title': 'QA 两日行程 ' + TAG, 'origin': 'gov', 'days': '2',
        'start': '09:00', 'end': '18:00', 'pace': 'normal', 'mode': 'driving',
        'scope': 'global', 'prefer': '0'})
    loc = r.headers.get('Location', '')
    m = re.search(r'/plan/(\d+)$', loc)
    trip1 = int(m.group(1)) if m else None
    check('C8 登录保存 302 到详情 /plan/<id>',
          r.status_code == 302 and trip1 is not None, (r.status_code, loc))
    if trip1 is None:
        return None
    CLEAN['trip_ids'].add(trip1)

    row = trip_row(trip1)
    plan = plan_of(trip1)
    check('C8 DB trip 行字段正确（user/title/days/pace/mode/scope/plan_json 非空）',
          row is not None and row['user_id'] == uid1
          and row['title'] == 'QA 两日行程 ' + TAG and row['days'] == 2
          and row['origin_key'] == 'gov' and row['start_time'] == '09:00'
          and row['end_time'] == '18:00' and row['pace'] == 'normal'
          and row['mode'] == 'driving' and row['scope'] == 'global'
          and bool(row['plan_json']), row and row['title'])
    check('C8 plan_json 可解析且含 config/days/summary/warnings/suggestions/unplanned',
          isinstance(plan, dict)
          and all(k in plan for k in ('config', 'days', 'summary', 'warnings',
                                      'suggestions', 'unplanned')))
    check('C8 plan_json 天数 = 2 且 summary 与 stops 一致',
          isinstance(plan, dict) and len(plan.get('days') or []) == 2
          and (plan.get('summary') or {}).get('stops') == len(plan_stop_ids(plan)),
          plan.get('summary') if isinstance(plan, dict) else None)
    items1 = trip_items(trip1)
    sids1 = set(plan_stop_ids(plan))
    check('C11 scope=global 保存时排入站点写入 trip_item（status=scheduled）',
          sids1 and sids1 <= set(items1)
          and all(items1.get(s) == 'scheduled' for s in sids1),
          (sorted(sids1), items1))

    # 详情页（owner）
    r = user1.get('/plan/%d' % trip1)
    h = r.get_data(as_text=True)
    check('C14 owner 打开详情 200 且含标题/Day 1/Day 2',
          r.status_code == 200 and ('QA 两日行程 ' + TAG) in h
          and 'Day 1' in h and 'Day 2' in h, r.status_code)
    check('C14 详情页含重新规划/分享/海报/删除入口与候选库',
          '重新规划' in h and '分享' in h and '海报' in h
          and '删除' in h and '候选' in h)
    check('C13 删除带 confirm 确认', 'confirm(' in h)
    check('C14 详情页含站点详情链接', '/browse/site/' in h)

    # 默认标题（candidate 1 天）
    r = user1.post('/plan/save', data={
        'origin': 'gov', 'days': '1', 'start': '09:00', 'end': '18:00',
        'pace': 'normal', 'mode': 'driving', 'scope': 'candidate',
        'sites': '10,1'})
    loc = r.headers.get('Location', '')
    m = re.search(r'/plan/(\d+)$', loc)
    trip2 = int(m.group(1)) if m else None
    check('C8 候选模式保存 302 到详情', r.status_code == 302 and trip2 is not None,
          (r.status_code, loc))
    if trip2 is not None:
        CLEAN['trip_ids'].add(trip2)
        row2 = trip_row(trip2)
        check('C8 未填标题时默认「保定红色足迹 · 1日计划」',
              row2 is not None and row2['title'] == '保定红色足迹 · 1日计划',
              row2 and row2['title'])
        items2 = trip_items(trip2)
        check('C11 候选模式 trip_item 记录候选 10/1',
              10 in items2 and 1 in items2, items2)
        p2 = plan_of(trip2)
        check('C11 候选模式计划站点只来自候选库 {10,1}',
              p2 is not None and set(plan_stop_ids(p2)) <= {10, 1}
              and len(plan_stop_ids(p2)) >= 1, plan_stop_ids(p2))

    # 我的行程
    r = user1.get('/plan/trips')
    h = r.get_data(as_text=True)
    check('C9 我的行程 200 列出本人两条行程',
          r.status_code == 200 and ('QA 两日行程 ' + TAG) in h
          and '保定红色足迹 · 1日计划' in h, r.status_code)
    check('C9 我的行程含 /plan/<id> 链接与删除入口',
          ('/plan/%d' % trip1) in h and '/delete' in h)

    # 越权（user2 对 user1 的行程）
    with app.app_context():
        items_before = TripItem.query.filter_by(trip_id=trip1).count()
    checks_403 = [
        ('GET 详情', user2.get('/plan/%d' % trip1)),
        ('replan', user2.post('/plan/%d/plan' % trip1, data={'pace': 'packed'})),
        ('add_item', user2.post('/plan/%d/items' % trip1, data={'site_id': '2'})),
        ('remove_item', user2.post('/plan/%d/items/10/remove' % trip1)),
        ('share', user2.post('/plan/%d/share' % trip1, data={'enable': '1'})),
        ('delete', user2.post('/plan/%d/delete' % trip1)),
    ]
    bad = [(n, rr.status_code) for n, rr in checks_403 if rr.status_code != 403]
    check('C10 非 owner 访问详情/replan/add_item/remove_item/share/delete 均 403',
          not bad, bad)
    row_after = trip_row(trip1)
    with app.app_context():
        items_after = TripItem.query.filter_by(trip_id=trip1).count()
    check('C10 越权请求未改动数据（标题/分享/候选数不变）',
          row_after is not None and row_after['share_token'] is None
          and row_after['pace'] == 'normal' and items_after == items_before,
          (row_after and row_after['share_token'], items_after, items_before))

    # 不存在 id → 404
    checks_404 = [
        ('GET 详情', user1.get('/plan/999999')),
        ('replan', user1.post('/plan/999999/plan', data={'pace': 'packed'})),
        ('add_item', user1.post('/plan/999999/items', data={'site_id': '2'})),
        ('remove_item', user1.post('/plan/999999/items/10/remove')),
        ('share', user1.post('/plan/999999/share', data={'enable': '1'})),
        ('delete', user1.post('/plan/999999/delete')),
    ]
    bad404 = [(n, rr.status_code) for n, rr in checks_404 if rr.status_code != 404]
    check('C10 不存在 id 的详情/replan/items/share/delete 均 404', not bad404, bad404)

    # CSRF：跨站 Origin 的写请求被拒
    with app.app_context():
        cnt0 = Trip.query.count()
    r = user1.post('/plan/save', data={'days': '1', 'origin': 'gov'},
                   headers={'Origin': 'https://evil.example'})
    check('C17 跨站 Origin 的 POST /plan/save 被拒（403）且未落库',
          r.status_code == 403, r.status_code)
    with app.app_context():
        check('C17 跨站保存未新增行程', Trip.query.count() == cnt0)
    r = user1.post('/plan/%d/delete' % trip1,
                   headers={'Origin': 'https://evil.example'})
    check('C17 跨站 Origin 的 POST /plan/<id>/delete 被拒（403）且行程仍在',
          r.status_code == 403 and trip_row(trip1) is not None, r.status_code)

    return trip1, trip2


# --------------------------------------------------------------------------- C11/C7 候选管理 + 重排
def group_replan(user1, trip2):
    if trip2 is None:
        return
    # 添加候选 site 2
    r = user1.post('/plan/%d/items' % trip2, data={'site_id': '2'})
    check('C11 添加候选 site 2 → 302 回详情',
          r.status_code == 302 and r.headers.get('Location', '').endswith('/plan/%d' % trip2),
          (r.status_code, r.headers.get('Location')))
    items = trip_items(trip2)
    check('C11 添加后 trip_item 含 site 2（candidate/scheduled）',
          items.get(2) in ('candidate', 'scheduled'), items)

    # 移除候选 10 → removed
    r = user1.post('/plan/%d/items/10/remove' % trip2)
    check('C11 移除候选 10 → 302 回详情',
          r.status_code == 302 and r.headers.get('Location', '').endswith('/plan/%d' % trip2),
          r.status_code)
    items = trip_items(trip2)
    check('C11 移除候选后 status=removed', items.get(10) == 'removed', items.get(10))
    r = user1.get('/plan/%d' % trip2)
    h = r.get_data(as_text=True)
    check('C11 移除后详情页仍 200 且不再把 site 10 列为候选',
          r.status_code == 200 and '冉庄地道战遗址' not in h, r.status_code)

    # 再次添加 10 → 恢复 candidate
    r = user1.post('/plan/%d/items' % trip2, data={'site_id': '10'})
    items = trip_items(trip2)
    check('C11 再次添加 site 10 恢复为 candidate/scheduled（非 removed）',
          r.status_code == 302 and items.get(10) in ('candidate', 'scheduled'),
          items.get(10))

    # 非法 site_id 不崩
    r = user1.post('/plan/%d/items' % trip2, data={'site_id': '999999'})
    check('C11 添加不存在 site_id 不崩溃（302/404）',
          r.status_code in (302, 404) and 999999 not in trip_items(trip2),
          r.status_code)

    # replan：只更新表单出现的字段，保留未出现字段
    before = trip_row(trip2)
    p_before = plan_of(trip2)
    r = user1.post('/plan/%d/plan' % trip2, data={
        'pace': 'relaxed', 'days': '1', 'start': '10:00', 'end': '17:00'})
    check('C11 replan → 302 回详情',
          r.status_code == 302 and r.headers.get('Location', '').endswith('/plan/%d' % trip2),
          (r.status_code, r.headers.get('Location')))
    after = trip_row(trip2)
    p_after = plan_of(trip2)
    check('C11 replan 更新 pace/start/end 且保留未提交字段（origin/mode/title）',
          after is not None and after['pace'] == 'relaxed'
          and after['start_time'] == '10:00' and after['end_time'] == '17:00'
          and after['origin_key'] == before['origin_key']
          and after['mode'] == before['mode'] and after['title'] == before['title'],
          after and (after['pace'], after['start_time'], after['end_time'], after['origin_key']))
    check('C11 replan 后 plan_json 配置同步（轻松/10:00–17:00）且计划已重排',
          isinstance(p_after, dict)
          and (p_after.get('config') or {}).get('pace') == 'relaxed'
          and (p_after.get('config') or {}).get('start_time') == '10:00'
          and (p_after.get('config') or {}).get('end_time') == '17:00'
          and p_after != p_before,
          (p_after or {}).get('config'))
    items = trip_items(trip2)
    stops_after = set(plan_stop_ids(p_after))
    check('C11 replan 后 trip_item status 与计划同步（排入站点为 scheduled）',
          len(stops_after) >= 1 and stops_after <= {10, 1, 2}
          and all(items.get(s) == 'scheduled' for s in stops_after)
          and all(v != 'scheduled' for k, v in items.items() if k not in stops_after),
          (sorted(stops_after), items))

    # extra_site_id：补位建议一键加入并重排（新建候选行程：10,1 + extra 2）
    r = user1.post('/plan/save', data={
        'origin': 'gov', 'days': '1', 'start': '09:00', 'end': '18:00',
        'pace': 'normal', 'mode': 'driving', 'scope': 'candidate',
        'sites': '10,1'})
    loc = r.headers.get('Location', '')
    m = re.search(r'/plan/(\d+)$', loc)
    trip3 = int(m.group(1)) if m else None
    check('C7 新建候选行程（sites=10,1）', r.status_code == 302 and trip3 is not None,
          (r.status_code, loc))
    if trip3 is None:
        return
    CLEAN['trip_ids'].add(trip3)
    r = user1.post('/plan/%d/plan' % trip3, data={'extra_site_id': '2'})
    check('C7 replan extra_site_id=2 → 302 回详情',
          r.status_code == 302 and r.headers.get('Location', '').endswith('/plan/%d' % trip3),
          (r.status_code, r.headers.get('Location')))
    items3 = trip_items(trip3)
    p3 = plan_of(trip3)
    stops3 = set(plan_stop_ids(p3))
    check('C7 extra_site_id 加入候选库（trip_item 含 2）', 2 in items3, items3)
    check('C7 加入后重排成功：site 2 进入计划（候选 10,1,2 全部排入）',
          stops3 == {10, 1, 2}, sorted(stops3))


# --------------------------------------------------------------------------- C12/C13 分享与删除
def group_share_and_delete(guest, user1, trip2):
    if trip2 is None:
        return
    # 生成分享
    r = user1.post('/plan/%d/share' % trip2, data={'enable': '1'})
    check('C12 生成分享链接 → 302 回详情',
          r.status_code == 302 and r.headers.get('Location', '').endswith('/plan/%d' % trip2),
          (r.status_code, r.headers.get('Location')))
    row = trip_row(trip2)
    token = row and row['share_token']
    check('C12 DB share_token 非空且 ≤32 字符',
          bool(token) and len(token) <= 32, token)
    r = user1.get('/plan/%d' % trip2)
    h = r.get_data(as_text=True)
    check('C12 详情页显示分享链接 /plan/share/<token>',
          token and ('/plan/share/%s' % token) in h, token)

    if token:
        # 游客访问分享页
        r = guest.get('/plan/share/%s' % token)
        hs = r.get_data(as_text=True)
        check('C12 游客访问分享页 200', r.status_code == 200, r.status_code)
        check('C12 分享页含「来自 XXX 的参观计划」与所有者用户名',
              '来自' in hs and USER1 in hs and '参观计划' in hs)
        check('C12 分享页只读（无重新规划/删除/编辑表单）',
              '重新规划' not in hs and '删除行程' not in hs
              and '/delete' not in hs and 'name="title"' not in hs)
        check('C12 分享页含 CTA「我也要规划」→ /plan/',
              '我也要规划' in hs and '/plan/' in hs)
        check('C12 分享页含时间线（Day 1）与 meta robots noindex',
              'Day 1' in hs and 'noindex' in hs)
        # 登录用户也可访问
        r = user1.get('/plan/share/%s' % token)
        check('C12 登录用户访问分享页 200', r.status_code == 200, r.status_code)

    # 无效 token → 404
    r = guest.get('/plan/share/not-a-real-token-%s' % TAG)
    check('C12 无效分享 token → 404', r.status_code == 404, r.status_code)

    # 取消分享 → 旧链接 404
    r = user1.post('/plan/%d/share' % trip2, data={})
    row = trip_row(trip2)
    check('C12 取消分享（无 enable）→ share_token 清空',
          r.status_code == 302 and row is not None and row['share_token'] is None,
          row and row['share_token'])
    if token:
        r = guest.get('/plan/share/%s' % token)
        check('C12 取消分享后原链接 404', r.status_code == 404, r.status_code)

    # 删除行程（级联 trip_item）
    with app.app_context():
        item_cnt = TripItem.query.filter_by(trip_id=trip2).count()
    r = user1.post('/plan/%d/delete' % trip2)
    check('C13 删除行程 → 302 到 /plan/trips',
          r.status_code == 302 and r.headers.get('Location', '').rstrip('/').endswith('/plan/trips'),
          (r.status_code, r.headers.get('Location')))
    check('C13 删除后 trip 行不存在', trip_row(trip2) is None)
    with app.app_context():
        check('C13 删除后 trip_item 级联清空（原 %d 条）' % item_cnt,
              TripItem.query.filter_by(trip_id=trip2).count() == 0)
    r = user1.get('/plan/%d' % trip2)
    check('C13 删除后访问详情 404', r.status_code == 404, r.status_code)
    if token:
        r = guest.get('/plan/share/%s' % token)
        check('C13 删除后分享链接 404', r.status_code == 404, r.status_code)


# --------------------------------------------------------------------------- 演示数据
def group_demo():
    with app.app_context():
        tu = AppUser.query.filter_by(username='testuser').first()
        ad = AppUser.query.filter_by(username='admin').first()
        tu_trips = Trip.query.filter_by(user_id=tu.id).all() if tu else []
        ad_trips = Trip.query.filter_by(user_id=ad.id).all() if ad else []
    check('C9 演示数据：testuser 有 1 条 2 天行程', 
          any(t.days == 2 for t in tu_trips), [(t.trip_id, t.days) for t in tu_trips])
    check('C9 演示数据：admin 有 1 条 1 天行程',
          any(t.days == 1 for t in ad_trips), [(t.trip_id, t.days) for t in ad_trips])
    tu2 = next((t for t in tu_trips if t.days == 2), None)
    if tu2 is not None:
        try:
            pj = json.loads(tu2.plan_json or '')
        except ValueError:
            pj = None
        check('C9 演示行程 plan_json 真实可解析且 days 数与设置一致',
              isinstance(pj, dict) and len(pj.get('days') or []) == 2
              and bool(plan_stop_ids(pj)),
              len(pj.get('days') or []) if isinstance(pj, dict) else None)


# --------------------------------------------------------------------------- 主流程
def run_tests():
    guest = app.test_client()
    user1 = app.test_client()
    user2 = app.test_client()

    r = register(user1, USER1)
    check('准备：注册临时用户 %s（302）' % USER1, r.status_code == 302, r.status_code)
    if r.status_code != 302 or not uid_of(USER1):
        check('准备：临时用户 1 注册失败，跳过后续用例', False)
        return
    r = register(user2, USER2)
    check('准备：注册临时用户 %s（302）' % USER2, r.status_code == 302, r.status_code)
    if r.status_code != 302 or not uid_of(USER2):
        check('准备：临时用户 2 注册失败，跳过后续用例', False)
        return

    group_workbench(guest)
    group_preview(guest)
    res = group_save_and_perm(guest, user1, user2)
    trip1, trip2 = res if res else (None, None)
    if trip2 is not None:
        group_replan(user1, trip2)
        group_share_and_delete(guest, user1, trip2)
    group_demo()


def main():
    print('=' * 70)
    print('第 5 轮参观计划（/plan/）验收测试')
    print('=' * 70)
    before = snapshot()
    try:
        run_tests()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check('EXC 测试执行异常：%s' % e, False)
    finally:
        cleanup()
    after = snapshot()
    check('C17 跑后全表计数与跑前完全一致（含 trip/trip_item，无残留）',
          before == after,
          {k: (before.get(k), after.get(k)) for k in before if before.get(k) != after.get(k)})

    passed = sum(1 for _, s in RESULTS if s == 'PASS')
    failed = len(RESULTS) - passed
    print('-' * 70)
    print('PASS %d / FAIL %d' % (passed, failed))
    if failed:
        print('失败清单：')
        for n, s in RESULTS:
            if s == 'FAIL':
                print('  - %s' % n)
    print('数据库：跑前 %s；跑后 %s' % (before, after))
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
