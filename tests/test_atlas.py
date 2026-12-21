# -*- coding: utf-8 -*-
"""第 5 轮：薪火星图（atlas 蓝图，/atlas/）验收测试。

对应 SPEC §5 与 PM 需求 §4.E（E1–E8），可重复运行：
    - 游客访问：200、内嵌数据与库聚合一致（106 点 / 19 县区 / 6 线路 / 统计 / Top5）、
      SVG 星点/县区标签/线路/图例/筛选控件/县区进度/全量名录/无 JS 降级；
    - 注册临时用户 acc_atlas_<tag> 对 2 处文物打卡：已点亮、我的点亮、轨迹、is-mine 等；
    - finally 删除临时用户打卡与用户，跑前跑后全表计数一致。

跑法：D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_atlas.py
"""
import json
import re
import sys
import time
import traceback
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import func  # noqa: E402

from app import create_app  # noqa: E402
from auth.captcha import _digest  # noqa: E402
from extensions import db  # noqa: E402
from models import (AppUser, Checkin, Designation, Museum, Photo, Site,  # noqa: E402
                    SiteCoord, SiteIntro, Source, Trip, TripItem)
from route.lines import LINES  # noqa: E402

PWD = 'Kp7!mQ2#vR'
CAPTCHA = 'ABCD'
TAG = uuid.uuid4().hex[:6]
USERNAME = 'acc_atlas_' + TAG

app = create_app()
app.config.update(TESTING=True)
RESULTS = []
CLEAN = {'username': USERNAME}

LEVEL_KEYS = {'全国重点': 'gj', '省级': 'sj', '市级': 'shi', '县级': 'xian'}


def check(name, cond, detail=''):
    state = 'PASS' if cond else 'FAIL'
    RESULTS.append((name, state))
    line = '  [%s] %s' % (state, name)
    if detail != '':
        line += '  -> %s' % (detail,)
    print(line)
    return bool(cond)


def hl_count(h, needle):
    return h.count(needle)


def make_captcha(client, code=CAPTCHA):
    with client.session_transaction() as sess:
        sess['captcha_hash'] = _digest(code)
        sess['captcha_at'] = int(time.time())


def register(client, username):
    make_captcha(client)
    return client.post('/auth/register', data={
        'username': username, 'password': PWD,
        'password2': PWD, 'captcha': CAPTCHA})


def snapshot():
    with app.app_context():
        tables = [Site, Source, Photo, Checkin, AppUser, Museum, SiteCoord,
                  SiteIntro, Designation, Trip, TripItem]
        return {m.__tablename__: db.session.query(m).count() for m in tables}


def cleanup():
    with app.app_context():
        u = AppUser.query.filter_by(username=CLEAN['username']).first()
        if u is not None:
            Checkin.query.filter_by(user_id=u.id).delete(synchronize_session=False)
            db.session.delete(u)
            db.session.commit()


def db_expect(user_id=None):
    """独立从 DB 算期望：点数、县区、线路、统计、Top5、点亮/我的点亮。"""
    with app.app_context():
        sites = Site.query.order_by(Site.id).all()
        site_ids = [s.id for s in sites]
        counties = {}
        for s in sites:
            counties[s.county] = counties.get(s.county, 0) + 1
        agg = {r[0]: (r[1], r[2]) for r in db.session.query(
            Checkin.site_id, func.count(Checkin.id), func.count(func.distinct(Checkin.user_id))
        ).group_by(Checkin.site_id).all()}
        lit_sites = len(agg)
        lit_counties = len({s.county for s in sites if s.id in agg})
        total_checkins = sum(v[0] for v in agg.values())
        top5 = sorted([(sid, v[0], v[1]) for sid, v in agg.items() if v[0] > 0],
                      key=lambda x: (-x[1], -x[2], x[0]))[:5]
        name_by_id = {s.id: s.name for s in sites}
        top5_out = [{'id': sid, 'name': name_by_id[sid], 'checkins': c, 'users': u}
                    for sid, c, u in top5]
        my_site_ids = set()
        my_checkins = 0
        if user_id is not None:
            rows = Checkin.query.filter_by(user_id=user_id).all()
            my_site_ids = {r.site_id for r in rows}
            my_checkins = len(rows)
        level_counts = {}
        for s in sites:
            lv = s.level.replace('文物保护单位', '')
            level_counts[LEVEL_KEYS.get(lv, lv)] = level_counts.get(LEVEL_KEYS.get(lv, lv), 0) + 1
        return {
            'site_ids': site_ids, 'counties': counties, 'level_counts': level_counts,
            'lit_sites': lit_sites, 'lit_counties': lit_counties,
            'total_checkins': total_checkins, 'top5': top5_out,
            'my_site_ids': my_site_ids, 'my_checkins': my_checkins,
            'lines': [(ln['key'], ln['no'], ln['title'],
                       [st['site_id'] for st in ln['stations']]) for ln in LINES],
        }


def extract_data(h):
    m = re.search(r'<script id="atlas-data" type="application/json">(.*?)</script>', h, re.S)
    if not m:
        return None
    return json.loads(m.group(1))


def uid_of(username):
    with app.app_context():
        u = AppUser.query.filter_by(username=username).first()
        return u.id if u else None


def run_tests():
    guest = app.test_client()
    exp0 = db_expect()

    # ---------------- E1 页面可达 / 标题 / 资源
    r = guest.get('/atlas/')
    h = r.get_data(as_text=True)
    check('E1 游客 GET /atlas/ 200', r.status_code == 200, r.status_code)
    check('E1 标题「薪火星图」与 h1、面包屑',
          '<title>' in h and '薪火星图' in h and '保定红色足迹点亮计划' in h
          and '>薪火星图</h1>' in h and '首页' in h)
    check('E1 引入 atlas.css / atlas.js，无外部 CDN',
          '/atlas/static/atlas.css' in h and '/atlas/static/atlas.js' in h
          and not any(x in h for x in ('unpkg.com', 'jsdelivr.net', 'cdnjs.cloudflare.com')))

    # ---------------- E2 内嵌数据与 DB 一致
    data = extract_data(h)
    check('E2 存在内嵌 JSON（script#atlas-data, type=application/json）且可解析', data is not None)
    if data is None:
        return
    check('E2 viewBox = 1000×640', data.get('viewBox') == {'w': 1000, 'h': 640}, data.get('viewBox'))
    dsites = data.get('sites') or []
    dcounties = data.get('counties') or []
    dlines = data.get('lines') or []
    dstats = data.get('stats') or {}
    check('E2 内嵌站点 106 个且 id 集合与 DB 一致',
          len(dsites) == 106 and {s['id'] for s in dsites} == set(exp0['site_ids']),
          len(dsites))
    check('E2 内嵌县区 19 个且名称/总数与 DB 一致',
          len(dcounties) == 19 and {c['name']: c['total'] for c in dcounties} == exp0['counties'],
          len(dcounties))
    check('E2 内嵌线路 6 条且 key 与 route.lines.LINES 一致',
          len(dlines) == 6 and [ln['key'] for ln in dlines] == [x[0] for x in exp0['lines']],
          [ln.get('key') for ln in dlines])
    check('E2 线路站点集合与 LINES 一致',
          all([st['site_id'] for st in dlines[i]['stations']] == exp0['lines'][i][3]
              for i in range(len(exp0['lines']))))
    check('E2 stats.total_sites=106 / total_counties=19',
          dstats.get('total_sites') == 106 and dstats.get('total_counties') == 19, dstats)
    check('E2 stats.lit_sites 与 DB 去重打卡站点数一致（%d）' % exp0['lit_sites'],
          dstats.get('lit_sites') == exp0['lit_sites'], dstats.get('lit_sites'))
    check('E2 stats.unlit_sites = 106 - lit_sites',
          dstats.get('unlit_sites') == 106 - exp0['lit_sites'], dstats.get('unlit_sites'))
    check('E2 stats.lit_pct 与 lit_sites/106 一致',
          abs(float(dstats.get('lit_pct', -1)) - round(exp0['lit_sites'] / 106 * 100, 1)) < 0.06,
          dstats.get('lit_pct'))
    check('E2 stats.lit_counties 与 DB 一致（%d）' % exp0['lit_counties'],
          dstats.get('lit_counties') == exp0['lit_counties'], dstats.get('lit_counties'))
    check('E2 stats.total_checkins 与 DB 打卡总数一致（%d）' % exp0['total_checkins'],
          dstats.get('total_checkins') == exp0['total_checkins'], dstats.get('total_checkins'))
    check('E2 stats.my_lit=0 / my_checkins=0（游客）',
          dstats.get('my_lit') == 0 and dstats.get('my_checkins') == 0)
    check('E2 top5 与 DB 聚合一致（按打卡数降序、用户数、id 升序取 5）',
          [{'id': t['id'], 'name': t['name'], 'checkins': t['checkins'], 'users': t['users']}
           for t in (data.get('top5') or [])] == exp0['top5'],
          (data.get('top5'), exp0['top5']))
    check('E2 每条站点记录字段完整（坐标/统计/链接）',
          all(all(k in s for k in ('id', 'name', 'county', 'level_short', 'level_key', 'category',
                                   'lat', 'lng', 'x', 'y', 'url', 'plan_url', 'checkin_url',
                                   'checkins', 'users', 'lit', 'mine', 'line_keys'))
              for s in dsites))
    check('E2 站点 url=/browse/site/<id>、plan_url=/plan/?site_id=<id>&must=<id>、checkin_url 正确',
          all(s['url'] == '/browse/site/%d' % s['id']
              and s['plan_url'] == '/plan/?site_id=%d&must=%d' % (s['id'], s['id'])
              and s['checkin_url'] == '/footprint/checkin?site_id=%d' % s['id']
              for s in dsites))
    check('E2 投影坐标 x∈[0,1000]、y∈[0,640] 且非全为 0',
          all(0 <= s['x'] <= 1000 and 0 <= s['y'] <= 640 for s in dsites)
          and len({(round(s['x'], 1), round(s['y'], 1)) for s in dsites}) >= 80)
    check('E2 县区 lit/pct/full 与站点聚合一致',
          all(c['lit'] == sum(1 for s in dsites if s['county'] == c['name'] and s['lit'])
              and c['full'] == (c['lit'] == c['total'] and c['total'] > 0)
              for c in dcounties))
    check('E2 线路 lit/my 与站点聚合一致',
          all(ln['lit'] == sum(1 for st in ln['stations'] if st['lit'])
              and ln['my'] == sum(1 for st in ln['stations'] if st['mine'])
              for ln in dlines))

    # ---------------- E3 SVG 星点 / 标签 / 线路 / 图例
    check('E3 存在 SVG 容器 #atlas-svg 且 viewBox="0 0 1000 640"',
          'id="atlas-svg"' in h and 'viewBox="0 0 1000 640"' in h)
    star_ids = [int(x) for x in re.findall(r'class="atlas-star atlas-star--[a-z]+[^"]*"\s+data-id="(\d+)"', h)]
    check('E3 SVG 星点 106 个且 id 集合 = 全部文物', len(star_ids) == 106
          and set(star_ids) == set(exp0['site_ids']), len(star_ids))
    for key, cnt in sorted(exp0['level_counts'].items()):
        got = len(re.findall(r'class="atlas-star atlas-star--%s\b' % key, h))
        check('E3 星点级别 %s 数量 = %d' % (key, cnt), got == cnt, got)
    check('E3 已点亮星点（is-lit）数量 = %d' % exp0['lit_sites'],
          len(re.findall(r'class="atlas-star [^"]*\bis-lit\b', h)) == exp0['lit_sites'],
          len(re.findall(r'class="atlas-star [^"]*\bis-lit\b', h)))
    check('E3 游客无 is-mine 星点', 'is-mine' not in h)
    labels = re.findall(r'class="atlas-label" data-county="([^"]+)"', h)
    check('E3 县区标签 19 个且名称与 DB 一致',
          len(labels) == 19 and set(labels) == set(exp0['counties']), len(labels))
    line_paths = re.findall(r'class="atlas-line" data-line-key="([^"]+)"', h)
    check('E3 线路 path 6 条且 key 齐全',
          len(line_paths) == 6 and set(line_paths) == {x[0] for x in exp0['lines']}, line_paths)
    hull_n = len(re.findall(r'<polygon class="atlas-hull" data-county="([^"]+)"', h))
    exp_hull = sum(1 for c in dcounties if c['total'] >= 3)
    check('E3 县区轮廓 polygon 数量 = 站点数≥3 的县区数（%d）' % exp_hull, hull_n == exp_hull, hull_n)
    check('E3 图例含四级 + 已点亮/待点亮说明',
          'atlas-legend' in h and all(x in h for x in ('全国重点', '省级', '市级', '县级',
                                                       '金色光晕', '暗星')))
    check('E3 星点可键盘访问（tabindex="0" role="button" aria-label）',
          h.count('tabindex="0" role="button" aria-controls="atlas-detail"') >= 106)

    # ---------------- E4 统计条 / 控件 / 详情面板 / 县区进度 / Top5 / 全量名录
    check('E4 统计条 5 格：106 处文物入图 / 全站已点亮 / 个县区被点亮 / 次累计打卡 / 我的点亮',
          'data-count="106"' in h and '处文物入图' in h and '全站已点亮' in h
          and '个县区被点亮' in h and '次累计打卡' in h and '我的点亮' in h)
    check('E4 筛选控件：搜索/县区下拉(20 项含全部)/级别 4 复选/点亮状态 3 单选/重置；游客无「只看我去过的」',
          'id="atlas-tools"' in h and 'id="atlas-q"' in h and 'id="atlas-county"' in h
          and h.count('name="atlas-level"') == 4 and h.count('name="atlas-lit"') == 3
          and 'id="atlas-reset"' in h
          and 'id="atlas-mine"' not in h and '只看我去过的' not in h)
    county_opts = re.findall(r'<option value="([^"]*)"', h)
    check('E4 县区下拉含全部县区（19）+「全部县区」', '全部县区' in h and len(county_opts) >= 19)
    check('E4 详情面板 #atlas-detail 含详情/加入参观计划/去打卡/关闭按钮',
          all(x in h for x in ('id="atlas-detail"', 'id="atlas-detail-close"', 'id="atlas-d-link"',
                               'id="atlas-d-plan"', 'id="atlas-d-checkin"',
                               '查看文物详情', '加入参观计划', '去打卡')))
    check('E4 缩放按钮与空态节点存在',
          'id="atlas-zoom"' in h and 'id="atlas-empty"' in h and 'id="atlas-list-empty"' in h)
    county_rows = re.findall(r'<li class="atlas-county[^"]*" data-county="([^"]+)"', h)
    check('E4 县区点亮进度 19 行', len(county_rows) == 19 and set(county_rows) == set(exp0['counties']),
          len(county_rows))
    check('E4 Top5 列表项数 = %d 且名称与 DB 一致' % len(exp0['top5']),
          hl_count(h, 'class="atlas-top5__name"') == len(exp0['top5'])
          and all(t['name'] in h for t in exp0['top5']),
          (hl_count(h, 'class="atlas-top5__name"'), len(exp0['top5'])))
    check('E4 全量名录 19 组 / 106 项 / 106 链接',
          h.count('class="atlas-group"') == 19
          and len(re.findall(r'<li class="atlas-item[^"]*"', h)) == 106
          and len(re.findall(r'class="atlas-item__name" href="/browse/site/\d+"', h)) == 106)
    check('E4 玩法说明含「去打卡」链接 /footprint/checkin 与「怎么点亮」',
          '怎么点亮' in h and '/footprint/checkin' in h)
    check('E4 无 JS 降级：noscript 提示 + 全量名录静态渲染',
          '<noscript>' in h and '全量名录' in h and 'atlas-noscript' in h)
    check('E4 页脚说明坐标来源（高德地图）', '高德地图' in h)
    check('E4 游客：loggedIn=false、username 为空、trail=[]、mine 全 false',
          data.get('loggedIn') is False and data.get('username') == ''
          and data.get('trail') == [] and all(s['mine'] is False for s in dsites))
    check('E4 游客：无轨迹 path 且无「我去过」标记',
          'atlas-trail' not in h and 'atlas-item__mine' not in h and 'is-mine' not in h)
    check('E4 游客：我的点亮卡显示登录提示', '登录后' in h and '我的点亮' in h)
    check('E8 无答题闯关/quiz 残留', '答题闯关' not in h and '/quiz/' not in h)

    # ---------------- E5/E6 CSS/JS 可访问性与降级
    css = (ROOT / 'atlas' / 'static' / 'atlas.css').read_text(encoding='utf-8')
    js = (ROOT / 'atlas' / 'static' / 'atlas.js').read_text(encoding='utf-8')
    check('E6 atlas.css 含 prefers-reduced-motion 降级', 'prefers-reduced-motion' in css)
    mq = re.findall(r'@media[^{]*max-width:\s*(\d+)px', css)
    check('E6 atlas.css 含移动端媒体查询（≤640px）', any(int(x) <= 640 for x in mq), mq)
    check('E6 atlas.js 读取 #atlas-data 并支持键盘（Enter/Space）+ Escape 关闭详情',
          "getElementById('atlas-data')" in js and 'keydown' in js
          and 'Escape' in js and 'aria-expanded' in js and 'aria-pressed' in js)
    check('E6 atlas.js 处理 prefers-reduced-motion 与轨迹/详情/筛选渲染',
          'prefers-reduced-motion' in js and 'atlas-trail' in js
          and 'atlas-detail' in js and 'atlas-county' in js)

    # ---------------- E7 登录 + 打卡 2 处 → 已点亮 / 我的点亮 / 轨迹
    user = app.test_client()
    r = register(user, USERNAME)
    check('准备：注册临时用户 %s（302）' % USERNAME, r.status_code == 302, r.status_code)
    uid = uid_of(USERNAME)
    if uid is None:
        return
    targets = [10, 1]
    for sid in targets:
        r = user.post('/footprint/checkin', data={
            'site_id': str(sid), 'visit_date': date.today().isoformat(),
            'note': '薪火星图测试 %s' % TAG})
        check('准备：打卡 site %d（302）' % sid, r.status_code == 302, r.status_code)
    exp1 = db_expect(user_id=uid)

    r = user.get('/atlas/')
    hl = r.get_data(as_text=True)
    check('E7 登录后 GET /atlas/ 200', r.status_code == 200, r.status_code)
    d1 = extract_data(hl)
    check('E7 内嵌数据 loggedIn=true 且 username 为当前用户',
          d1 is not None and d1.get('loggedIn') is True and d1.get('username') == USERNAME,
          ((d1 or {}).get('loggedIn'), (d1 or {}).get('username')))
    st1 = (d1 or {}).get('stats') or {}
    check('E7 stats.my_lit=2 / my_checkins=2',
          st1.get('my_lit') == 2 and st1.get('my_checkins') == 2,
          (st1.get('my_lit'), st1.get('my_checkins')))
    check('E7 stats.lit_sites / lit_counties / total_checkins 随本次打卡增加并与 DB 一致',
          st1.get('lit_sites') == exp1['lit_sites']
          and st1.get('lit_counties') == exp1['lit_counties']
          and st1.get('total_checkins') == exp1['total_checkins'],
          (st1.get('lit_sites'), exp1['lit_sites'], st1.get('total_checkins'), exp1['total_checkins']))
    check('E7 top5 随打卡更新并与 DB 聚合一致',
          [{'id': t['id'], 'name': t['name'], 'checkins': t['checkins'], 'users': t['users']}
           for t in ((d1 or {}).get('top5') or [])] == exp1['top5'])
    by_id = {s['id']: s for s in (d1 or {}).get('sites', [])}
    check('E7 打卡的 2 处文物 mine=True/lit=True，其余 mine=False',
          all(by_id[sid]['mine'] is True and by_id[sid]['lit'] is True for sid in targets)
          and all(by_id[sid]['mine'] is False for sid in by_id if sid not in targets),
          [(sid, by_id[sid]['mine']) for sid in targets])
    check('E7 已点亮星点 is-lit 数量 = %d，is-mine 星点 = 2' % exp1['lit_sites'],
          len(re.findall(r'class="atlas-star [^"]*\bis-lit\b', hl)) == exp1['lit_sites']
          and len(re.findall(r'class="atlas-star [^"]*\bis-mine\b', hl)) == 2,
          (len(re.findall(r'class="atlas-star [^"]*\bis-lit\b', hl)),
           len(re.findall(r'class="atlas-star [^"]*\bis-mine\b', hl))))
    check('E7 星点 class 含 is-lit is-mine 且 aria-label 标注已点亮',
          re.search(r'class="atlas-star atlas-star--[a-z]+ is-lit is-mine"\s+data-id="10"', hl) is not None
          and re.search(r'aria-label="[^"]*已点亮', hl) is not None)
    trail = (d1 or {}).get('trail') or []
    check('E7 trail 含 2 条（按 visit_date 升序、去重）且首条为 site 10',
          len(trail) == 2 and [t['site_id'] for t in trail] == [10, 1],
          [t.get('site_id') for t in trail])
    check('E7 轨迹 path#atlas-trail 有 d 路径（长度≥2）',
          re.search(r'<path class="atlas-trail" id="atlas-trail" data-trail d="M[^"]+"', hl) is not None)
    check('E7 登录后出现「只看我去过的」筛选控件',
          'id="atlas-mine"' in hl and '只看我去过的' in hl)
    check('E7 我的点亮卡显示 2 处/2 次与轨迹列表 2 项',
          '已点亮 <b>2</b> 处' in hl and '共打卡 <b>2</b> 次' in hl
          and hl.count('class="atlas-trail-list__date"') == 2,
          hl.count('class="atlas-trail-list__date"'))
    check('E7 全量名录中 2 处标 is-mine +「我去过」，is-lit 项 = %d' % exp1['lit_sites'],
          len(re.findall(r'<li class="atlas-item[^"]*\bis-mine\b', hl)) == 2
          and '我去过' in hl
          and len(re.findall(r'<li class="atlas-item[^"]*\bis-lit\b', hl)) == exp1['lit_sites'])
    check('E7 线路进度 my 计数随打卡更新（线路含 site 10 或 1）',
          any(ln['my'] >= 1 for ln in ((d1 or {}).get('lines') or [])))


def main():
    print('=' * 70)
    print('第 5 轮薪火星图（/atlas/）验收测试')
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
    check('E8 跑后全表计数与跑前完全一致（无残留）', before == after,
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
