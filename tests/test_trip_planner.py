# -*- coding: utf-8 -*-
"""参观计划（行程规划）引擎单元测试 —— ``trip/planner.py``（纯 Python，不依赖 Flask / 数据库）。

运行方式（在 D:\\redmap 下）::

    .venv\\Scripts\\python.exe tests\\test_trip_planner.py
    .venv\\Scripts\\python.exe tests\\test_trip_planner.py --with-server   # 额外跑 2 条 HTTP 冒烟

输出：逐条 ``[PASS]/[FAIL]``，结尾固定 ``PASS x / FAIL y``（供 tests/run_all.py 解析）。
覆盖：
  * 基础工具：parse_time / fmt_time / parse_window / haversine / travel_km / travel_min；
  * 选点打分：SPEC 公式（资料完整度*0.30 + 级别*0.35 + 距离*0.35）、prefer_intro、主题、兴趣、
    同县、级别筛选、必去置顶、容量与去重、无效候选清洗；
  * 分天 / 排程：1/2/3/5 天、三档节奏、步行/驾车、远郊不混天、开放时间窗（等待/闭馆/窗口不足）、
    stay 覆盖、max_stops_per_day、时间预算裁剪；
  * 微调：超预算删点（保护必去）、2-opt 缩短里程、必去补插、补位建议（上限 5、扫描上限 12）；
  * 全部不变量（SPEC §3.3 ①–⑧）：无幽灵车程、move/stop 成对、时间自洽、stay≥30、
    leave≤end_time、站数≤max_per_day、无重复、空天告警、远郊不混天、suggestions 约束；
  * 边界：空候选、非法时间、天数夹取、未知节奏/方式、必去超预算、必去不存在、重复 id；
  * 代表点（32 处覆盖保定全域县区）多组合冒烟 + 真实 106 点（可选，DB 可用时）性能冒烟；
  * --with-server 时追加 /plan/ 与 /plan/?go=1 的 HTTP 冒烟（服务不可达则 SKIP）。
"""

import argparse
import importlib.util
import json
import math
import os
import sys
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 直接按文件路径加载 planner.py：绕开 trip/__init__.py（它 import Flask 与 routes），
# 保证本单测在纯 Python 环境下也能跑。
_PLANNER_PATH = os.path.join(ROOT, 'trip', 'planner.py')
_spec = importlib.util.spec_from_file_location('redmap_trip_planner', _PLANNER_PATH)
planner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(planner)

GOV = planner.ORIGINS[0]
OPEN_REMINDER = '名录未收录开放时间，出发前请确认'


# ---------------------------------------------------------------------------
# 测试数据构造
# ---------------------------------------------------------------------------

def mk_site(sid, km_east=0.0, km_north=0.0, level='全国重点', **kw):
    """在市政府以东 km_east / 以北 km_north 处造一个候选站点（球面距离≈该值）。"""
    lat = GOV['lat'] + km_north / 111.19
    lng = GOV['lng'] + km_east / (111.19 * math.cos(math.radians(GOV['lat'])))
    d = {
        'id': sid,
        'name': kw.pop('name', '测试站点%d' % sid),
        'county': kw.pop('county', '莲池区'),
        'level_short': level,
        'category': kw.pop('category', '重要机构旧址'),
        'lat': lat,
        'lng': lng,
        'precise': kw.pop('precise', True),
        'has_intro': kw.pop('has_intro', True),
        'url': '/browse/site/%s' % sid,
    }
    d.update(kw)
    return d


def near_sites(n, prefix=1, radius_km=1.5, **kw):
    """造 n 个市政府附近（≤radius_km）的站点，id 从 prefix 起连续。"""
    out = []
    for i in range(n):
        ang = 2.0 * math.pi * i / max(n, 1)
        r = 0.3 + radius_km * (i % 3) / 3.0
        out.append(mk_site(prefix + i, km_east=r * math.cos(ang), km_north=r * math.sin(ang), **kw))
    return out


def far_sites(n, prefix=101, km=70.0, **kw):
    """造 n 个距市政府约 km 公里的远郊站点（互相间距约 1–2km，便于同天多站）。"""
    out = []
    for i in range(n):
        out.append(mk_site(prefix + i, km_east=(i - n / 2.0) * 1.2, km_north=km, **kw))
    return out


# 32 处代表点：覆盖保定 20+ 个县（市、区），用于多组合冒烟（不依赖 DB）
REP_POINTS = [
    ('莲池区', 38.8690, 115.4930), ('莲池区', 38.8650, 115.5020), ('竞秀区', 38.8800, 115.4700),
    ('竞秀区', 38.8900, 115.4550), ('竞秀区', 38.8750, 115.4800), ('清苑区', 38.7700, 115.4900),
    ('清苑区', 38.6722, 115.3720), ('满城区', 38.9500, 115.3200), ('满城区', 38.9200, 115.3600),
    ('徐水区', 39.0200, 115.6500), ('徐水区', 39.0400, 115.6100), ('安新县', 38.9300, 115.9300),
    ('安新县', 38.9000, 115.8800), ('雄县', 38.9900, 116.1100), ('容城县', 39.0500, 116.0400),
    ('高碑店市', 39.3300, 115.8700), ('定兴县', 39.2600, 115.8100), ('涿州市', 39.4900, 115.9700),
    ('涞水县', 39.3900, 115.7100), ('易县', 39.3500, 115.5000), ('易县', 39.1200, 115.2800),
    ('涞源县', 39.3500, 114.6900), ('阜平县', 38.8500, 114.1900), ('曲阳县', 38.6200, 114.7000),
    ('唐县', 38.7500, 114.9800), ('顺平县', 38.8400, 115.1300), ('望都县', 38.7100, 115.1500),
    ('定州市', 38.5200, 114.9900), ('安国市', 38.4200, 115.3300), ('博野县', 38.4600, 115.4600),
    ('蠡县', 38.4900, 115.5800), ('高阳县', 38.7000, 115.7800),
]
REP_LEVELS = ['全国重点', '省级', '市级', '县级', '全国重点', '省级', '全国重点', '县级']


def rep_sites():
    out = []
    for i, (county, lat, lng) in enumerate(REP_POINTS):
        out.append({
            'id': i + 1,
            'name': '%s红色遗址%d' % (county, i + 1),
            'county': county,
            'level_short': REP_LEVELS[i % len(REP_LEVELS)],
            'category': '重要机构旧址' if i % 2 == 0 else '纪念设施',
            'lat': lat,
            'lng': lng,
            'precise': (i % 3 != 0),
            'has_intro': (i % 5 != 0),
            'url': '/browse/site/%d' % (i + 1),
        })
    return out


# ---------------------------------------------------------------------------
# 不变量校验器（SPEC §3.3 ①–⑧ + 返回结构契约）
# ---------------------------------------------------------------------------

def _t(s):
    return planner.parse_time(s)


def assert_plan_invariants(tc, res, candidates=None, req_days=None, origin=None,
                           start_time=None, end_time=None, mode=None, pace=None,
                           max_per_day=None, pool_ids=None):
    """逐项校验返回结构与全部不变量；任何违反都直接让用例失败。"""
    tc.assertIsInstance(res, dict, 'plan 返回值必须是 dict')
    tc.assertEqual(set(res.keys()),
                   {'config', 'days', 'summary', 'warnings', 'suggestions', 'unplanned'})
    cfg = res['config']
    tc.assertEqual(set(cfg.keys()),
                   {'origin_key', 'origin_name', 'days', 'start_time', 'end_time', 'pace',
                    'pace_label', 'mode', 'prefer_intro', 'daily_budget_min'})
    st = start_time if start_time is not None else cfg['start_time']
    et = end_time if end_time is not None else cfg['end_time']
    smin, emin = _t(st), _t(et)
    tc.assertLess(smin, emin, '开始时间必须早于结束时间')
    tc.assertEqual(cfg['daily_budget_min'], emin - smin)
    tc.assertEqual(cfg['start_time'], planner.fmt_time(smin))
    tc.assertEqual(cfg['end_time'], planner.fmt_time(emin))
    tc.assertIn(cfg['pace'], planner.PACES)
    tc.assertIn(cfg['mode'], planner.SPEED_KMH)
    if mode is not None:
        tc.assertEqual(cfg['mode'], mode)
    if pace is not None:
        tc.assertEqual(cfg['pace'], pace)
    tc.assertEqual(cfg['pace_label'], planner.PACES[cfg['pace']]['label'])
    orig = planner._normalize_origin(origin) if origin is not None else dict(GOV)
    tc.assertEqual(cfg['origin_name'], orig.get('name', '出发点'))
    tc.assertEqual(cfg['origin_key'], orig.get('key', 'custom'))

    days = res['days']
    tc.assertIsInstance(days, list)
    tc.assertEqual(len(days), cfg['days'], '返回天数必须等于 config.days')
    if req_days is not None:
        tc.assertEqual(cfg['days'], req_days)

    by_id = {}
    for c in (candidates or []):
        if isinstance(c, dict) and c.get('id') is not None:
            by_id.setdefault(str(c['id']), c)
    pace_max = planner.PACES[cfg['pace']]['max_per_day']
    limit_per_day = pace_max if max_per_day is None else min(pace_max, int(max_per_day))

    all_ids = []
    for idx, day in enumerate(days):
        no = idx + 1
        tc.assertEqual(set(day.keys()), {'day', 'timeline', 'stops', 'totals', 'warnings'})
        tc.assertEqual(day['day'], no, '天数编号从 1 起连续')
        tl = day['timeline']
        stops = day['stops']
        totals = day['totals']
        tc.assertIsInstance(tl, list)
        tc.assertIsInstance(stops, list)
        tc.assertIsInstance(day['warnings'], list)
        tc.assertTrue(tl, 'timeline 至少有 start 行')
        # ① start 行
        tc.assertEqual(tl[0].get('kind'), 'start')
        tc.assertEqual(tl[0].get('time'), planner.fmt_time(smin))
        tc.assertEqual(tl[0].get('name'), cfg['origin_name'])
        tc.assertEqual(sum(1 for r in tl if r.get('kind') == 'start'), 1, '只能有一个 start')
        # ① 无幽灵车程：move 必须紧跟对应 stop，stop 必须由 move 引入
        for i, row in enumerate(tl):
            if row.get('kind') == 'move':
                tc.assertLess(i + 1, len(tl), 'move 后必须有 stop（不允许幽灵车程）')
                nxt = tl[i + 1]
                tc.assertEqual(nxt.get('kind'), 'stop', 'move 必须紧跟 stop')
                tc.assertEqual(row.get('time'), nxt.get('arrive'), 'move.time 必须等于 stop.arrive')
                tc.assertEqual(row.get('to'), nxt.get('name'))
                tc.assertEqual(row.get('km'), nxt.get('km_from_prev'))
                tc.assertEqual(row.get('min'), nxt.get('travel_min'))
                tc.assertEqual(set(row.keys()), {'kind', 'time', 'from', 'to', 'km', 'min'})
            elif row.get('kind') == 'stop':
                tc.assertGreater(i, 0)
                tc.assertEqual(tl[i - 1].get('kind'), 'move', 'stop 前必须是 move')
            elif row.get('kind') != 'start':
                tc.fail('未知 timeline 行类型：%r' % (row.get('kind'),))
        tc.assertEqual(stops, [r for r in tl if r.get('kind') == 'stop'],
                       'stops 必须与 timeline 中 kind=stop 完全一致')
        tc.assertLessEqual(len(stops), limit_per_day,
                           '每天站数不能超过 max_per_day=%d' % limit_per_day)
        # 逐站校验时间 / 里程 / 停留
        t = smin
        prev = orig
        for s in stops:
            for k in ('kind', 'id', 'name', 'county', 'level_short', 'category', 'arrive',
                      'leave', 'stay', 'km_from_prev', 'travel_min', 'url', 'precise',
                      'has_intro', 'forced'):
                tc.assertIn(k, s, 'stop 缺字段 %s' % k)
            tc.assertEqual(s['kind'], 'stop')
            tc.assertIsInstance(s['stay'], int)
            tc.assertGreaterEqual(s['stay'], 30, '② 每站 stay 必须 ≥ 30 分钟')
            arr, lv = _t(s['arrive']), _t(s['leave'])
            tc.assertEqual(lv, arr + s['stay'], 'leave 必须等于 arrive + stay')
            km_raw = planner.travel_km(prev, s)
            tc.assertAlmostEqual(s['km_from_prev'], round(km_raw, 1), places=6,
                                 msg='km_from_prev 必须等于 travel_km 四舍五入 1 位')
            tmin = planner.travel_min(km_raw, cfg['mode'])
            tc.assertEqual(s['travel_min'], tmin, 'travel_min 必须与 km/方式自洽')
            exp_arr = t + tmin
            site = by_id.get(str(s['id']))
            if site is not None and site.get('open_time'):
                w = planner.parse_window(site['open_time'])
                if isinstance(w, tuple):
                    exp_arr = max(exp_arr, w[0])
                    tc.assertLessEqual(lv, w[1], '站点必须在开放时间窗内离开')
                elif w == 'closed':
                    tc.fail('闭馆站点不应出现在行程中：%r' % (s['name'],))
            tc.assertEqual(arr, exp_arr,
                           '相邻站点 prev.leave + travel_min == arrive（含开放时间等待）')
            t = lv
            prev = s
            all_ids.append(s['id'])
        # ③ 每天末站 leave ≤ end_time；totals 自洽
        tc.assertLessEqual(t, emin, '③ 第 %d 天末站 leave 超过 end_time' % no)
        tc.assertEqual(set(totals.keys()),
                       {'km', 'min', 'visit_min', 'travel_min', 'end_time', 'over_budget'})
        tc.assertAlmostEqual(totals['km'], round(sum(s['km_from_prev'] for s in stops), 1),
                             places=6)
        tc.assertEqual(totals['visit_min'], sum(s['stay'] for s in stops))
        tc.assertEqual(totals['travel_min'], sum(s['travel_min'] for s in stops))
        tc.assertEqual(totals['min'], (t - smin) if stops else 0)
        tc.assertEqual(totals['end_time'], planner.fmt_time(t) if stops else planner.fmt_time(smin))
        tc.assertEqual(totals['over_budget'], bool(t > emin))
        tc.assertFalse(totals['over_budget'], '通过 plan() 排出的行程不应超预算')
        for w in day['warnings']:
            tc.assertIsInstance(w, str)
    # ⑤ 同一文物只出现一次
    tc.assertEqual(len(all_ids), len(set(all_ids)), '同一文物只能出现一次（跨天也不得重复）')

    # ⑥ 多天请求 days 天都返回；空天在 warnings 说明
    for day in days:
        if not day['stops']:
            tc.assertTrue(any(('第 %d 天未排入任何站点' % day['day']) in w
                              for w in res['warnings'] + day['warnings']),
                          '空天 %d 必须在 warnings 说明' % day['day'])

    # summary 自洽
    sm = res['summary']
    tc.assertEqual(set(sm.keys()),
                   {'days', 'days_with_stops', 'stops', 'candidates', 'unplanned',
                    'total_km', 'total_min', 'visit_min', 'travel_min'})
    total_stops = sum(len(d['stops']) for d in days)
    tc.assertEqual(sm['days'], cfg['days'])
    tc.assertEqual(sm['days_with_stops'], sum(1 for d in days if d['stops']))
    tc.assertEqual(sm['stops'], total_stops, 'summary.stops 必须等于全部 days stops 数之和')
    tc.assertEqual(sm['total_km'], round(sum(d['totals']['km'] for d in days), 1))
    tc.assertEqual(sm['total_min'], sum(d['totals']['min'] for d in days))
    tc.assertEqual(sm['visit_min'], sum(d['totals']['visit_min'] for d in days))
    tc.assertEqual(sm['travel_min'], sum(d['totals']['travel_min'] for d in days))
    tc.assertEqual(sm['unplanned'], len(res['unplanned']))
    tc.assertEqual(sm['candidates'], sm['stops'] + sm['unplanned'],
                   '候选池 = 已排入 + 未排入')

    # unplanned
    unplanned = res['unplanned']
    tc.assertIsInstance(unplanned, list)
    up_ids = set()
    for u in unplanned:
        for k in ('id', 'name', 'county', 'level_short', 'reason'):
            tc.assertIn(k, u, 'unplanned 项缺字段 %s' % k)
        up_ids.add(u['id'])
        tc.assertNotIn(u['id'], all_ids, 'unplanned 不能与已排入站点重叠')
    tc.assertEqual(len(up_ids), len(unplanned), 'unplanned 不应重复')
    if candidates is not None:
        cand_ids = set(by_id.keys())
        tc.assertTrue(all(str(x) in cand_ids for x in all_ids), '行程站点必须来自候选')
        tc.assertTrue(all(str(x) in cand_ids for x in up_ids), 'unplanned 必须来自候选')
    if pool_ids is not None:
        pool_set = {str(x) for x in pool_ids}
        tc.assertEqual({str(x) for x in all_ids} | {str(x) for x in up_ids}, pool_set,
                       '候选池 = 行程站点 ∪ unplanned')

    # ⑦ 远郊不与城区混天（多天）
    if cfg['days'] > 1:
        for day in days:
            if not day['stops']:
                continue
            far_flags = {planner.haversine(orig, s) > planner.FAR_KM for s in day['stops']}
            tc.assertEqual(len(far_flags), 1,
                           '⑦ 第 %d 天混排了远郊（>60km）与城区（≤60km）站点' % day['day'])

    # ⑧ suggestions：仅含未排入站点且 ≤5
    sug = res['suggestions']
    tc.assertIsInstance(sug, list)
    tc.assertLessEqual(len(sug), planner.SUGGESTION_MAX, '⑧ 补位建议最多 5 条')
    seen_sug = set()
    for x in sug:
        tc.assertEqual(set(x.keys()),
                       {'site_id', 'name', 'county', 'level_short', 'day', 'extra_min',
                        'extra_km', 'reason'})
        tc.assertIn(x['site_id'], up_ids, '⑧ 补位建议只能针对未排入站点')
        tc.assertNotIn(x['site_id'], seen_sug)
        seen_sug.add(x['site_id'])
        tc.assertTrue(1 <= x['day'] <= cfg['days'])
        tc.assertIsInstance(x['extra_min'], int)
        tc.assertGreaterEqual(x['extra_min'], 0)
        tc.assertIsInstance(x['extra_km'], (int, float))
        tc.assertIsInstance(x['reason'], str)
        tc.assertTrue(x['reason'])

    # warnings
    tc.assertIsInstance(res['warnings'], list)
    tc.assertTrue(all(isinstance(w, str) for w in res['warnings']))
    tc.assertIn(OPEN_REMINDER, res['warnings'],
                'warnings 必须固定含「名录未收录开放时间，出发前请确认」')
    return res


# ---------------------------------------------------------------------------
# A. 基础工具
# ---------------------------------------------------------------------------

class TestTimeDistance(unittest.TestCase):

    def test_parse_time_valid(self):
        self.assertEqual(planner.parse_time('09:00'), 540)
        self.assertEqual(planner.parse_time('9:05'), 545)
        self.assertEqual(planner.parse_time('00:00'), 0)
        self.assertEqual(planner.parse_time('23:59'), 1439)
        self.assertEqual(planner.parse_time('24:00'), 1440)
        self.assertEqual(planner.parse_time(' 10:30 '), 630)
        self.assertEqual(planner.parse_time('10：30'), 630)
        self.assertEqual(planner.parse_time(540), 540)
        self.assertEqual(planner.parse_time(0), 0)
        self.assertEqual(planner.parse_time(1440), 1440)

    def test_parse_time_invalid(self):
        for bad in ('9', '25:00', '09:60', 'abc', '', None, True, False, 1441, -1,
                    '09:00:00', [], {}):
            with self.assertRaises(ValueError, msg='parse_time(%r) 应抛 ValueError' % (bad,)):
                planner.parse_time(bad)

    def test_fmt_time(self):
        self.assertEqual(planner.fmt_time(540), '09:00')
        self.assertEqual(planner.fmt_time(0), '00:00')
        self.assertEqual(planner.fmt_time(1439), '23:59')
        self.assertEqual(planner.fmt_time(1440), '24:00')
        self.assertEqual(planner.fmt_time(545.6), '09:06')

    def test_haversine(self):
        self.assertAlmostEqual(planner.haversine(GOV, GOV), 0.0, places=9)
        a = {'lat': 38.8739, 'lng': 115.4646}
        b = {'lat': 38.8916, 'lng': 115.5103}  # 保定东站
        d = planner.haversine(a, b)
        self.assertGreater(d, 4.0)
        self.assertLess(d, 5.0)
        self.assertAlmostEqual(planner.haversine(a, b), planner.haversine(b, a), places=9)
        self.assertAlmostEqual(planner.haversine((a['lat'], a['lng']), b), d, places=9)

    def test_travel_km_detour(self):
        # 1 度纬度 ≈ 111.19km；三段分别落入 <5km(×1.35) / <30km(×1.25) / ≥30km(×1.15)
        for km, factor in ((3.0, 1.35), (10.0, 1.25), (45.0, 1.15)):
            s = {'lat': GOV['lat'] + km / 111.19, 'lng': GOV['lng']}
            raw = planner.haversine(GOV, s)
            self.assertAlmostEqual(raw, km, delta=0.15)
            self.assertAlmostEqual(planner.travel_km(GOV, s), raw * factor, places=6)
        self.assertAlmostEqual(planner.travel_km(GOV, GOV), 0.0, places=9)

    def test_travel_min(self):
        self.assertEqual(planner.travel_min(0.0, 'driving'), 8)   # 停车 8 分钟
        self.assertEqual(planner.travel_min(0.0, 'walking'), 0)
        self.assertEqual(planner.travel_min(45.0, 'driving'), 68)  # 45/45*60 + 8
        self.assertEqual(planner.travel_min(4.5, 'walking'), 60)   # 4.5/4.5*60
        self.assertEqual(planner.travel_min(10.0, 'unknown'), planner.travel_min(10.0, 'driving'))
        # 同样里程步行耗时 > 驾车耗时
        self.assertGreater(planner.travel_min(5.0, 'walking'), planner.travel_min(5.0, 'driving'))

    def test_parse_window(self):
        pw = planner.parse_window
        self.assertEqual(pw('09:00-17:00'), (540, 1020))
        self.assertEqual(pw('8:30-17:30'), (510, 1050))
        self.assertEqual(pw('09:00–17:00'), (540, 1020))
        self.assertEqual(pw('09:00至17:00'), (540, 1020))
        self.assertEqual(pw('09:00-17:00（周一闭馆）'), (540, 1020), '有明确区间时区间优先')
        self.assertEqual(pw('全天开放'), (0, 1440))
        self.assertEqual(pw('24小时开放'), (0, 1440))
        self.assertEqual(pw('全天关闭'), 'closed', 'P1-7：全天关闭不得被当成 24h 开放')
        self.assertEqual(pw('周一闭馆'), 'closed')
        self.assertEqual(pw('暂停开放'), 'closed')
        self.assertEqual(pw('08:00-17:00，周一闭馆'), (480, 1020))
        self.assertIsNone(pw(None))
        self.assertIsNone(pw(''))
        self.assertIsNone(pw('不详'))
        self.assertIsNone(pw('17:00-09:00'), '结束早于开始视为无法识别')
        self.assertIsNone(pw('2024年开放'))


# ---------------------------------------------------------------------------
# B. 选点打分
# ---------------------------------------------------------------------------

class TestScore(unittest.TestCase):

    def _score(self, site, **kw):
        return planner.score_site(site, origin=GOV, **kw)

    def test_spec_formula_exact(self):
        # 1km 内：距离分 1.0；全国重点 1.0；有简介+精确：资料完整度 1.0
        s = mk_site(1, km_east=0.5)
        p, d = self._score(s)
        self.assertAlmostEqual(d['info'], 1.0, places=9)
        self.assertAlmostEqual(d['level'], 1.0, places=9)
        self.assertAlmostEqual(d['dist'], 1.0, places=9)
        self.assertAlmostEqual(p, 0.30 + 0.35 + 0.35, places=9)

    def test_dist_tiers(self):
        cases = ((0.5, 1.0), (3.0, 1.0), (10.0, 0.85), (20.0, 0.65), (45.0, 0.40), (90.0, 0.20))
        for km, ds in cases:
            _, d = self._score(mk_site(1, km_east=km))
            self.assertAlmostEqual(d['dist'], ds, places=9, msg='%skm 距离分应为 %s' % (km, ds))
            self.assertAlmostEqual(d['dist_km'], km, delta=0.2)

    def test_level_scores(self):
        for lv, exp in (('全国重点', 1.00), ('省级', 0.70), ('市级', 0.50), ('县级', 0.35),
                        ('国家级', 1.00), ('省保', 0.70), ('市保', 0.50)):
            _, d = self._score(mk_site(1, km_east=0.5, level=lv))
            self.assertAlmostEqual(d['level'], exp, places=9, msg=lv)

    def test_info_completeness(self):
        # 无简介 + 模糊坐标：资料完整度 = 0.4*0.6 + 0.5*0.4 = 0.44
        s = mk_site(1, km_east=0.5, has_intro=False, precise=False)
        p, d = self._score(s)
        self.assertAlmostEqual(d['info'], 0.44, places=9)
        self.assertAlmostEqual(p, 0.44 * 0.30 + 0.35 + 0.35, places=9)

    def test_prefer_intro_bonus(self):
        a = mk_site(1, km_east=0.5, has_intro=True)
        b = mk_site(2, km_east=0.5, has_intro=False)
        p1, d1 = self._score(a, prefer_intro=False)
        p2, d2 = self._score(a, prefer_intro=True)
        p3, d3 = self._score(b, prefer_intro=True)
        self.assertAlmostEqual(d1['intro_bonus'], 0.0)
        self.assertAlmostEqual(d2['intro_bonus'], 0.08, places=9)
        self.assertAlmostEqual(p2 - p1, 0.08, places=9)
        self.assertAlmostEqual(d3['intro_bonus'], 0.0)
        # 资料完整度不同（有简介 1.0 vs 无简介 0.64）→ 基础分差 0.36*0.30 = 0.108，再加 0.08
        self.assertAlmostEqual(p2 - p3, 0.36 * 0.30 + 0.08, places=9)

    def test_theme_bonus(self):
        a = mk_site(1, km_east=0.5, name='晋察冀边区参议会旧址')
        b = mk_site(2, km_east=0.5, name='某旧址')
        _, da = self._score(a, theme='jinchaji')
        _, db = self._score(b, theme='jinchaji')
        self.assertAlmostEqual(da['theme_bonus'], 0.12, places=9)
        self.assertAlmostEqual(db['theme_bonus'], 0.0)
        # 线路标题、主题名、原始关键词都能命中
        for theme, name in (('狼牙山五壮士线', '狼牙山五壮士纪念塔'),
                            ('白求恩与印度援华医疗队线', '白求恩手术室旧址'),
                            ('地道战线', '冉庄地道战遗址'),
                            ('冉庄', '冉庄地道战遗址'),
                            ('bethune', '柯棣华纪念地')):
            _, d = self._score(mk_site(3, km_east=0.5, name=name), theme=theme)
            self.assertAlmostEqual(d['theme_bonus'], 0.12, places=9, msg=theme)
        # 主题命中也可来自 tags / summary
        _, d = self._score(mk_site(4, km_east=0.5, name='某旧址', tags=['白求恩', '医疗'],
                                   summary='国际友人白求恩工作地'), theme='bethune')
        self.assertAlmostEqual(d['theme_bonus'], 0.12, places=9)
        # 未命中不加分
        _, d = self._score(mk_site(5, km_east=0.5, name='某旧址'), theme='jinchaji')
        self.assertAlmostEqual(d['theme_bonus'], 0.0)

    def test_interest_bonus(self):
        s = mk_site(1, km_east=0.5, name='白求恩柯棣华手术室旧址', tags=['白求恩', '手术室'])
        _, d1 = self._score(s, interests=['白求恩'])
        self.assertAlmostEqual(d1['interest_bonus'], 0.06, places=9)
        _, d2 = self._score(s, interests=['白求恩', '柯棣华'])
        self.assertAlmostEqual(d2['interest_bonus'], 0.12, places=9)
        _, d3 = self._score(s, interests=['白求恩', '柯棣华', '手术室'])
        self.assertAlmostEqual(d3['interest_bonus'], 0.12, places=9, msg='兴趣加分封顶 0.12')
        # 字符串形式（逗号/顿号/空格分隔）
        _, d4 = self._score(s, interests='白求恩、柯棣华')
        self.assertAlmostEqual(d4['interest_bonus'], 0.12, places=9)
        # 未命中
        _, d5 = self._score(s, interests=['地道战'])
        self.assertAlmostEqual(d5['interest_bonus'], 0.0)

    def test_start_county_bonus(self):
        s = mk_site(1, km_east=0.5, county='清苑区')
        _, d1 = self._score(s, start_county='清苑区')
        self.assertAlmostEqual(d1['county_bonus'], 0.08, places=9)
        _, d2 = self._score(s, start_county='莲池区')
        self.assertAlmostEqual(d2['county_bonus'], 0.0)
        _, d3 = self._score(s)
        self.assertAlmostEqual(d3['county_bonus'], 0.0)

    def test_priority_sums_all_bonuses(self):
        s = mk_site(1, km_east=0.5, county='清苑区', name='冉庄地道战遗址', has_intro=True,
                    precise=True)
        p, d = self._score(s, prefer_intro=True, theme='地道战线', interests=['地道'],
                           start_county='清苑区')
        exp = (0.30 + 0.35 + 0.35) + 0.08 + 0.12 + 0.06 + 0.08
        self.assertAlmostEqual(p, exp, places=9)
        self.assertAlmostEqual(p, d['priority'], places=9)


# ---------------------------------------------------------------------------
# C. 选点（select_sites）
# ---------------------------------------------------------------------------

class TestSelectSites(unittest.TestCase):

    def test_capacity_by_pace_and_days(self):
        cands = near_sites(12)
        for pace, per_day in (('relaxed', 3), ('normal', 5), ('packed', 7)):
            for days in (1, 2, 3):
                sel = planner.select_sites(cands, days=days, pace=pace)
                self.assertEqual(sel['capacity'], days * per_day)
                self.assertEqual(sel['max_per_day'], per_day)
                self.assertEqual(len(sel['selected']), min(12, days * per_day))
                self.assertEqual(len(sel['pool']), 12)
                self.assertEqual(sel['days'], days)

    def test_must_include_forced_and_top(self):
        cands = near_sites(8)
        # 最远的点优先级最低，但设为必去后必须置顶入选
        cands.append(mk_site(99, km_east=40.0, level='县级', has_intro=False, precise=False))
        sel = planner.select_sites(cands, days=1, pace='relaxed', must_include=[99])
        self.assertEqual(sel['selected'][0]['id'], 99)
        self.assertTrue(sel['selected'][0]['forced'])
        self.assertEqual(sel['must_ids'], {'99'})
        self.assertEqual(len(sel['selected']), 3)
        self.assertFalse(any(s['forced'] for s in sel['selected'][1:]))

    def test_must_beyond_capacity_all_selected(self):
        cands = near_sites(8)
        sel = planner.select_sites(cands, days=1, pace='relaxed',
                                   must_include=[1, 2, 3, 4, 5, 6])
        self.assertEqual(sel['capacity'], 3)
        self.assertEqual(len(sel['selected']), 6, '必去点超过容量时全部入选')
        self.assertEqual({s['id'] for s in sel['selected']}, {1, 2, 3, 4, 5, 6})
        self.assertTrue(all(s['forced'] for s in sel['selected']))

    def test_must_include_formats(self):
        cands = near_sites(4)
        for must in ([2], ['2'], (2,), {2}, '2', 2, '2,3', '2，3', [{'id': 2}],
                     [{'id': 2}, 3], '2 3'):
            sel = planner.select_sites(cands, days=1, pace='normal', must_include=must)
            self.assertEqual(sel['must_ids'], {'2'} if must in ('2', 2, [2], ['2'], (2,), {2}, [{'id': 2}])
                             else {'2', '3'}, msg='must=%r' % (must,))

    def test_level_filter(self):
        cands = [mk_site(1, km_east=0.5, level='全国重点'),
                 mk_site(2, km_east=0.6, level='省级'),
                 mk_site(3, km_east=0.7, level='全国重点'),
                 mk_site(4, km_east=0.8, level='市级'),
                 mk_site(5, km_east=0.9, level='县级')]
        for lv in ('gj', '全国重点', '国家级', True):
            sel = planner.select_sites(cands, days=1, pace='normal', level=lv)
            self.assertEqual({s['id'] for s in sel['pool']}, {1, 3}, msg=lv)
        for lv in (None, '', 'all', '全部'):
            sel = planner.select_sites(cands, days=1, pace='normal', level=lv)
            self.assertEqual({s['id'] for s in sel['pool']}, {1, 2, 3, 4, 5}, msg=lv)
        # 必去点不受级别筛选影响
        sel = planner.select_sites(cands, days=1, pace='normal', level='gj', must_include=[2])
        self.assertEqual({s['id'] for s in sel['pool']}, {1, 2, 3})
        self.assertTrue(next(s for s in sel['selected'] if s['id'] == 2)['forced'])

    def test_clean_invalid_candidates(self):
        cands = [None, 'x', {}, {'id': 1}, {'id': 2, 'lat': 0, 'lng': 0},
                 {'id': 3, 'lat': 999, 'lng': 0}, {'id': 4, 'lat': 'a', 'lng': 1},
                 {'id': 5, 'lat': 38.87, 'lng': 115.46},
                 {'id': 5, 'lat': 38.88, 'lng': 115.47}]  # 重复 id
        sel = planner.select_sites(cands, days=1, pace='normal')
        self.assertEqual([s['id'] for s in sel['pool']], [5], '重复 id 只保留第一条')
        self.assertEqual(sel['skipped'], 7)
        self.assertEqual(sel['pool'][0]['name'], '站点 5')
        self.assertEqual(sel['pool'][0]['url'], '/browse/site/5')

    def test_empty_candidates(self):
        for cands in ([], None):
            sel = planner.select_sites(cands, days=2, pace='normal')
            self.assertEqual(sel['selected'], [])
            self.assertEqual(sel['pool'], [])
            self.assertEqual(sel['capacity'], 10)

    def test_deterministic(self):
        cands = near_sites(10) + far_sites(3)
        a = planner.select_sites(cands, days=2, pace='normal')
        b = planner.select_sites(cands, days=2, pace='normal')
        self.assertEqual([s['id'] for s in a['selected']], [s['id'] for s in b['selected']])
        self.assertEqual([s['priority'] for s in a['selected']], [s['priority'] for s in b['selected']])

    def test_max_stops_per_day_override(self):
        sel = planner.select_sites(near_sites(10), days=1, pace='normal', max_stops_per_day=2)
        self.assertEqual(sel['max_per_day'], 2)
        self.assertEqual(sel['capacity'], 2)
        self.assertEqual(len(sel['selected']), 2)
        # 非法值回退节奏默认
        self.assertEqual(planner.select_sites(near_sites(3), days=1, pace='packed',
                                              max_stops_per_day=0)['max_per_day'], 7)
        self.assertEqual(planner.select_sites(near_sites(3), days=1, pace='packed',
                                              max_stops_per_day='x')['max_per_day'], 7)

    def test_theme_and_interests_affect_selection(self):
        cands = [
            mk_site(1, km_east=1.0, name='普通旧址甲'),
            mk_site(2, km_east=1.1, name='普通旧址乙'),
            mk_site(3, km_east=1.2, name='晋察冀边区参议会旧址'),
        ]
        sel = planner.select_sites(cands, days=1, pace='relaxed', theme='jinchaji')
        self.assertEqual([s['id'] for s in sel['selected']], [3, 1, 2],
                         '主题契合的站点应排到最前')
        sel2 = planner.select_sites(cands, days=1, pace='relaxed', interests=['晋察冀'])
        self.assertEqual(sel2['selected'][0]['id'], 3)


# ---------------------------------------------------------------------------
# D. 计划不变量（多场景）
# ---------------------------------------------------------------------------

class TestPlanInvariants(unittest.TestCase):

    def test_single_day_normal_near_sites(self):
        cands = near_sites(8)
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertEqual(res['config']['days'], 1)
        self.assertLessEqual(len(res['days'][0]['stops']), 5)
        self.assertGreaterEqual(len(res['days'][0]['stops']), 3)
        self.assertEqual(res['days'][0]['timeline'][0]['time'], '09:00')

    def test_days_1_2_3_5(self):
        cands = near_sites(12) + far_sites(2)
        # 容量 = days*5，先选点后分天：1 天选 5 近点；2 天选 10 近点（远点优先级低未入选，
        # K-Means 分 6+4 → 5+4=9 站）；3 天选 12 近 + 2 远 → 5+5+2=12；5 天全选 → 3×4+2=14
        expect_total = {1: 5, 2: 9, 3: 12, 5: 14}
        for days, exp in expect_total.items():
            res = planner.plan(cands, days=days, pace='normal', start_time='09:00',
                               end_time='18:00')
            assert_plan_invariants(self, res, candidates=cands, req_days=days)
            self.assertEqual(res['summary']['stops'], exp, 'days=%d 应排入 %d 站' % (days, exp))
            self.assertEqual(len(res['days']), days)
            if days == 5:
                self.assertEqual(res['summary']['days_with_stops'], 5)

    def test_days_clamped_and_warned(self):
        cands = near_sites(3)
        res0 = planner.plan(cands, days=0)
        assert_plan_invariants(self, res0, candidates=cands, req_days=1)
        self.assertTrue(any('天数超出 1–5 天范围' in w for w in res0['warnings']))
        res9 = planner.plan(cands, days=9)
        assert_plan_invariants(self, res9, candidates=cands, req_days=5)
        self.assertTrue(any('已按 5 天规划' in w for w in res9['warnings']))
        resb = planner.plan(cands, days='abc')
        assert_plan_invariants(self, resb, candidates=cands, req_days=1)
        resn = planner.plan(cands, days=None)
        assert_plan_invariants(self, resn, candidates=cands, req_days=1)

    def test_paces(self):
        cands = near_sites(12, radius_km=2.0)
        for pace, lo, hi in (('relaxed', 2, 3), ('normal', 3, 5), ('packed', 4, 7)):
            res = planner.plan(cands, days=1, pace=pace, start_time='09:00', end_time='18:00')
            assert_plan_invariants(self, res, candidates=cands, req_days=1, pace=pace)
            n = len(res['days'][0]['stops'])
            self.assertGreaterEqual(n, lo, '%s 1 天至少 %d 站' % (pace, lo))
            self.assertLessEqual(n, hi, '%s 1 天最多 %d 站' % (pace, hi))
            self.assertEqual(res['config']['pace_label'], planner.PACES[pace]['label'])

    def test_unknown_pace_mode_fallback(self):
        cands = near_sites(6)
        res = planner.plan(cands, days=1, pace='turbo', mode='flying')
        assert_plan_invariants(self, res, candidates=cands, req_days=1,
                               pace='normal', mode='driving')
        self.assertEqual(res['config']['pace'], 'normal')
        self.assertEqual(res['config']['mode'], 'driving')

    def test_max_stops_per_day(self):
        cands = near_sites(10)
        res = planner.plan(cands, days=2, pace='packed', max_stops_per_day=2)
        assert_plan_invariants(self, res, candidates=cands, req_days=2, max_per_day=2)
        for d in res['days']:
            self.assertLessEqual(len(d['stops']), 2)

    def test_far_and_near_never_mixed(self):
        cands = near_sites(4) + far_sites(2)
        res = planner.plan(cands, days=2, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=2)
        kinds = []
        for d in res['days']:
            far = [planner.haversine(GOV, s) > planner.FAR_KM for s in d['stops']]
            self.assertTrue(far, '每天应有站点')
            self.assertEqual(len(set(far)), 1)
            kinds.append('far' if far[0] else 'near')
        self.assertEqual(sorted(kinds), ['far', 'near'], '远郊与城区各占一天')
        self.assertEqual(res['summary']['stops'], 6)

    def test_far_three_days_order(self):
        cands = near_sites(6) + far_sites(2)
        res = planner.plan(cands, days=3, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=3)
        self.assertEqual(res['summary']['stops'], 8)
        # 每天按离起点最近排序 → 远郊天排在最后
        self.assertEqual(res['days'][2]['stops'][0]['county'], '莲池区')
        self.assertTrue(all(planner.haversine(GOV, s) > planner.FAR_KM
                            for s in res['days'][2]['stops']))

    def test_walking_mode(self):
        cands = near_sites(6, radius_km=1.0)
        drive = planner.plan(cands, days=1, pace='normal', mode='driving')
        walk = planner.plan(cands, days=1, pace='normal', mode='walking')
        assert_plan_invariants(self, drive, candidates=cands, req_days=1, mode='driving')
        assert_plan_invariants(self, walk, candidates=cands, req_days=1, mode='walking')
        self.assertEqual(walk['config']['mode'], 'walking')
        # 每站 travel_min 与「上一站→本站 km + 方式」自洽（已在 invariants 校验），且步行速度 4.5 < 驾车 45
        prev = GOV
        for s in walk['days'][0]['stops']:
            self.assertEqual(s['travel_min'],
                             planner.travel_min(planner.travel_km(prev, s), 'walking'))
            prev = s
        self.assertGreater(planner.travel_min(5.0, 'walking'),
                           planner.travel_min(5.0, 'driving'),
                           '同样里程步行耗时应大于驾车')
        self.assertGreaterEqual(len(drive['days'][0]['stops']),
                                len(walk['days'][0]['stops']),
                                '步行更慢，排入站数不应多于驾车')
        # 步行停车时间为 0：0 距离处 travel_min = 0
        self.assertEqual(planner.travel_min(0.0, 'walking'), 0)

    def test_walking_over_12km_warning(self):
        # 4 个站点沿东向 3/6/9/12km 排开：总里程 4*4.05 ≈ 16.2km > 12km
        cands = [mk_site(i + 1, km_east=3.0 * (i + 1)) for i in range(4)]
        res = planner.plan(cands, days=1, pace='normal', mode='walking',
                           start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1, mode='walking')
        self.assertGreater(res['summary']['total_km'], 12.0)
        self.assertTrue(any('全程步行' in w and '12 km' in w for w in res['warnings']),
                        res['warnings'])
        self.assertTrue(any('步行' in w and '12 km' in w for w in res['days'][0]['warnings']))

    def test_deterministic_output(self):
        cands = near_sites(10) + far_sites(2)
        a = planner.plan(cands, days=3, pace='normal', theme='jinchaji')
        b = planner.plan(cands, days=3, pace='normal', theme='jinchaji')
        self.assertEqual(json.dumps(a, sort_keys=True, ensure_ascii=False),
                         json.dumps(b, sort_keys=True, ensure_ascii=False))


# ---------------------------------------------------------------------------
# E. 边界：时间、必去、开放时间、空候选
# ---------------------------------------------------------------------------

class TestBoundaries(unittest.TestCase):

    def test_invalid_time_raises(self):
        cands = near_sites(3)
        for st, et in (('18:00', '09:00'), ('09:00', '09:00'), ('25:00', '18:00'),
                       ('09:00', 'abc'), ('09:60', '18:00'), ('', '18:00')):
            with self.assertRaises(ValueError, msg='%s-%s 应抛 ValueError' % (st, et)) as ctx:
                planner.plan(cands, days=1, start_time=st, end_time=et)
            self.assertIn('时间', str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            planner.plan(cands, days=1, start_time='18:00', end_time='09:00')
        self.assertIn('结束时间', str(ctx.exception))
        self.assertIn('晚于', str(ctx.exception))

    def test_valid_boundary_times(self):
        cands = near_sites(2, radius_km=0.5)
        res = planner.plan(cands, days=1, start_time='09:00', end_time='24:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        res2 = planner.plan(cands, days=1, start_time='09:00', end_time='09:01')
        assert_plan_invariants(self, res2, candidates=cands, req_days=1)
        self.assertEqual(res2['days'][0]['stops'], [])

    def test_empty_candidates(self):
        for cands in ([], None):
            res = planner.plan(cands, days=1)
            assert_plan_invariants(self, res, candidates=[], req_days=1)
            self.assertEqual(res['summary']['stops'], 0)
            self.assertEqual(res['summary']['candidates'], 0)
            self.assertEqual(res['summary']['unplanned'], 0)
            self.assertEqual(res['suggestions'], [])
            self.assertEqual(res['unplanned'], [])
            self.assertTrue(any('第 1 天未排入任何站点' in w for w in res['warnings']))
        res3 = planner.plan([], days=3)
        assert_plan_invariants(self, res3, candidates=[], req_days=3)
        self.assertEqual(len(res3['days']), 3)
        for d in res3['days']:
            self.assertEqual(d['stops'], [])
            self.assertEqual(d['timeline'][0]['kind'], 'start')

    def test_must_over_budget(self):
        # 09:00–11:00 只够 1 站（0.5km：9 分钟车程 + 60 分钟停留 + 8 分钟停车）
        cands = near_sites(4, radius_km=0.6)
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='11:00',
                           must_include=[1, 2, 3, 4])
        assert_plan_invariants(self, res, candidates=cands, req_days=1,
                               start_time='09:00', end_time='11:00')
        self.assertEqual(len(res['days'][0]['stops']), 1)
        self.assertTrue(res['days'][0]['stops'][0]['forced'])
        up = {u['id']: u for u in res['unplanned']}
        self.assertEqual(set(up.keys()), {2, 3, 4})
        for i in (2, 3, 4):
            self.assertIn('必去点', up[i]['reason'])
            self.assertTrue(any(('必去点「%s」未能排入' % up[i]['name']) in w
                                for w in res['warnings']), res['warnings'])
        self.assertLessEqual(planner.parse_time(res['days'][0]['totals']['end_time']),
                             planner.parse_time('11:00'))

    def test_must_not_in_candidates(self):
        cands = near_sites(3)
        res = planner.plan(cands, days=1, must_include=[999, 1])
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertTrue(any('必去点编号 999 不在候选范围内' in w for w in res['warnings']),
                        res['warnings'])
        self.assertIn(1, [s['id'] for s in res['days'][0]['stops']])

    def test_must_forced_and_priority_top(self):
        cands = near_sites(6)
        low = mk_site(77, km_east=40.0, level='县级', has_intro=False, precise=False)
        cands.append(low)
        res = planner.plan(cands, days=1, pace='relaxed', start_time='09:00', end_time='18:00',
                           must_include=[77])
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='relaxed')
        stops = res['days'][0]['stops']
        self.assertEqual(len(stops), 3)
        forced = [s for s in stops if s['forced']]
        self.assertEqual([s['id'] for s in forced], [77], '必去点必须排入且标记 forced')
        self.assertTrue(all(not s['forced'] for s in stops if s['id'] != 77))

    def test_open_time_window_wait_closed_and_too_short(self):
        cands = [
            mk_site(1, km_east=0.5),
            mk_site(2, km_east=1.0, open_time='13:00-17:00'),
            mk_site(3, km_east=1.5, open_time='全天关闭'),
            mk_site(4, km_east=2.0, open_time='09:00-09:30'),
            mk_site(5, km_east=2.5, open_time='周一闭馆'),
            mk_site(6, km_east=3.0, open_time='08:00-17:00'),
        ]
        res = planner.plan(cands, days=1, pace='packed', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='packed')
        stops = res['days'][0]['stops']
        ids = [s['id'] for s in stops]
        self.assertNotIn(3, ids, '全天关闭站点不得排入')
        self.assertNotIn(5, ids, '周一闭馆站点不得排入')
        self.assertNotIn(4, ids, '窗口过短的站点不得排入')
        self.assertIn(1, ids)
        self.assertIn(2, ids)
        s2 = next(s for s in stops if s['id'] == 2)
        self.assertEqual(s2['arrive'], '13:00', '早到必须等到开放时间 13:00')
        self.assertEqual(s2['leave'], '14:00')
        s6 = next(s for s in stops if s['id'] == 6)
        self.assertGreaterEqual(planner.parse_time(s6['arrive']), planner.parse_time('08:00'))
        self.assertLessEqual(planner.parse_time(s6['leave']), planner.parse_time('17:00'))
        up = {u['id']: u for u in res['unplanned']}
        self.assertIn('关闭', up[3]['reason'])
        self.assertIn('关闭', up[5]['reason'])

    def test_stay_override(self):
        cands = [mk_site(1, km_east=0.5, stay=15), mk_site(2, km_east=1.0, stay=120),
                 mk_site(3, km_east=1.5, level='县级')]
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        by = {s['id']: s for s in res['days'][0]['stops']}
        self.assertEqual(by[1]['stay'], 30, 'stay<30 必须抬到 30')
        self.assertEqual(by[2]['stay'], 120)
        self.assertEqual(by[3]['stay'], 30, '县级默认停留 30 分钟')

    def test_tight_budget_one_stop(self):
        cands = near_sites(6, radius_km=0.5)
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='11:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1,
                               start_time='09:00', end_time='11:00')
        self.assertEqual(len(res['days'][0]['stops']), 1)
        self.assertEqual(res['days'][0]['totals']['over_budget'], False)
        self.assertLessEqual(planner.parse_time(res['days'][0]['totals']['end_time']),
                             planner.parse_time('11:00'))

    def test_duplicate_ids_dedup(self):
        a = mk_site(1, km_east=0.5)
        b = mk_site(1, km_east=5.0)
        c = mk_site(2, km_east=0.6)
        res = planner.plan([a, b, c], days=1, pace='normal')
        assert_plan_invariants(self, res, candidates=[a, c], req_days=1)
        ids = [s['id'] for s in res['days'][0]['stops']]
        self.assertEqual(ids.count(1), 1)
        self.assertEqual(res['summary']['candidates'], 2)

    def test_invalid_candidates_skipped_with_warning(self):
        cands = [None, 'x', {}, {'id': 1}, {'id': 2, 'lat': 0, 'lng': 0},
                 {'id': 3, 'lat': 999, 'lng': 0}, {'id': 4, 'lat': 'a', 'lng': 1},
                 mk_site(5, km_east=0.5)]
        res = planner.plan(cands, days=1, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertEqual(res['summary']['candidates'], 1)
        self.assertEqual(res['days'][0]['stops'][0]['id'], 5)
        self.assertTrue(any('已忽略 7 条无效候选' in w for w in res['warnings']), res['warnings'])

    def test_origin_variants(self):
        cands = near_sites(3, radius_km=0.6)
        for origin, key, name in ((None, 'gov', '保定市人民政府'),
                                  ('gov', 'gov', '保定市人民政府'),
                                  ('east', 'east', '保定东站'),
                                  ('station', 'station', '保定站'),
                                  ('zhili', 'zhili', '直隶总督署'),
                                  (planner.ORIGINS[1], 'east', '保定东站'),
                                  ({'name': '自定义起点', 'lat': 38.90, 'lng': 115.50},
                                   'custom', '自定义起点'),
                                  ({'key': 'zhili'}, 'zhili', '直隶总督署')):
            res = planner.plan(cands, days=1, origin=origin)
            assert_plan_invariants(self, res, candidates=cands, req_days=1, origin=origin)
            self.assertEqual(res['config']['origin_key'], key)
            self.assertEqual(res['config']['origin_name'], name)
        for bad in ('bogus', {'lat': 'x', 'lng': 1}, {'lat': 999, 'lng': 0}, 123):
            with self.assertRaises(ValueError):
                planner.plan(cands, days=1, origin=bad)

    def test_days_five_with_few_sites_empty_day_warnings(self):
        cands = near_sites(2, radius_km=0.5)
        res = planner.plan(cands, days=5, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=5)
        self.assertEqual(len(res['days']), 5)
        empty = [d['day'] for d in res['days'] if not d['stops']]
        self.assertTrue(empty, '站点不足时应出现空天（不静默缩水）')
        for d in empty:
            self.assertTrue(any(('第 %d 天未排入任何站点' % d) in w for w in res['warnings']),
                            '空天 %d 必须有 warning' % d)

    def test_candidate_insufficient_warning(self):
        cands = near_sites(2, radius_km=0.5)
        res = planner.plan(cands, days=2, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=2)
        self.assertTrue(any('可排候选仅 2 处' in w for w in res['warnings']), res['warnings'])

    def test_unplanned_reasons(self):
        # 1 天 normal（容量 5）：6 个候选，其中 1 个（id=6，全国重点）窗口不可用
        cands = [mk_site(i, km_east=0.5 + 0.1 * i, level='省级') for i in range(1, 6)]
        cands.append(mk_site(6, km_east=1.5, level='全国重点', open_time='09:00-09:10'))
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        up = {u['id']: u for u in res['unplanned']}
        self.assertEqual(set(up.keys()), {5, 6})
        self.assertIn('已入选', up[6]['reason'], 'id=6 已入选但窗口不可用')
        self.assertIn('未入选', up[5]['reason'], 'id=5 未入选（容量不足）')
        self.assertTrue(any('共 2 处候选未排入行程' in w for w in res['warnings']))

    def test_fuzzy_coords_warning(self):
        cands = [mk_site(1, km_east=0.5, precise=False), mk_site(2, km_east=0.8, precise=True)]
        res = planner.plan(cands, days=1, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertTrue(any('坐标仅到县区' in w for w in res['warnings']), res['warnings'])
        self.assertTrue(any('坐标仅到县区' in w for w in res['days'][0]['warnings']))
        by = {s['id']: s for s in res['days'][0]['stops']}
        self.assertFalse(by[1]['precise'])
        self.assertTrue(by[2]['precise'])

    def test_long_distance_warnings(self):
        # 北 70km + 南 70km：单日约 241km，触发 120km 日告警与 240km 全程告警
        cands = [mk_site(1, km_north=70.0), mk_site(2, km_north=-70.0)]
        res = planner.plan(cands, days=1, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertGreater(res['summary']['total_km'], 240.0)
        self.assertTrue(any('超过 120 km' in w for w in res['warnings']), res['warnings'])
        self.assertTrue(any('超过 240 km' in w for w in res['warnings']), res['warnings'])

    def test_no_open_time_no_closed_judgement(self):
        # 没有 open_time 字段：不做闭馆判断，所有站点可排
        cands = near_sites(3, radius_km=0.6)
        res = planner.plan(cands, days=1, pace='normal')
        self.assertEqual(res['summary']['stops'], 3)
        self.assertIn(OPEN_REMINDER, res['warnings'])


# ---------------------------------------------------------------------------
# F. 主题 / 兴趣 / 县区 / 级别 与选点联动
# ---------------------------------------------------------------------------

class TestThemeInterests(unittest.TestCase):

    def test_theme_key_and_title_selection(self):
        cands = [
            mk_site(1, km_east=1.0, name='普通旧址甲'),
            mk_site(2, km_east=1.1, name='普通旧址乙'),
            mk_site(3, km_east=1.2, name='普通旧址丙'),
            mk_site(4, km_east=1.3, name='狼牙山五壮士纪念塔'),
        ]
        for theme in ('langyashan', '狼牙山五壮士线', '山地战斗', '狼牙山'):
            res = planner.plan(cands, days=1, pace='relaxed', theme=theme)
            assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='relaxed')
            ids = [s['id'] for s in res['days'][0]['stops']]
            self.assertIn(4, ids, 'theme=%s 应把狼牙山站点排入' % theme)
            sel = planner.select_sites(cands, days=1, pace='relaxed', theme=theme)
            self.assertEqual(sel['selected'][0]['id'], 4,
                             'theme=%s 选点打分应把主题站点排在最前' % theme)

    def test_interests_selection(self):
        cands = [
            mk_site(1, km_east=1.0, name='普通旧址甲'),
            mk_site(2, km_east=1.1, name='普通旧址乙'),
            mk_site(3, km_east=1.2, name='普通旧址丙'),
            mk_site(4, km_east=1.3, name='白求恩手术室旧址'),
        ]
        res = planner.plan(cands, days=1, pace='relaxed', interests=['白求恩', '手术室'])
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='relaxed')
        ids = [s['id'] for s in res['days'][0]['stops']]
        self.assertIn(4, ids)
        sel = planner.select_sites(cands, days=1, pace='relaxed', interests=['白求恩', '手术室'])
        self.assertEqual(sel['selected'][0]['id'], 4)

    def test_start_county_selection(self):
        cands = [
            mk_site(1, km_east=1.0, county='莲池区'),
            mk_site(2, km_east=1.1, county='莲池区'),
            mk_site(3, km_east=1.2, county='莲池区'),
            mk_site(4, km_east=1.3, county='清苑区'),
        ]
        res = planner.plan(cands, days=1, pace='relaxed', start_county='清苑区')
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='relaxed')
        ids = [s['id'] for s in res['days'][0]['stops']]
        self.assertIn(4, ids)
        sel = planner.select_sites(cands, days=1, pace='relaxed', start_county='清苑区')
        self.assertEqual(sel['selected'][0]['id'], 4)

    def test_level_filter_in_plan(self):
        cands = [mk_site(1, km_east=0.5, level='全国重点'),
                 mk_site(2, km_east=0.6, level='省级'),
                 mk_site(3, km_east=0.7, level='全国重点'),
                 mk_site(4, km_east=0.8, level='市级'),
                 mk_site(5, km_east=0.9, level='县级')]
        res = planner.plan(cands, days=1, pace='normal', level='gj')
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pool_ids=[1, 3])
        self.assertEqual(res['summary']['candidates'], 2)
        self.assertTrue(all(s['level_short'] == '全国重点' for s in res['days'][0]['stops']))
        # 必去点不受 level 过滤
        res2 = planner.plan(cands, days=1, pace='normal', level='gj', must_include=[2])
        assert_plan_invariants(self, res2, candidates=cands, req_days=1, pool_ids=[1, 2, 3])
        self.assertIn(2, [s['id'] for s in res2['days'][0]['stops']])

    def test_prefer_intro_selection(self):
        # 3 个有简介站点在 28–29km（基础分 0.8775，+0.08=0.9575）；
        # 2 个无简介站点在 3km（0.64*0.30+0.35+0.35=0.892）
        # → prefer_intro=False 选入 2 个无简介 + 1 个有简介；True 时 3 个有简介全部入选
        cands = [mk_site(1, km_east=28.0, has_intro=True),
                 mk_site(2, km_east=28.5, has_intro=True),
                 mk_site(3, km_east=29.0, has_intro=True),
                 mk_site(4, km_east=3.0, has_intro=False),
                 mk_site(5, km_east=3.2, has_intro=False)]
        res = planner.plan(cands, days=1, pace='relaxed', prefer_intro=True)
        assert_plan_invariants(self, res, candidates=cands, req_days=1, pace='relaxed')
        self.assertTrue(res['config']['prefer_intro'])
        ids = {s['id'] for s in res['days'][0]['stops']}
        self.assertEqual(ids, {1, 2, 3}, '优先有简介时 3 个有简介站点应全部入选')
        res2 = planner.plan(cands, days=1, pace='relaxed', prefer_intro=False)
        assert_plan_invariants(self, res2, candidates=cands, req_days=1, pace='relaxed')
        self.assertFalse(res2['config']['prefer_intro'])
        ids2 = {s['id'] for s in res2['days'][0]['stops']}
        self.assertEqual(ids2, {1, 4, 5}, '不优先时更近的无简介站点应挤掉部分有简介站点')

    def test_stop_level_normalized_and_url(self):
        cands = [mk_site(1, km_east=0.5, level='国家级'),
                 mk_site(2, km_east=0.8, level='省保'),
                 mk_site(3, km_east=1.0, level='市保'),
                 mk_site(4, km_east=1.2, level='县保'),
                 mk_site(5, km_east=1.4, level='省级', url='/custom/5')]
        res = planner.plan(cands, days=1, pace='normal')
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        by = {s['id']: s for s in res['days'][0]['stops']}
        self.assertEqual(by[1]['level_short'], '全国重点')
        self.assertEqual(by[2]['level_short'], '省级')
        self.assertEqual(by[3]['level_short'], '市级')
        self.assertEqual(by[4]['level_short'], '县级')
        self.assertEqual(by[5]['url'], '/custom/5')
        self.assertEqual(by[1]['url'], '/browse/site/1')


# ---------------------------------------------------------------------------
# G. 补位建议与微调（refine_plan / 2-opt）
# ---------------------------------------------------------------------------

class TestSuggestionsAndRefine(unittest.TestCase):

    def test_suggestion_for_insertable_unplanned_far_site(self):
        # 2 天 normal（容量 10）：6 个近点（优先级高）+ 5 个远郊点（70km，互相 1.2km）
        # → 入选 6 近 + 4 远；近点天排 5 站（1 近点未排入），远郊天排 4 站（还有 1 个名额）
        # → 第 5 个远郊点（未入选）可插入第 2 天 → 生成 1 条补位建议
        near = near_sites(6, radius_km=1.5)
        far = far_sites(5, prefix=101, km=70.0)
        cands = near + far
        res = planner.plan(cands, days=2, pace='normal', start_time='09:00', end_time='18:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=2)
        self.assertEqual(res['summary']['stops'], 9)
        self.assertEqual(len(res['suggestions']), 1, res['suggestions'])
        sug = res['suggestions'][0]
        self.assertEqual(sug['site_id'], 105)
        self.assertEqual(sug['day'], 2)
        self.assertGreater(sug['extra_min'], 0)
        self.assertLessEqual(sug['extra_km'], 3.0)
        self.assertIn('第 2 天', sug['reason'])
        self.assertIn(105, [u['id'] for u in res['unplanned']])

    def test_suggestion_cap_five_and_scan_limit(self):
        cands = near_sites(4, radius_km=0.8)
        dps = planner.build_days(cands, days=1, pace='normal', start_time='09:00',
                                 end_time='18:00')
        self.assertEqual(len(dps[0]['stops']), 4)
        extra = near_sites(8, prefix=50, radius_km=0.8)
        for s in extra:
            s['priority'] = 0.5
            s['dist_km'] = 1.0
        out = planner.refine_plan(dps, unplanned_sites=extra, max_suggestions=5, scan_limit=12)
        sug = out['suggestions']
        self.assertEqual(len(sug), 5, '补位建议最多 5 条')
        self.assertEqual(len({x['site_id'] for x in sug}), 5)
        scheduled = {s['id'] for s in out['days'][0]['stops']}
        for x in sug:
            self.assertNotIn(x['site_id'], scheduled, '补位建议只能针对未排入站点')
            self.assertEqual(x['day'], 1)
            self.assertGreaterEqual(x['extra_min'], 0)
        out2 = planner.refine_plan(dps, unplanned_sites=extra, max_suggestions=2, scan_limit=12)
        self.assertEqual(len(out2['suggestions']), 2)
        # 扫描上限：只扫描 1 个候选 → 最多 1 条
        out3 = planner.refine_plan(dps, unplanned_sites=extra, max_suggestions=5, scan_limit=1)
        self.assertLessEqual(len(out3['suggestions']), 1)
        # 不传未排入 → 无建议
        self.assertEqual(planner.refine_plan(dps, [])['suggestions'], [])

    def test_refine_removes_over_budget_non_forced(self):
        cands = near_sites(4, radius_km=0.6)
        dps = planner.build_days(cands, days=1, pace='normal', start_time='09:00',
                                 end_time='18:00')
        self.assertEqual(len(dps[0]['stops']), 4)
        dp = dps[0]
        dp['end_min'] = 700  # 11:40：4 站超时，删到 2 站后末站 11:18 ≤ 11:40
        planner._rebuild_day(dp)
        self.assertTrue(dp['totals']['over_budget'])
        out = planner.refine_plan(dps, unplanned_sites=[])
        dp = out['days'][0]
        self.assertEqual(len(dp['stops']), 2, '超预算删点（最多 2 轮）后应剩 2 站')
        self.assertFalse(dp['totals']['over_budget'])
        self.assertLessEqual(planner.parse_time(dp['totals']['end_time']),
                             planner.parse_time('11:40'))
        # 重建后时间线自洽：无幽灵车程、move.time == stop.arrive
        tl = dp['timeline']
        for i, row in enumerate(tl):
            if row['kind'] == 'move':
                self.assertEqual(tl[i + 1]['kind'], 'stop')
                self.assertEqual(row['time'], tl[i + 1]['arrive'])
        self.assertEqual(len(dp['stops']), sum(1 for r in tl if r['kind'] == 'stop'))

    def test_refine_protects_forced_site(self):
        cands = near_sites(4, radius_km=0.6)
        for s in cands:
            s['priority'] = 0.9
            s['dist_km'] = 0.5
        cands[0]['priority'] = 0.1   # 最低优先级，但设为必去
        cands[0]['forced'] = True
        dps = planner.build_days(cands, days=1, pace='normal', start_time='09:00',
                                 end_time='18:00')
        dp = dps[0]
        self.assertEqual(len(dp['stops']), 4)
        dp['end_min'] = 700
        planner._rebuild_day(dp)
        out = planner.refine_plan(dps, unplanned_sites=[])
        dp = out['days'][0]
        self.assertEqual(len(dp['stops']), 2)
        ids = [s['id'] for s in dp['stops']]
        self.assertIn(cands[0]['id'], ids, '必去点即使优先级最低也不能被超预算删点删除')
        self.assertFalse(dp['totals']['over_budget'])

    def test_two_opt_shortens_route(self):
        a = mk_site(1, km_east=5.0)
        b = mk_site(2, km_east=6.0)
        c = mk_site(3, km_east=-0.5)
        dps = planner.build_days([a, b, c], days=1, pace='normal', start_time='09:00',
                                 end_time='18:00')
        dp = dps[0]
        # 人为给出一个明显绕路的顺序：A → C → B
        dp['order'] = [a, c, b]
        planner._rebuild_day(dp)
        old_km = dp['totals']['km']
        planner._two_opt(dp)
        new_km = dp['totals']['km']
        self.assertLess(new_km, old_km, '2-opt 应缩短当天总里程')
        self.assertEqual(len(dp['stops']), 3, '2-opt 不得丢站')
        self.assertEqual({s['id'] for s in dp['stops']}, {1, 2, 3})
        # 时间线自洽
        t = planner.parse_time('09:00')
        prev = GOV
        for s in dp['stops']:
            tmin = planner.travel_min(planner.travel_km(prev, s), 'driving')
            self.assertEqual(planner.parse_time(s['arrive']), t + tmin)
            self.assertEqual(planner.parse_time(s['leave']),
                             planner.parse_time(s['arrive']) + s['stay'])
            t = planner.parse_time(s['leave'])
            prev = s
        self.assertAlmostEqual(new_km, round(sum(s['km_from_prev'] for s in dp['stops']), 1),
                               places=6)

    def test_suggestions_never_scheduled(self):
        near = near_sites(6, radius_km=1.5)
        far = far_sites(5, prefix=101, km=70.0)
        cands = near + far
        res = planner.plan(cands, days=2, pace='normal')
        scheduled = {s['id'] for d in res['days'] for s in d['stops']}
        for x in res['suggestions']:
            self.assertNotIn(x['site_id'], scheduled)


# ---------------------------------------------------------------------------
# H. 兼容入口 plan_trip（hours / theme / interests / must_sites / start_county）
# ---------------------------------------------------------------------------

class TestPlanTrip(unittest.TestCase):

    def test_plan_trip_hours_and_signature(self):
        cands = near_sites(6, radius_km=1.2) + far_sites(2, prefix=101, km=70.0)
        res = planner.plan_trip(cands, days=2, hours=9, mode='driving', theme='jinchaji',
                                interests=['白求恩'], must_sites=[1], start_county='莲池区',
                                origin=planner.ORIGINS[1], level=None, prefer_intro=True,
                                max_stops_per_day=None)
        assert_plan_invariants(self, res, candidates=cands, req_days=2,
                               origin=planner.ORIGINS[1], start_time='09:00', end_time='18:00',
                               pace='normal', mode='driving')
        self.assertEqual(res['config']['origin_key'], 'east')
        self.assertIn(1, [s['id'] for d in res['days'] for s in d['stops']])
        self.assertTrue(res['config']['prefer_intro'])

    def test_plan_trip_hours_range_and_override(self):
        cands = near_sites(3, radius_km=0.6)
        res = planner.plan_trip(cands, days=1, hours='09:00-17:00')
        assert_plan_invariants(self, res, candidates=cands, req_days=1,
                               start_time='09:00', end_time='17:00')
        res2 = planner.plan_trip(cands, days=1, hours=2)
        assert_plan_invariants(self, res2, candidates=cands, req_days=1,
                               start_time='09:00', end_time='11:00')
        res3 = planner.plan_trip(cands, days=1, hours=9, end_time='16:00')
        assert_plan_invariants(self, res3, candidates=cands, req_days=1,
                               start_time='09:00', end_time='16:00')
        res4 = planner.plan_trip(cands, days=1, hours=None)
        assert_plan_invariants(self, res4, candidates=cands, req_days=1,
                               start_time='09:00', end_time='18:00')

    def test_plan_trip_invalid_hours(self):
        cands = near_sites(2, radius_km=0.5)
        for bad in ('abc', True, [], {}):
            with self.assertRaises(ValueError):
                planner.plan_trip(cands, days=1, hours=bad)

    def test_plan_trip_must_merge(self):
        cands = near_sites(4, radius_km=0.6)
        res = planner.plan_trip(cands, days=1, hours=9, must_sites=2, must_include=[3])
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        forced = {s['id'] for s in res['days'][0]['stops'] if s['forced']}
        self.assertEqual(forced, {2, 3})

    def test_plan_trip_days_three(self):
        cands = near_sites(9, radius_km=1.5) + far_sites(3, prefix=101, km=70.0)
        res = planner.plan_trip(cands, days=3, hours=9, mode='walking')
        assert_plan_invariants(self, res, candidates=cands, req_days=3, mode='walking')
        self.assertEqual(len(res['days']), 3)


# ---------------------------------------------------------------------------
# I. 代表点（32 处）多组合冒烟 + 真实 106 点（可选）性能冒烟
# ---------------------------------------------------------------------------

class TestSmokeAndPerf(unittest.TestCase):

    def test_representative_points_matrix(self):
        cands = rep_sites()
        self.assertEqual(len(cands), 32)
        t0 = time.time()
        count = 0
        for days in (1, 2, 3, 5):
            for pace in ('relaxed', 'normal', 'packed'):
                for mode in ('driving', 'walking'):
                    res = planner.plan(cands, days=days, pace=pace, mode=mode,
                                       start_time='09:00', end_time='18:00')
                    assert_plan_invariants(self, res, candidates=cands, req_days=days,
                                           pace=pace, mode=mode)
                    count += 1
        dur = time.time() - t0
        self.assertEqual(count, 24)
        self.assertLess(dur, 10.0, '24 组代表点排程总耗时 %.2fs 过长' % dur)

    def test_representative_points_with_filters(self):
        cands = rep_sites()
        res = planner.plan(cands, days=3, pace='packed', level='gj', prefer_intro=True,
                           theme='jinchaji', interests=['晋察冀'], start_county='莲池区')
        assert_plan_invariants(self, res, candidates=cands, req_days=3, pace='packed')
        gj_ids = {c['id'] for c in cands if c['level_short'] == '全国重点'}
        self.assertEqual(res['summary']['candidates'], len(gj_ids))
        for d in res['days']:
            for s in d['stops']:
                self.assertIn(s['id'], gj_ids)

    def test_real_106_sites_perf_smoke(self):
        """真实 106 处站点（从 DB 读取，不建连接依赖：不可用时 SKIP）。"""
        try:
            from app import create_app
            from trip.service import build_candidates
            app = create_app()
            with app.app_context():
                cands = build_candidates({'scope': 'global', 'only_national': False}, None, None)
        except Exception as e:  # noqa: BLE001
            self.skipTest('数据库 / Flask 不可用，跳过真实 106 点冒烟：%r' % (e,))
        self.assertGreaterEqual(len(cands), 100, '应读取到 106 处带坐标文物')
        t0 = time.time()
        total = 0
        for days in (1, 2, 3, 5):
            for pace in ('relaxed', 'normal', 'packed'):
                res = planner.plan(cands, days=days, pace=pace, start_time='09:00',
                                   end_time='18:00')
                assert_plan_invariants(self, res, candidates=cands, req_days=days, pace=pace)
                total += res['summary']['stops']
        dur = time.time() - t0
        self.assertGreater(total, 0)
        self.assertLess(dur, 15.0, '真实 106 点 12 组排程耗时 %.2fs 过长' % dur)
        # 额外：候选模式（指定 2 处）+ 必去
        res = planner.plan(cands, days=1, pace='normal',
                           must_include=[cands[0]['id'], cands[1]['id']])
        assert_plan_invariants(self, res, candidates=cands, req_days=1)
        self.assertEqual(res['summary']['candidates'], len(cands))
        self.assertTrue(all(s['forced'] for s in res['days'][0]['stops']
                            if s['id'] in (cands[0]['id'], cands[1]['id'])))


# ---------------------------------------------------------------------------
# J. HTTP 冒烟（仅 --with-server 时运行；服务不可达则 SKIP）
# ---------------------------------------------------------------------------

def _http_checks():
    """返回 [(ok_or_None, name, detail)]；None 表示 SKIP（服务不可达）。"""
    base = os.environ.get('REDMAP_BASE', 'http://127.0.0.1:5000').rstrip('/')
    out = []
    try:
        with urllib.request.urlopen(base + '/plan/', timeout=5) as r:
            body = r.read().decode('utf-8', 'replace')
            ok = (r.status == 200 and '参观计划' in body)
            out.append((ok, 'HTTP GET /plan/ 200 且含「参观计划」', 'status=%s' % r.status))
        with urllib.request.urlopen(base + '/plan/?go=1', timeout=10) as r:
            body = r.read().decode('utf-8', 'replace')
            ok = (r.status == 200 and '参观计划' in body)
            out.append((ok, 'HTTP GET /plan/?go=1 200 且可渲染时间线', 'status=%s' % r.status))
    except Exception as e:  # noqa: BLE001
        out.append((None, 'HTTP /plan/ 冒烟', '服务不可达，跳过：%r' % (e,)))
    return out


# ---------------------------------------------------------------------------
# 运行器：逐条 [PASS]/[FAIL]，结尾固定「PASS x / FAIL y」（供 run_all.py 解析）
# ---------------------------------------------------------------------------

def _iter_tests(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            for x in _iter_tests(t):
                yield x
        else:
            yield t


def run_all_tests(verbosity=0):
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    passed = failed = skipped = 0
    failures = []
    t0 = time.time()
    for test in _iter_tests(suite):
        name = test.id().split('.', 1)[-1]
        res = unittest.TestResult()
        test(res)
        if res.skipped:
            skipped += 1
            print('[SKIP] %s —— %s' % (name, res.skipped[0][1]))
        elif res.wasSuccessful():
            passed += 1
            if verbosity >= 2:
                print('[PASS] %s' % name)
        else:
            failed += 1
            detail = ''
            if res.failures:
                detail = res.failures[0][1]
            elif res.errors:
                detail = res.errors[0][1]
            tail = [ln for ln in detail.strip().splitlines() if ln.strip()][-4:]
            print('[FAIL] %s' % name)
            for ln in tail:
                print('       | %s' % ln)
            failures.append((name, detail))
    dur = time.time() - t0
    print('-' * 70)
    print('参观计划引擎单测：%d 项用例（PASS %d / FAIL %d / SKIP %d），耗时 %.2fs'
          % (passed + failed + skipped, passed, failed, skipped, dur))
    if skipped:
        print('跳过 %d 项（真实 106 点冒烟需 DB 可用）' % skipped)
    print('PASS %d / FAIL %d' % (passed, failed))
    return passed, failed, skipped, failures


def run_http_smoke():
    results = _http_checks()
    passed = failed = skipped = 0
    for ok, name, detail in results:
        if ok is None:
            skipped += 1
            print('[SKIP] %s —— %s' % (name, detail))
        elif ok:
            passed += 1
            print('[PASS] %s' % name)
        else:
            failed += 1
            print('[FAIL] %s —— %s' % (name, detail))
    return passed, failed, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(description='参观计划引擎单元测试')
    ap.add_argument('--with-server', action='store_true',
                    help='额外运行 /plan/ HTTP 冒烟（服务不可达则 SKIP）')
    ap.add_argument('-v', '--verbose', action='count', default=0)
    args = ap.parse_args(argv)
    passed, failed, skipped, _ = run_all_tests(verbosity=args.verbose)
    if args.with_server:
        hp, hf, hs = run_http_smoke()
        passed += hp
        failed += hf
        skipped += hs
        print('PASS %d / FAIL %d' % (passed, failed))
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
