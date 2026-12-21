# -*- coding: utf-8 -*-
"""第二轮迭代回归测试（可重复运行，写库操作自带清理）。

对应 Lead 第二轮迭代验收项 ①~⑩：
    ① /browse/ 搜索范围扩大 + <mark> 高亮 + XSS 转义 + 空状态
    ② 未登录打卡 → 302 登录并回跳，登录后表单预选 site_id
    ③ 同 user+site+date 重复打卡 → 不新增行、更新 note、flash「已更新」
    ④ /admin/photos/ 尾斜杠；GET /auth/logout 405 友好错误页
    ⑤ /map/markers visited / precise / q 过滤（未登录 visited 空集）
    ⑥ /route/timeline.json year / q 过滤
    ⑦ /map/?county= 初始筛选；/map/plan → 302 /plan/ 保留 site_id；/plan/?site_id= 带入必去
    ⑧ 硬编码脱钩：base/index/route 模板无写死 106/19/7/66，页面数字仍正确
    ⑨ 答题闯关已下线：/quiz/ 404、导航无答题闯关、无 quiz 蓝图、quiz 目录/题库已删
    ⑩ 新增页面 viewport 与 CSS 窄屏静态检查（390 宽度无固定超宽，含 trip/scroll/atlas）

第 4 轮补测（R2-BUG-01 / R2-GAP-01~03 / R2-MINOR-04/06，HTTP 侧）：
    ⑪ /browse/ 搜索「相关纪念馆」区块（含未关联馆 museum/7）；
       /route/timeline 每条事件「所属线路」标签（href=/route/<key>）；
       timeline.json 每条带 lines（无 line_links）；登录页演示账号框；首页页脚演示账号；
       /plan/ 费用说明与「查看主题线路 / 查看历史时间线」延伸链接（第 5 轮迁移到 /plan/）。
       （浏览器侧交互细节由 PM 复验，不在本脚本断言范围。）

运行：
    D:\\redmap\\.venv\\Scripts\\python.exe D:\\redmap\\tests\\test_iteration2.py
    （也可用 tests/run_all.py 统一跑）

写库与清理：
    - 注册临时用户 acc_i2_<tag>（强密码、注入验证码摘要走生产校验）；
    - 重复打卡 1 条记录，finally 中删除该用户全部打卡（含上传文件）与用户；
    - 结束时对比跑前/跑后全表计数，应完全一致。
"""
import importlib.util
import json
import os
import re
import sys
import time
import traceback
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import or_

from app import create_app
from auth.captcha import _digest
from common.stats import get_counts
from extensions import db
from models import (AppUser, Checkin, Designation, Museum, Photo, Site,
                    SiteCoord, SiteIntro, Source)

BASE = os.environ.get('REDMAP_BASE', 'http://127.0.0.1:5000').rstrip('/')
PWD = 'Kp7!mQ2#vR'          # 合规强密码：≥8 位、含字母数字符号、无连续序列、不含用户名
CAPTCHA = 'ABCD'
TAG = uuid.uuid4().hex[:6]
USERNAME = 'acc_i2_' + TAG
TODAY = date.today()

app = create_app()
app.config.update(TESTING=True)
STATIC = Path(app.static_folder)
RESULTS = []                # [(group, name, state)]
CLEAN = {'username': USERNAME, 'checkin_ids': set(), 'files': set()}


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LINES = _load_module('route_lines', ROOT / 'route' / 'lines.py').LINES
with open(ROOT / 'db' / 'timeline.json', encoding='utf-8') as _f:
    TIMELINE_EVENTS = json.load(_f)['events']


# --------------------------------------------------------------------------- 工具
def check(group, name, cond, detail=''):
    state = 'PASS' if cond else 'FAIL'
    RESULTS.append((group, name, state))
    line = '  [%s] 迭代%s %s' % (state, group, name)
    if detail != '':
        line += '  -> %s' % (detail,)
    print(line)
    return bool(cond)


def make_captcha(client, code=CAPTCHA):
    """按生产逻辑注入验证码摘要，绕开读图识别，但完整走 verify() 校验。"""
    with client.session_transaction() as sess:
        sess['captcha_hash'] = _digest(code)
        sess['captcha_at'] = int(time.time())


def register(client, username, password=PWD):
    make_captcha(client, CAPTCHA)
    return client.post('/auth/register', data={
        'username': username, 'password': password,
        'password2': password, 'captcha': CAPTCHA,
    }, follow_redirects=False)


def _rm_static(rel):
    """只删 static/uploads 下的文件。"""
    if not rel:
        return
    p = (STATIC / rel).resolve()
    root = (STATIC / 'uploads').resolve()
    try:
        if str(p).startswith(str(root)) and p.is_file():
            p.unlink()
    except OSError:
        pass


def snapshot():
    with app.app_context():
        return {m.__tablename__: db.session.query(m).count()
                for m in (Site, Source, Photo, Checkin, AppUser, Museum,
                          SiteCoord, SiteIntro, Designation)}


def cleanup():
    """删除本轮注册的临时用户及其打卡与上传文件。"""
    with app.app_context():
        u = AppUser.query.filter_by(username=CLEAN['username']).first()
        rows, seen = [], set()
        if u is not None:
            rows += Checkin.query.filter_by(user_id=u.id).all()
        if CLEAN['checkin_ids']:
            rows += Checkin.query.filter(Checkin.id.in_(list(CLEAN['checkin_ids']))).all()
        for c in rows:
            if c.id in seen:
                continue
            seen.add(c.id)
            _rm_static(c.photo_path)
            db.session.delete(c)
        db.session.flush()
        if u is not None:
            db.session.delete(u)
        db.session.commit()
    for rel in list(CLEAN['files']):
        _rm_static(rel)


def db_uid():
    with app.app_context():
        u = AppUser.query.filter_by(username=USERNAME).first()
        return u.id if u else None


def strip_tags(s):
    return re.sub(r'<[^>]+>', '', s)


def extract_names(h):
    return [strip_tags(x).strip() for x in re.findall(
        r'<div class="relic__name">(.*?)(?:<span class="tag|</div>)', h, re.S)]


def tl_match(e, kw):
    kw = kw.lower()
    fields = ('title', 'summary', 'date_text', 'county', 'source_note')
    if any(kw in str(e.get(f, '')).lower() for f in fields):
        return True
    return any(kw in str(n).lower() for n in (e.get('site_names') or []))


def tl_year(e, year):
    return (str(e.get('date', '')).startswith(year)
            or str(e.get('date_text', '')).startswith(year))


def map_initial(h):
    m = re.search(r'initial:\s*(\{.*?\})\s*\n\s*\};', h, re.S)
    return json.loads(m.group(1)) if m else {}


# --------------------------------------------------------------------------- ① 搜索
def group_01(guest):
    r = guest.get('/browse/', query_string={'q': '狼牙山'})
    h = r.get_data(as_text=True)
    names = extract_names(h)
    cards = h.split('<div class="relic__no">')[1:]
    check(1, '/browse/?q=狼牙山 200 且命中「五勇士跳崖处」',
          r.status_code == 200 and '五勇士跳崖处' in names, names)
    check(1, '搜索结果有关键词高亮 <mark>狼牙山</mark>', '<mark>狼牙山</mark>' in h)
    check(1, '每条结果卡片都确实包含关键词「狼牙山」',
          bool(cards) and all('狼牙山' in strip_tags(c) for c in cards),
          len(cards))

    r = guest.get('/browse/', query_string={'q': '狼牙山五勇士陈列馆'})
    h2 = r.get_data(as_text=True)
    check(1, 'q=狼牙山五勇士陈列馆 经简介命中五勇士跳崖处并高亮',
          r.status_code == 200 and '五勇士跳崖处' in extract_names(h2)
          and '<mark>狼牙山五勇士陈列馆</mark>' in h2)
    r = guest.get('/browse/museum/7')
    check(1, '未关联馆「易县狼牙山五勇士陈列馆」详情页 200 且含馆名',
          r.status_code == 200 and '易县狼牙山五勇士陈列馆' in r.get_data(as_text=True),
          r.status_code)

    payload = '<script>alert(1)</script>'
    r = guest.get('/browse/', query_string={'q': payload})
    h3 = r.get_data(as_text=True)
    check(1, 'q=<script> 原始标签不出现（已转义）',
          r.status_code == 200 and payload not in h3)
    check(1, 'q=<script> 以 &lt;script&gt; 转义形式回填',
          '&lt;script&gt;alert(1)&lt;/script&gt;' in h3)
    check(1, 'XSS 关键词无结果时显示空状态',
          '没有找到匹配的文物' in h3 and '清空全部条件' in h3
          and 'relic__no' not in h3)

    r = guest.get('/browse/', query_string={'q': 'zzz不存在zzz'})
    h4 = r.get_data(as_text=True)
    check(1, '无结果 200 + 空状态文案 + 无卡片',
          r.status_code == 200 and '没有找到匹配的文物' in h4
          and 'zzz不存在zzz' in h4 and 'relic__no' not in h4)


# --------------------------------------------------------------------------- ② 登录回跳
def group_02(login_client):
    r = login_client.get('/footprint/checkin?site_id=10')
    loc = r.headers.get('Location', '')
    check(2, '未登录访问打卡页 302 到登录页并带 next',
          r.status_code == 302 and loc.startswith('/auth/login?next=')
          and 'site_id%3D10' in loc, loc)
    r = login_client.get(loc)
    h = r.get_data(as_text=True)
    check(2, '登录页 200 且隐藏域回填 next',
          r.status_code == 200 and 'name="next"' in h
          and '/footprint/checkin?site_id=10' in h)
    r = login_client.post('/auth/login', data={
        'username': USERNAME, 'password': PWD,
        'next': '/footprint/checkin?site_id=10',
    }, follow_redirects=True)
    h = r.get_data(as_text=True)
    check(2, '登录后回到打卡页 200 且表单预选 site_id=10',
          r.status_code == 200 and '<option value="10" selected>' in h
          and '冉庄地道战遗址' in h and '记一次走访' in h, r.status_code)


# --------------------------------------------------------------------------- ③ 重复打卡
def group_03(login_client):
    uid = db_uid()
    with app.app_context():
        c0 = Checkin.query.filter_by(user_id=uid, site_id=10, visit_date=TODAY).count()
    r1 = login_client.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': TODAY.isoformat(), 'note': '迭代测试首次感想',
    }, follow_redirects=False)
    with app.app_context():
        rows = Checkin.query.filter_by(user_id=uid, site_id=10, visit_date=TODAY).all()
        first_id = rows[0].id if rows else None
    check(3, '首次打卡成功 302 到足迹页',
          r1.status_code == 302 and r1.headers.get('Location', '').endswith('/footprint/'),
          r1.status_code)
    r2 = login_client.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': TODAY.isoformat(), 'note': '迭代测试更新后的感想',
    }, follow_redirects=True)
    h2 = r2.get_data(as_text=True)
    with app.app_context():
        rows2 = Checkin.query.filter_by(user_id=uid, site_id=10, visit_date=TODAY).all()
        note2 = rows2[0].note if rows2 else None
        id2 = rows2[0].id if rows2 else None
    check(3, '同日同处重复打卡不新增行（仍 1 条且 id 不变）',
          c0 == 0 and len(rows2) == 1 and id2 == first_id,
          'before=%s after=%s id=%s/%s' % (c0, len(rows2), first_id, id2))
    check(3, '重复打卡更新 note 为新内容',
          note2 == '迭代测试更新后的感想', note2)
    check(3, '重复打卡 flash 含「已更新」提示',
          '已更新' in h2 and '已更新同日打卡' in h2)


# --------------------------------------------------------------------------- ④ 尾斜杠 / 405
def group_04(guest, admin):
    r = guest.get('/admin/photos/')
    loc = r.headers.get('Location', '')
    check(4, '未登录 /admin/photos/ 302 到登录页（尾斜杠不 404）',
          r.status_code == 302 and loc.startswith('/auth/login?next=')
          and '/admin/photos/' in loc, loc)
    r = admin.get('/admin/photos/')
    h = r.get_data(as_text=True)
    check(4, '管理员访问 /admin/photos/ 200', r.status_code == 200 and '照片' in h,
          r.status_code)
    r = admin.get('/admin/photos')
    check(4, '管理员访问 /admin/photos 200', r.status_code == 200, r.status_code)

    r = guest.get('/auth/logout')
    h = r.get_data(as_text=True)
    check(4, 'GET /auth/logout 返回 405', r.status_code == 405, r.status_code)
    check(4, '405 页面为友好错误页',
          '这个操作的方式不对' in h and '请求方式不支持' in h and '返回上一页' in h)
    r = admin.get('/auth/logout')
    check(4, '已登录 GET /auth/logout 仍 405 且不退出登录',
          r.status_code == 405 and admin.get('/admin/').status_code == 200)
    r = admin.post('/auth/logout', follow_redirects=False)
    check(4, 'POST /auth/logout 302 且退出后 /admin/ 回到登录',
          r.status_code == 302 and admin.get('/admin/').status_code == 302,
          r.status_code)
    r = admin.post('/auth/login', data={'username': 'admin', 'password': 'admin123'})
    check(4, 'POST 重新登录管理员成功', r.status_code == 302 and admin.get('/admin/').status_code == 200)


# --------------------------------------------------------------------------- ⑤ 地图过滤
def group_05(guest, user):
    uid = db_uid()
    with app.app_context():
        visited_ids = {r[0] for r in db.session.query(Checkin.site_id)
                       .filter(Checkin.user_id == uid).distinct()}
        coord_rows = db.session.query(SiteCoord.site_id, SiteCoord.match_level).all()
        coord_ids = {sid for sid, _ in coord_rows}
        precise_ids = {sid for sid, lv in coord_rows if lv in ('exact', 'fuzzy')}
        pat = '%冉庄%'
        q_ids = {s.id for s, c in db.session.query(Site, SiteCoord)
                 .join(SiteCoord, SiteCoord.site_id == Site.id)
                 .filter(or_(Site.name.like(pat), Site.county.like(pat),
                             Site.category.like(pat), SiteCoord.poi_address.like(pat))).all()}
    check(5, '前置：临时用户已打卡 1 处且有坐标',
          visited_ids == {10} and 10 in coord_ids, visited_ids)

    r = user.get('/map/markers?visited=1')
    d = r.get_json()['data']
    items = d['items']
    check(5, '登录态 visited=1 只返回当前用户去过的文物',
          r.status_code == 200 and {x['id'] for x in items} == (visited_ids & coord_ids)
          and d['total'] == len(items) and all(x['visited'] for x in items),
          [x['id'] for x in items])
    r = user.get('/map/markers?visited=1&precise=1')
    items = r.get_json()['data']['items']
    check(5, 'visited=1&precise=1 只保留 exact/fuzzy 坐标',
          {x['id'] for x in items} == (visited_ids & precise_ids)
          and all(x['precise'] for x in items), [x['id'] for x in items])
    r = user.get('/map/markers', query_string={'visited': 1, 'precise': 1, 'q': '冉庄'})
    d = r.get_json()['data']
    items = d['items']
    exp = visited_ids & precise_ids & q_ids
    check(5, 'visited=1&precise=1&q=冉庄 三条件同时生效（含 site 10）',
          {x['id'] for x in items} == exp and 10 in exp
          and all(x['visited'] and x['precise'] for x in items),
          [x['id'] for x in items])
    r = guest.get('/map/markers?visited=1&precise=1&q=冉庄')
    d = r.get_json()['data']
    check(5, '未登录 visited=1 返回空集',
          r.status_code == 200 and d['items'] == [] and d['total'] == 0, d['total'])
    r = guest.get('/map/markers?visited=1')
    check(5, '未登录 visited=1（无关键词）也返回空集',
          r.get_json()['data']['total'] == 0)
    r = user.get('/map/markers')
    d = r.get_json()['data']
    items = d['items']
    check(5, '全量标记数等于库内有坐标文物数',
          d['total'] == len(coord_ids) == len(items), (d['total'], len(coord_ids)))
    check(5, '全量标记中 visited 标记与用户打卡一致',
          {x['id'] for x in items if x['visited']} == (visited_ids & coord_ids))
    check(5, '标记字段齐全（名称/级别/县区/类别/经纬度/详情链接）',
          all(all(k in x for k in ('name', 'level', 'county', 'category', 'lat',
                                   'lng', 'url', 'visited', 'precise', 'address'))
              for x in items[:5]))
    check(5, '带登录态的标记响应 Cache-Control 为 private',
          'private' in (r.headers.get('Cache-Control') or ''),
          r.headers.get('Cache-Control'))


# --------------------------------------------------------------------------- ⑥ 时间线
def group_06(guest):
    exp1939 = [e for e in TIMELINE_EVENTS if tl_year(e, '1939')]
    exp_hhl = [e for e in TIMELINE_EVENTS if tl_match(e, '黄土岭')]
    r = guest.get('/route/timeline.json?year=1939')
    d = r.get_json()['data']
    check(6, 'year=1939 返回 4 条（与 timeline.json 一致）',
          r.status_code == 200 and d['total'] == len(exp1939) == 4
          and len(d['items']) == 4, (d['total'], len(exp1939)))
    check(6, 'year=1939 每条都属于 1939 年且事件集合一致',
          all(tl_year(e, '1939') for e in d['items'])
          and {e['title'] for e in d['items']} == {e['title'] for e in exp1939})
    r = guest.get('/route/timeline.json', query_string={'q': '黄土岭'})
    d = r.get_json()['data']
    check(6, 'q=黄土岭 过滤返回 3 条且每条命中',
          r.status_code == 200 and d['total'] == len(exp_hhl) == 3
          and all(tl_match(e, '黄土岭') for e in d['items']),
          [e['title'] for e in d['items']])
    r = guest.get('/route/timeline.json', query_string={'year': '1939', 'q': '黄土岭'})
    d = r.get_json()['data']
    exp_both = [e for e in exp1939 if tl_match(e, '黄土岭')]
    check(6, 'year=1939&q=黄土岭 组合过滤一致',
          d['total'] == len(exp_both) and d['total'] == 3
          and all(tl_year(e, '1939') and tl_match(e, '黄土岭') for e in d['items']),
          d['total'])
    r = guest.get('/route/timeline.json', query_string={'q': '不存在xyz'})
    d = r.get_json()['data']
    check(6, '无匹配返回空数组且 total=0',
          r.status_code == 200 and d['items'] == [] and d['total'] == 0)
    check(6, 'timeline.json 带缓存头 public, max-age=300',
          'public' in (r.headers.get('Cache-Control') or '')
          and 'max-age=300' in (r.headers.get('Cache-Control') or ''),
          r.headers.get('Cache-Control'))


# --------------------------------------------------------------------------- ⑦ 地图/计划初始筛选
def group_07(guest):
    r = guest.get('/map/', query_string={'county': '阜平县'})
    h = r.get_data(as_text=True)
    init = map_initial(h)
    check(7, '/map/?county=阜平县 200 且下拉选中 + MAP_CONFIG.initial',
          r.status_code == 200 and 'value="阜平县" selected' in h
          and init.get('county') == '阜平县', init.get('county'))
    r = guest.get('/map/', query_string={'county': '不存在县'})
    init2 = map_initial(r.get_data(as_text=True))
    check(7, '非法 county 参数被忽略（initial.county 为空）',
          init2.get('county') == '', init2.get('county'))
    r = guest.get('/map/', query_string={'q': '冉庄', 'precise': '1'})
    init3 = map_initial(r.get_data(as_text=True))
    check(7, '/map/?q=冉庄&precise=1 初始筛选回填',
          init3.get('q') == '冉庄' and init3.get('precise') is True, init3)

    r = guest.get('/map/plan?site_id=10')
    loc = r.headers.get('Location', '')
    check(7, '/map/plan?site_id=10 → 302 到 /plan/ 且保留 site_id',
          r.status_code == 302 and '/plan/' in loc and 'site_id=10' in loc,
          (r.status_code, loc))
    r = guest.get('/map/plan?site_id=10&days=3&pace=packed')
    loc = r.headers.get('Location', '')
    check(7, '/map/plan 其余参数丢弃（只保留 site_id）',
          r.status_code == 302 and 'site_id=10' in loc
          and 'days=' not in loc and 'pace=' not in loc, loc)
    r = guest.get('/map/plan')
    loc = r.headers.get('Location', '')
    check(7, '/map/plan 无参数 → 302 到 /plan/',
          r.status_code == 302 and loc.rstrip('/').endswith('/plan'), loc)

    r = guest.get('/plan/?site_id=10')
    h = r.get_data(as_text=True)
    check(7, '/plan/?site_id=10 200 且带入必去文物冉庄地道战遗址',
          r.status_code == 200 and '冉庄地道战遗址' in h
          and '/browse/site/10' in h, r.status_code)
    check(7, '带 site_id 自动生成计划并标记「必去」',
          'Day 1' in h and '必去' in h and '清苑区' in h)
    r = guest.get('/plan/?site_id=999999')
    h = r.get_data(as_text=True)
    check(7, '无效 site_id 被忽略（不出现 999999 且 200）',
          r.status_code == 200 and '999999' not in h, r.status_code)


# --------------------------------------------------------------------------- ⑧ 硬编码脱钩
def group_08(guest):
    base_tpl = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    index_tpl = (ROOT / 'templates' / 'index.html').read_text(encoding='utf-8')
    route_tpl = (ROOT / 'route' / 'templates' / 'route' / 'index.html').read_text(encoding='utf-8')

    def strip_noise(s):
        s = re.sub(r'<link rel="icon"[^>]*>', '', s)          # favicon data URI 内含 %E7 等
        s = re.sub(r'\{#.*?#\}', '', s, flags=re.S)
        s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
        return s

    for label, tpl in (('base', base_tpl), ('index', index_tpl), ('route/index', route_tpl)):
        s = strip_noise(tpl)
        hits = [n for n in ('106', '19', '7', '66')
                if re.search(r'(?<![\d.])%s(?![\d.])' % n, s)]
        check(8, '%s 模板无写死 106/19/7/66' % label, not hits, hits)
    check(8, '模板改用变量输出统计数字',
          '{{ site_count }}' in base_tpl and '{{ stats.sites }}' in index_tpl
          and '{{ county_count }}' in route_tpl and '{{ county_only_count }}' in route_tpl)

    with app.app_context():
        c = get_counts()
    h = guest.get('/').get_data(as_text=True)
    check(8, '首页显示数字与库一致（处/县区/类别/博物馆）',
          ('<b>%d</b> 处不可移动革命文物，散落在 <b>%d</b> 个县区'
           % (c['sites'], c['counties'])) in h
          and ('data-count="%d"' % c['sites']) in h
          and ('data-count="%d"' % c['counties']) in h
          and ('data-count="%d"' % c['categories']) in h
          and ('data-count="%d"' % c['museums']) in h,
          (c['sites'], c['counties'], c['categories'], c['museums']))
    h = guest.get('/route/').get_data(as_text=True)
    check(8, '线路页显示数字与库一致（含县区独有数/线路数）',
          ('%d 处文物散在保定 %d 个县区' % (c['sites'], c['counties'])) in h
          and ('%d 处文物里有 %d 处' % (c['sites'], c['county_only'])) in h
          and ('%d 条线路' % len(LINES)) in h,
          (c['sites'], c['counties'], c['county_only'], len(LINES)))
    check(8, '页脚统计数字与库一致',
          ('收录保定市不可移动革命文物 %d 处，覆盖 %d 个县区，分属 %d 个类别'
           % (c['sites'], c['counties'], c['categories'])) in h)


# --------------------------------------------------------------------------- ⑨ 答题闯关已下线
def group_09(guest):
    """第 5 轮：答题闯关功能整体下线（SPEC §2）。"""
    r = guest.get('/quiz/')
    check(9, '/quiz/ 已下线（404）', r.status_code == 404, r.status_code)
    r = guest.get('/quiz')
    check(9, '/quiz 也返回 404', r.status_code == 404, r.status_code)
    r = guest.get('/quiz/anything')
    check(9, '/quiz/anything 返回 404', r.status_code == 404, r.status_code)
    check(9, '应用不再注册 quiz 蓝图', 'quiz' not in app.blueprints,
          sorted(app.blueprints))
    check(9, 'quiz 目录与 db/quiz_bank.py 已删除',
          not (ROOT / 'quiz').exists() and not (ROOT / 'db' / 'quiz_bank.py').exists())
    h = guest.get('/').get_data(as_text=True)
    check(9, '首页无答题闯关入口与 /quiz/ 链接',
          '答题闯关' not in h and '/quiz/' not in h)
    base_tpl = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    check(9, 'base.html 导航无答题闯关/quiz',
          '答题闯关' not in base_tpl and 'quiz' not in base_tpl.lower())
    check(9, '导航含「参观计划」(/plan/)',
          '参观计划' in h and 'href="/plan/"' in h)
    check(9, '首页含红迹长卷(/scroll/)与薪火星图(/atlas/)入口',
          '/scroll/' in h and '/atlas/' in h
          and '红迹长卷' in h and '薪火星图' in h)


# --------------------------------------------------------------------------- ⑩ 窄屏静态检查
def group_10(guest, user, admin):
    pages = [('/', guest), ('/browse/', guest), ('/map/', guest), ('/route/', guest),
             ('/route/timeline', guest), ('/plan/', guest), ('/scroll/', guest),
             ('/atlas/', guest), ('/auth/login', guest), ('/footprint/', user),
             ('/plan/trips', user), ('/admin/', admin), ('/admin/photos/', admin)]
    bad_pages = []
    for path, client in pages:
        r = client.get(path)
        h = r.get_data(as_text=True)
        if r.status_code != 200 or 'name="viewport"' not in h:
            bad_pages.append((path, r.status_code))
    check(10, '%d 个主要页面均 200 且含 viewport meta' % len(pages),
          not bad_pages, bad_pages)

    css_files = [p for p in ROOT.rglob('*.css') if 'vendor' not in p.parts]
    bad_w = []
    for p in css_files:
        s = p.read_text(encoding='utf-8')
        # 媒体查询条件（@media (min-width: 1280px)）是断点而非固定宽度，先剥掉条件
        s_scan = re.sub(r'@media[^{]*\{', '{', s)
        for rm in re.finditer(r'([^{}]+)\{([^{}]*)\}', s_scan):
            sel, body = rm.group(1).strip(), rm.group(2)
            # 窄屏星图 SVG 放在 .atlas-map__scroll（overflow-x:auto）里横向滚动，属兜底模式
            if '.atlas-svg' in sel and '.atlas-map__scroll' in s:
                continue
            for m in re.finditer(r'(max-|min-)?width\s*:\s*(\d+(?:\.\d+)?)px', body):
                kind, val = m.group(1) or '', float(m.group(2))
                if kind != 'max-' and val > 390:
                    bad_w.append((p.relative_to(ROOT).as_posix(), sel[:40], m.group(0)))
    check(10, '全部项目 CSS 无固定 width/min-width > 390px（静态扫描，媒体查询条件除外）',
          not bad_w, bad_w[:5])
    atlas_css = (ROOT / 'atlas' / 'static' / 'atlas.css').read_text(encoding='utf-8')
    check(10, '星图窄屏横向滚动容器 .atlas-map__scroll 含 overflow-x:auto（.atlas-svg min-width 豁免依据）',
          re.search(r'\.atlas-map__scroll\s*\{[^}]*overflow-x\s*:\s*auto', atlas_css) is not None)
    need_media = ['static/css/site.css', 'admin/static/admin.css',
                  'route/static/route.css', 'map/static/map.css',
                  'footprint/static/footprint.css',
                  'scroll/static/scroll.css', 'atlas/static/atlas.css']
    trip_css = sorted((ROOT / 'trip' / 'static').glob('*.css')) \
        if (ROOT / 'trip' / 'static').is_dir() else []
    no_media = []
    if not trip_css:
        no_media.append('trip/static/*.css(缺失)')
    for rel in need_media + [p.relative_to(ROOT).as_posix() for p in trip_css]:
        fp = ROOT / rel
        if not fp.is_file():
            no_media.append(rel + '(缺失)')
            continue
        if '@media (max-width' not in fp.read_text(encoding='utf-8'):
            no_media.append(rel)
    check(10, '核心样式均含窄屏媒体查询（site/admin/route/map/footprint/trip/scroll/atlas）',
          not no_media, no_media)
    site_css = (ROOT / 'static' / 'css' / 'site.css').read_text(encoding='utf-8')
    admin_css = (ROOT / 'admin' / 'static' / 'admin.css').read_text(encoding='utf-8')
    check(10, '宽表格/长内容有 overflow-x:auto 兜底（site + admin）',
          re.search(r'overflow-x\s*:\s*auto', site_css) is not None
          and re.search(r'overflow-x\s*:\s*auto', admin_css) is not None)
    admin_list = (ROOT / 'admin' / 'templates' / 'admin' / 'list.html').read_text(encoding='utf-8')
    pages_css = (ROOT / 'static' / 'css' / 'pages.css').read_text(encoding='utf-8')
    check(10, '后台宽表格用 .ad-tablewrap 横向滚动兜底',
          'ad-tablewrap' in admin_list
          and re.search(r'\.ad-tablewrap\s*\{[^}]*overflow-x\s*:\s*auto', admin_css) is not None)
    check(10, '详情页 facts 表格列宽固定且正文允许断词换行',
          '.facts th { width: 88px; }' in pages_css
          and 'overflow-wrap: break-word' in site_css)


# --------------------------------------------------------------------------- ⑪ 第 4 轮补测
def group_11(guest):
    """第 4 轮修复：相关纪念馆搜索、时间线所属线路、演示账号、计划页说明与延伸链接。

    说明：timeline.json 实际统一包装为 {code:0, msg:'ok', data:{items,total,...}}
    （common/responses.py 的 ok()），不是 {ok:true}；此处按实际契约断言 code==0。
    """
    # 1) R2-BUG-01：搜索相关纪念馆
    r = guest.get('/browse/', query_string={'q': '易县狼牙山五勇士陈列馆'})
    h = r.get_data(as_text=True)
    sec = re.search(r'<section class="museum-hits".*?</section>', h, re.S)
    check(11, 'q=易县狼牙山五勇士陈列馆 200 且渲染「相关纪念馆」区块',
          r.status_code == 200 and sec is not None
          and 'aria-label="相关纪念馆"' in sec.group(0)
          and '相关纪念馆（1）' in sec.group(0),
          r.status_code)
    check(11, '该区块含 /browse/museum/7 链接与馆名高亮，文物卡片为 0',
          sec is not None and 'href="/browse/museum/7"' in sec.group(0)
          and '<mark>易县狼牙山五勇士陈列馆</mark>' in sec.group(0)
          and 'relic__no' not in h)

    r = guest.get('/browse/', query_string={'q': '狼牙山'})
    h = r.get_data(as_text=True)
    names = extract_names(h)
    sec = re.search(r'<section class="museum-hits".*?</section>', h, re.S)
    check(11, 'q=狼牙山 仍 3 处文物，且相关纪念馆区块含 museum/7',
          r.status_code == 200 and len(names) == 3 and '五勇士跳崖处' in names
          and sec is not None and 'href="/browse/museum/7"' in sec.group(0),
          names)
    check(11, 'q=狼牙山 文物卡片不含「易县狼牙山五勇士陈列馆」误命中',
          '易县狼牙山五勇士陈列馆' not in names)

    r = guest.get('/browse/', query_string={'q': 'zzz不存在zzz'})
    h = r.get_data(as_text=True)
    check(11, '无匹配关键词不渲染 museum-hits 区块',
          r.status_code == 200 and 'museum-hits' not in h and '相关纪念馆' not in h)

    # 2) R2-GAP-03：时间线「所属线路」标签 + timeline.json lines
    r = guest.get('/route/timeline.json')
    j = r.get_json()
    items = j['data']['items']
    src = {e['title']: e for e in TIMELINE_EVENTS}
    line_keys = [l['key'] for l in LINES]
    with_lines = [e for e in items if e.get('lines')]
    check(11, 'timeline.json 200、code=0、27 条均带 lines 且无 line_links',
          r.status_code == 200 and j.get('code') == 0 and j['data']['total'] == 27
          and len(items) == 27
          and all(isinstance(e.get('lines'), list) for e in items)
          and all('line_links' not in e for e in items),
          (j.get('code'), j['data']['total'], len(items)))
    shape_bad = [e['title'] for e in items
                 if any(set(l.keys()) != {'key', 'title'} or l['key'] not in line_keys
                        or not str(l.get('title') or '').strip()
                        for l in e.get('lines', []))]
    check(11, 'lines 每项仅含 key/title，key 属于 6 条线路，title 非空',
          not shape_bad, shape_bad[:3])
    exp_bad = []
    for e in items:
        sids = set(src.get(e['title'], {}).get('site_ids') or [])
        exp = [l['key'] for l in LINES if sids & {st['site_id'] for st in l['stations']}]
        got = [l['key'] for l in e.get('lines', [])]
        if got != exp:
            exp_bad.append((e['title'], got, exp))
    check(11, '每条事件 lines 与源数据+LINES 站点交集独立重算一致（17 条有线路）',
          not exp_bad and len(with_lines) == 17
          and {l['key'] for e in with_lines for l in e['lines']} == set(line_keys),
          exp_bad[:3])
    r = guest.get('/route/timeline.json', query_string={'year': '1939'})
    d = r.get_json()['data']
    check(11, 'year=1939 仍 4 条且每条都带 lines 字段',
          r.status_code == 200 and d['total'] == 4
          and all(isinstance(e.get('lines'), list) for e in d['items']))

    r = guest.get('/route/timeline')
    h = r.get_data(as_text=True)
    check(11, '/route/timeline 200，「所属线路」标签数与有线路事件数一致（17）',
          r.status_code == 200 and h.count('所属线路') == len(with_lines) == 17,
          h.count('所属线路'))
    miss = [k for k in line_keys if ('/route/%s"' % k) not in h]
    check(11, '时间线线路链接 href 均为 /route/<key>（6 个 key 齐全，非 /route/line/）',
          not miss and '/route/line/' not in h, miss)
    bad_codes = [(k, guest.get('/route/' + k).status_code) for k in line_keys
                 if guest.get('/route/' + k).status_code != 200]
    check(11, '6 条线路详情页 /route/<key> 均 200', not bad_codes, bad_codes)

    # 3) R2-GAP-01：演示账号提示
    r = guest.get('/auth/login')
    h = r.get_data(as_text=True)
    check(11, '/auth/login 200 且含演示账号框（auth__demo）',
          r.status_code == 200 and 'auth__demo' in h
          and 'aria-label="演示账号"' in h and '演示账号（课程演示环境）' in h)
    check(11, '演示账号框含 testuser/test123 与 admin/admin123',
          '<code>testuser</code>' in h and '<code>test123</code>' in h
          and '<code>admin</code>' in h and '<code>admin123</code>' in h)
    r = guest.get('/')
    h = r.get_data(as_text=True)
    check(11, '首页页脚含「演示账号：testuser / test123（管理员 admin / admin123）」',
          r.status_code == 200
          and '演示账号：testuser / test123（管理员 admin / admin123）' in h)

    # 4) R2-GAP-02：参观计划（第 5 轮迁移到 /plan/）费用口径与延伸链接
    r = guest.get('/plan/')
    h = r.get_data(as_text=True)
    check(11, '/plan/ 200 且含费用说明（不估算费用、不编造票价）',
          r.status_code == 200 and '不估算费用' in h and '不编造票价' in h)
    check(11, '计划页含「查看主题线路 →」(/route/) 与「查看历史时间线 →」(/route/timeline)',
          re.search(r'<a[^>]*href="/route/"[^>]*>\s*查看主题线路 →\s*</a>', h) is not None
          and re.search(r'<a[^>]*href="/route/timeline"[^>]*>\s*查看历史时间线 →\s*</a>', h) is not None)
    r = guest.get('/map/plan')
    check(11, '旧 /map/plan 302 到 /plan/',
          r.status_code == 302 and '/plan/' in r.headers.get('Location', ''),
          (r.status_code, r.headers.get('Location')))
    check(11, '计划页两个延伸链接目标均 200',
          guest.get('/route/').status_code == 200
          and guest.get('/route/timeline').status_code == 200)


# --------------------------------------------------------------------------- 主流程
def run_tests():
    guest = app.test_client()
    user = app.test_client()
    admin = app.test_client()

    # 注册临时用户（自动登录）
    r = register(user, USERNAME)
    check(0, '注册临时用户 %s 成功（302，生产密码/验证码校验通过）' % USERNAME,
          r.status_code == 302, r.status_code)
    if r.status_code != 302 or not db_uid():
        check(0, '注册失败，跳过后续依赖临时用户的用例', False)
        return

    # 管理员登录
    r = admin.post('/auth/login', data={'username': 'admin', 'password': 'admin123'})
    if not check(0, '管理员 admin 登录成功', r.status_code == 302, r.status_code):
        return

    group_01(guest)
    group_02(app.test_client())
    group_03(user)
    group_04(guest, admin)
    group_05(guest, user)
    group_06(guest)
    group_07(guest)
    group_08(guest)
    group_09(guest)
    group_10(guest, user, admin)
    group_11(guest)


def main():
    print('=' * 70)
    print('第二轮迭代回归测试  （%s）' % BASE)
    print('=' * 70)
    before = snapshot()
    try:
        run_tests()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check('EXC', '测试执行异常：%s' % e, False)
    finally:
        cleanup()
    after = snapshot()
    check(0, '跑后全表计数与跑前完全一致（无残留）', before == after,
          {k: (before[k], after[k]) for k in before if before[k] != after[k]})

    passed = sum(1 for _, _, s in RESULTS if s == 'PASS')
    failed = len(RESULTS) - passed
    print('-' * 70)
    print('通过 %d 项，失败 %d 项，共 %d 项' % (passed, failed, len(RESULTS)))
    if failed:
        print('失败清单：')
        for g, name, s in RESULTS:
            if s == 'FAIL':
                print('  - [迭代%s] %s' % (g, name))
    print('数据库：跑前 %s；跑后 %s' % (before, after))
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
