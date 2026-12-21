# -*- coding: utf-8 -*-
"""参观计划（/plan/）HTTP 集成测试：解析工作台预览 HTML 的时间线，逐条校验排程不变量。

与 tests/test_trip.py（in-process 功能流）互补：本脚本通过真实 HTTP 请求访问
/plan/?go=1，解析页面里渲染出的每一天 <ol class="trip-tl"> 时间线，验证：

  1. 无幽灵车程：每个 move 后紧跟对应 stop；stop 前必有 move；
     move.time == stop.arrive；move 的公里/分钟 == stop 的「距上一站 / travel_min」。
  2. 时间自洽：prev.leave + travel_min == arrive（误差 ≤1 分钟）；
     leave == arrive + stay；stay ≥ 30；每天末站 leave ≤ end_time；
     出发行时间 == 设置 start，且第一站 arrive == start + travel_min。
  3. 每天站数 ≤ 该节奏 max_per_day（relaxed 3 / normal 5 / packed 7）。
  4. 同一文物只出现一次（跨天去重）。
  5. 多天请求必须返回 days 个 day 块（不能静默缩水）；空天无站点且 warnings
     说明原因（「第 N 天未排入任何站点」）。
  6. 远郊（距起点 >60 km）不与城区（≤60 km）混天；远郊日有提示。
  7. suggestions 仅未排入站点且 ≤5，每条含第几天/多花分钟。
  8. 速度模型：自驾每段分钟 ≥ km/45*60 + 停车（≥ km/45*60），步行 ≥ km/4.5*60。

用法（在 D:\\redmap 下，先确保 5000 已启动或由 run_all.py --start-server 拉起）：
    .venv\\Scripts\\python.exe tests\\test_plan_timeline.py
退出码：0 全部通过；1 有失败项。
"""
import html as htmllib
import math
import os
import re
import sys

import requests

BASE = os.environ.get('REDMAP_BASE', 'http://127.0.0.1:5000').rstrip('/')
TIMEOUT = 30
RESULTS = []

# 与 trip/planner.py 的 ORIGINS / PACES / STAY_MIN 保持一致（仅作校验基准）
ORIGINS = {
    'gov': ('保定市人民政府', 38.8739, 115.4646),
    'east': ('保定东站', 38.8916, 115.5103),
    'station': ('保定站', 38.8622, 115.4879),
    'zhili': ('直隶总督署', 38.8606, 115.4896),
}
MAX_PER_DAY = {'relaxed': 3, 'normal': 5, 'packed': 7}
STAY_ALLOWED = {30, 40, 45, 60}
FAR_KM = 60.0


def check(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail))
    tag = 'PASS' if ok else 'FAIL'
    suffix = ('  -> %s' % (detail,)) if (detail != '' and detail is not None) else ''
    print('  [%s] %s%s' % (tag, name, suffix))


def to_min(hhmm):
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def haversine(lat1, lng1, lat2, lng2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def get_plan(**params):
    return requests.get(BASE + '/plan/', params=params, timeout=TIMEOUT)


def strip_tags(s):
    return htmllib.unescape(re.sub(r'<[^>]+>', '', s)).strip()


# --------------------------------------------------------------------------- 解析
DAY_RE = re.compile(
    r'<article class="trip-day" id="trip-day-(\d+)"[^>]*>(.*?)</article>', re.S)
ROW_RE = re.compile(
    r'<li class="trip-tl__row trip-tl__row--(start|move|stop)">(.*?)</li>', re.S)
START_RE = re.compile(
    r'trip-tl__time">(\d{2}:\d{2})</span>\s*<span class="trip-tl__body">从\s*<b>(.*?)</b>\s*出发', re.S)
MOVE_RE = re.compile(
    r'trip-tl__time">(\d{2}:\d{2})</span>.*?([\d.]+)\s*公里\s*·\s*约\s*(\d+)\s*分钟', re.S)
VIA_RE = re.compile(r'trip-tl__via">(.*?)\s*→\s*(.*?)</span>', re.S)
STOP_RE = re.compile(
    r'trip-tl__time">(\d{2}:\d{2})<br><em>(\d{2}:\d{2})</em>.*?'
    r'<a class="trip-tl__name" href="([^"]+)">(.*?)</a>', re.S)
STAY_RE = re.compile(r'停留\s*(\d+)\s*分钟')
KMPREV_RE = re.compile(r'距上一站\s*([\d.]+)\s*公里')


def parse_days(html):
    """把页面解析成 [{day, stops, timeline, empty, warnings, raw}]。"""
    days = []
    for m in DAY_RE.finditer(html):
        num = int(m.group(1))
        body = m.group(2)
        rows = []
        for rm in ROW_RE.finditer(body):
            kind, inner = rm.group(1), rm.group(2)
            if kind == 'start':
                sm = START_RE.search(inner)
                if not sm:
                    rows.append({'kind': 'start', 'bad': True, 'raw': strip_tags(inner)})
                    continue
                rows.append({'kind': 'start', 'time': sm.group(1),
                             'name': strip_tags(sm.group(2))})
            elif kind == 'move':
                mm = MOVE_RE.search(inner)
                vm = VIA_RE.search(inner)
                if not mm:
                    rows.append({'kind': 'move', 'bad': True, 'raw': strip_tags(inner)})
                    continue
                rows.append({
                    'kind': 'move', 'time': mm.group(1),
                    'km': float(mm.group(2)), 'min': int(mm.group(3)),
                    'from': strip_tags(vm.group(1)) if vm else '',
                    'to': strip_tags(vm.group(2)) if vm else '',
                })
            else:
                sm = STOP_RE.search(inner)
                if not sm:
                    rows.append({'kind': 'stop', 'bad': True, 'raw': strip_tags(inner)})
                    continue
                href, name = sm.group(3), strip_tags(sm.group(4))
                idm = re.search(r'/browse/site/(\d+)', href)
                stay_m = STAY_RE.search(inner)
                km_m = KMPREV_RE.search(inner)
                rows.append({
                    'kind': 'stop', 'arrive': sm.group(1), 'leave': sm.group(2),
                    'href': href, 'id': int(idm.group(1)) if idm else None,
                    'name': name,
                    'stay': int(stay_m.group(1)) if stay_m else None,
                    'km_prev': float(km_m.group(1)) if km_m else None,
                    'forced': 'tag--solid">必去' in inner,
                    'raw': strip_tags(inner),
                })
        days.append({
            'day': num,
            'rows': rows,
            'stops': [r for r in rows if r['kind'] == 'stop'],
            'moves': [r for r in rows if r['kind'] == 'move'],
            'empty': '这一天没有排入站点。' in body,
            'warn': [strip_tags(x) for x in re.findall(r'<li>(.*?)</li>', body, re.S)],
            'raw': body,
        })
    return days


# --------------------------------------------------------------------------- 不变量校验
def check_day(day, start_time, end_time, max_per_day, mode, tag):
    """校验单天时间线；返回 (ok_count, bad_list)。"""
    num = day['day']
    rows = day['rows']
    stops = day['stops']
    p = '[%s Day %d]' % (tag, num)
    bad = []

    if not rows:
        check(p + ' 时间线非空（至少出发行）', False, '空时间线')
        return bad
    # 1) 首行必须是 start 且时间 == 设置 start
    r0 = rows[0]
    check(p + ' 首行为出发行且时间 == %s' % start_time,
          r0.get('kind') == 'start' and r0.get('time') == start_time and not r0.get('bad'),
          r0.get('time') or r0.get('raw'))
    if r0.get('kind') == 'start' and r0.get('time') != start_time:
        bad.append('start_time %s != %s' % (r0.get('time'), start_time))
    origin_name = ORIGINS.get('gov', ('',))[0]
    if r0.get('kind') == 'start':
        check(p + ' 出发行含出发地名称', bool(r0.get('name')), r0.get('name'))

    # 2) 行结构：start 后只能是 (move, stop) 成对；move 后必须紧跟 stop；stop 前必须有 move
    seq_ok = True
    for i, r in enumerate(rows):
        if r.get('bad'):
            seq_ok = False
            bad.append('row%d 解析失败' % i)
            continue
        if i == 0:
            continue
        prev = rows[i - 1]
        if r['kind'] == 'move':
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            if not nxt or nxt.get('kind') != 'stop':
                seq_ok = False
                bad.append('幽灵车程：move@%s 后未紧跟 stop' % r.get('time'))
            if prev.get('kind') != 'start' and prev.get('kind') != 'stop':
                seq_ok = False
                bad.append('move@%s 前一行不是 start/stop' % r.get('time'))
        elif r['kind'] == 'stop':
            if prev.get('kind') != 'move':
                seq_ok = False
                bad.append('stop %s 前一行不是 move' % r.get('name'))
        elif r['kind'] == 'start':
            seq_ok = False
            bad.append('出现多个 start 行')
    check(p + ' 行序为 出发→(移动→到站)*，无幽灵车程', seq_ok, bad[:4])

    # 3) 逐站校验
    prev_leave_min = to_min(start_time)
    prev_name = r0.get('name', '')
    for i, st in enumerate(stops):
        move = None
        # 找到该 stop 前一行
        idx = rows.index(st)
        if idx > 0 and rows[idx - 1].get('kind') == 'move':
            move = rows[idx - 1]
        if move is None:
            bad.append('stop %s 缺 move' % st.get('name'))
            continue
        arrive = to_min(st['arrive'])
        leave = to_min(st['leave'])
        stay = st['stay']
        # move.time == stop.arrive
        check(p + ' %s move.time == stop.arrive' % st['name'],
              move['time'] == st['arrive'],
              '%s vs %s' % (move['time'], st['arrive']))
        # move 的分钟 == prev.leave + travel_min == arrive (±1)
        gap = arrive - prev_leave_min
        check(p + ' %s prev.leave(%s)+travel(%d)==arrive(%s) 误差≤1' % (
            st['name'], '%02d:%02d' % divmod(prev_leave_min, 60), move['min'], st['arrive']),
            abs(gap - move['min']) <= 1,
            'gap=%d min=%d' % (gap, move['min']))
        # leave == arrive + stay
        check(p + ' %s leave == arrive + stay' % st['name'],
              stay is not None and leave == arrive + stay,
              '%s + %s vs %s' % (st['arrive'], stay, st['leave']))
        # stay ≥ 30 且属于固定档
        check(p + ' %s stay ≥ 30（%s 分钟）' % (st['name'], stay),
              stay is not None and stay >= 30 and stay in STAY_ALLOWED,
              stay)
        # 公里一致：move.km == stop.km_prev
        if st['km_prev'] is not None:
            check(p + ' %s move 公里 == 距上一站（%.1f）' % (st['name'], st['km_prev']),
                  abs(move['km'] - st['km_prev']) <= 0.05,
                  '%s vs %s' % (move['km'], st['km_prev']))
        # move.to == stop.name；move.from == 上一站名
        check(p + ' %s move 的 from/to 与前后站一致' % st['name'],
              (not move.get('to') or move['to'] == st['name'])
              and (not move.get('from') or move['from'] == prev_name),
              '%s→%s' % (move.get('from'), move.get('to')))
        # 速度模型：move.min ≥ km/速度*60（自驾另含停车，下限仍成立）
        speed = 4.5 if mode == 'walking' else 45.0
        expect_min = move['km'] / speed * 60.0
        check(p + ' %s 用时符合速度模型（%s %.1f km → %d 分钟 ≥ %.0f）' % (
            st['name'], '步行' if mode == 'walking' else '自驾', move['km'],
            move['min'], expect_min),
            move['min'] >= expect_min - 1.0,
            move['min'])
        # 链接为 /browse/site/<id>
        check(p + ' %s 名称为指向详情页的链接' % st['name'],
              st['id'] is not None and st['href'] == '/browse/site/%s' % st['id'],
              st['href'])
        prev_leave_min = leave
        prev_name = st['name']

    # 4) 每天站数 ≤ max_per_day
    check(p + ' 站数 %d ≤ max_per_day %d' % (len(stops), max_per_day),
          len(stops) <= max_per_day, len(stops))
    # 5) 末站 leave ≤ end_time
    if stops:
        last_leave = max(to_min(s['leave']) for s in stops)
        check(p + ' 末站离开 %s ≤ end_time %s' % (
            '%02d:%02d' % divmod(last_leave, 60), end_time),
            last_leave <= to_min(end_time), last_leave)
    # 6) 当天 stop 不重复
    ids = [s['id'] for s in stops if s['id'] is not None]
    check(p + ' 当天站点不重复', len(ids) == len(set(ids)), ids)
    return bad


def parse_summary(html):
    m = re.search(r'候选池\s*(\d+)\s*处，排入\s*<b>(\d+)</b>\s*处，未排入\s*(\d+)\s*处', html)
    if not m:
        return None
    return {'candidates': int(m.group(1)), 'stops': int(m.group(2)),
            'unplanned': int(m.group(3))}


def parse_suggestions(html):
    out = []
    for m in re.finditer(r'<li class="trip-suggest__item">(.*?)</li>', html, re.S):
        body = m.group(1)
        nm = re.search(r'trip-suggest__name">(.*?)</b>', body, re.S)
        meta = re.search(r'trip-suggest__meta">(.*?)</span>', body, re.S)
        daym = re.search(r'第\s*(\d+)\s*天', meta.group(1) if meta else '')
        extra = re.search(r'约多花\s*(\d+)\s*分钟', meta.group(1) if meta else '')
        out.append({
            'name': strip_tags(nm.group(1)) if nm else '',
            'day': int(daym.group(1)) if daym else None,
            'extra_min': int(extra.group(1)) if extra else None,
            'meta': strip_tags(meta.group(1)) if meta else '',
        })
    return out


# --------------------------------------------------------------------------- 场景
def scenario_single_day():
    print('\n=== 场景 A：1 天 normal 自驾（默认出发地 gov）===')
    qs = {'go': '1', 'origin': 'gov', 'days': '1', 'start': '09:00', 'end': '18:00',
          'pace': 'normal', 'mode': 'driving'}
    r = get_plan(**qs)
    h = r.text
    check('A 预览 200', r.status_code == 200, r.status_code)
    check('A 页面含「行程预览」与 Day 1 标题', '行程预览' in h and 'Day 1 · 第 1 天' in h)
    check('A 时间线使用 <ol class="trip-tl">', '<ol class="trip-tl">' in h)
    check('A 页面含「怎么估的」「不估算费用」「名录未收录开放时间」',
          '怎么估的' in h and '不估算费用' in h and '名录未收录开放时间' in h)
    days = parse_days(h)
    check('A 解析到 1 个 day 块', len(days) == 1, len(days))
    if len(days) != 1:
        return
    day = days[0]
    check('A day 块编号为 1', day['day'] == 1, day['day'])
    check('A 至少排入 1 站', len(day['stops']) >= 1, len(day['stops']))
    check_day(day, '09:00', '18:00', MAX_PER_DAY['normal'], 'driving', 'A')
    s = parse_summary(h)
    check('A 汇总条解析成功', s is not None, s)
    if s:
        check('A 汇总排入站数 == 页面时间线站数',
              s['stops'] == len(day['stops']), (s['stops'], len(day['stops'])))
        check('A 候选池 106 处', s['candidates'] == 106, s['candidates'])
        check('A 未排入 == 候选 − 排入', s['unplanned'] == s['candidates'] - s['stops'], s)
    # 同一文物只出现一次（单天）
    ids = [st['id'] for st in day['stops']]
    check('A 同一文物只出现一次', len(ids) == len(set(ids)), ids)


def scenario_paces():
    print('\n=== 场景 B/C：三档节奏站数上限 ===')
    expect = {'relaxed': (3, 2), 'normal': (5, 3), 'packed': (7, 4)}
    for pace, (mx, mn) in expect.items():
        r = get_plan(go='1', days='1', pace=pace, mode='driving')
        days = parse_days(r.text)
        check('B %s 预览 200 且 1 个 day 块' % pace,
              r.status_code == 200 and len(days) == 1, (r.status_code, len(days)))
        if len(days) != 1:
            continue
        n = len(days[0]['stops'])
        check('B %s 站数 %d ≤ max_per_day %d 且 ≥ min_per_day %d' % (pace, n, mx, mn),
              mn <= n <= mx, n)
        check_day(days[0], '09:00', '18:00', mx, 'driving', pace)


def scenario_walking():
    print('\n=== 场景 D：步行模式 ===')
    r = get_plan(go='1', days='1', pace='normal', mode='walking')
    days = parse_days(r.text)
    check('D 步行预览 200 且 1 个 day 块', r.status_code == 200 and len(days) == 1,
          (r.status_code, len(days)))
    if len(days) != 1:
        return
    check('D 步行至少 1 站', len(days[0]['stops']) >= 1, len(days[0]['stops']))
    check_day(days[0], '09:00', '18:00', MAX_PER_DAY['normal'], 'walking', 'D')


def scenario_multi_day():
    print('\n=== 场景 E/F：2 天 / 3 天 / 5 天（不缩水、不重复、上限）===')
    cases = [
        ('2d-normal', {'go': '1', 'days': '2', 'pace': 'normal', 'mode': 'driving'}, 2, 5, 'normal'),
        ('3d-normal', {'go': '1', 'days': '3', 'pace': 'normal', 'mode': 'driving'}, 3, 5, 'normal'),
        ('5d-relaxed', {'go': '1', 'days': '5', 'pace': 'relaxed', 'mode': 'driving'}, 5, 3, 'relaxed'),
        ('4d-packed', {'go': '1', 'days': '4', 'pace': 'packed', 'mode': 'driving'}, 4, 7, 'packed'),
    ]
    all_ids = {}
    for tag, qs, want_days, mx, pace in cases:
        r = get_plan(**qs)
        h = r.text
        days = parse_days(h)
        check('E %s 预览 200' % tag, r.status_code == 200, r.status_code)
        check('E %s 返回 %d 个 day 块（不静默缩水）' % (tag, want_days),
              [d['day'] for d in days] == list(range(1, want_days + 1)),
              [d['day'] for d in days])
        if len(days) != want_days:
            continue
        s = parse_summary(h)
        total_stops = sum(len(d['stops']) for d in days)
        check('E %s 汇总排入站数 == 各天站数之和（%d）' % (tag, total_stops),
              s is not None and s['stops'] == total_stops,
              (s or {}).get('stops'))
        check('E %s 总站数 ≤ 候选池' % tag,
              s is not None and total_stops <= s['candidates'],
              (total_stops, (s or {}).get('candidates')))
        for d in days:
            check_day(d, '09:00', '18:00', mx, 'driving', tag)
        ids = [st['id'] for d in days for st in d['stops']]
        check('E %s 跨天同一文物只出现一次（%d 站）' % (tag, len(ids)),
              len(ids) == len(set(ids)), len(ids) - len(set(ids)))
        all_ids[tag] = ids
        # 空天：允许，但必须给出说明
        empty = [d['day'] for d in days if not d['stops']]
        if empty:
            check('E %s 空天均有「这一天没有排入站点。」占位' % tag,
                  all(d['empty'] for d in days if not d['stops']), empty)
            check('E %s 空天在 warnings 中说明' % tag,
                  all(('第 %d 天未排入任何站点' % n) in h for n in empty), empty)
        else:
            check('E %s 无空天（每天 ≥1 站）' % tag,
                  all(len(d['stops']) >= 1 for d in days),
                  [len(d['stops']) for d in days])

    # 5 天但只有 2 个候选：必须仍返回 5 个 day 块，3 个空天有说明
    r = get_plan(go='1', days='5', pace='relaxed', mode='driving',
                 scope='candidate', sites='10,1')
    h = r.text
    days = parse_days(h)
    check('F 5 天 2 候选预览 200', r.status_code == 200, r.status_code)
    check('F 仍返回 5 个 day 块', [d['day'] for d in days] == [1, 2, 3, 4, 5],
          [d['day'] for d in days])
    if len(days) == 5:
        empty = [d['day'] for d in days if not d['stops']]
        total = sum(len(d['stops']) for d in days)
        check('F 2 个候选最多排入 2 站', total <= 2, total)
        check('F 空天无站点行（仅出发行或空）且带空天说明',
              len(empty) >= 3 and
              all(d['empty'] or (not d['stops'] and all(r.get('kind') == 'start' for r in d['rows']))
                  for d in days if not d['stops']), empty)
        check('F 全局 warnings 说明空天原因（第 N 天未排入任何站点）',
              all(('第 %d 天未排入任何站点' % n) in h for n in empty), empty)
        check('F 提示候选少于可安排数量',
              '少于按' in h and '可安排的' in h)
        for d in days:
            check_day(d, '09:00', '18:00', 3, 'driving', 'F')


def scenario_far_near():
    print('\n=== 场景 G：远郊（>60km）不与城区（≤60km）混天 ===')
    r = get_plan(go='1', days='2', pace='normal', mode='driving', origin='gov',
                 scope='candidate', sites='13,15,25,1,2,99')
    h = r.text
    days = parse_days(h)
    check('G 预览 200 且 2 个 day 块', r.status_code == 200 and len(days) == 2,
          (r.status_code, len(days)))
    if len(days) != 2:
        return
    # 站点坐标从 /plan/sites.json 读取（与页面同源数据）
    sj = requests.get(BASE + '/plan/sites.json', timeout=TIMEOUT).json()
    items = (sj.get('data') or {}).get('items') or []
    coords = {int(i['id']): (float(i['lat']), float(i['lng'])) for i in items}
    _, olat, olng = ORIGINS['gov']
    dist = {}
    for d in days:
        for st in d['stops']:
            if st['id'] in coords:
                dist[st['id']] = haversine(olat, olng, *coords[st['id']])
    far = {sid for sid, km in dist.items() if km > FAR_KM}
    near = {sid for sid, km in dist.items() if km <= FAR_KM}
    check('G 计划中同时有远郊（>60km）与城区（≤60km）站点', bool(far) and bool(near),
          ('far', sorted(far), 'near', sorted(near)))
    mixed = []
    for d in days:
        ids = {st['id'] for st in d['stops']}
        if (ids & far) and (ids & near):
            mixed.append((d['day'], sorted(ids)))
    check('G 没有任何一天同时包含远郊与城区站点', not mixed, mixed)
    far_days = [d['day'] for d in days if {st['id'] for st in d['stops']} & far]
    check('G 远郊日有「均为远郊站点」提示',
          bool(far_days) and all(('第 %d 天均为远郊站点' % n) in h for n in far_days),
          far_days)
    for d in days:
        check_day(d, '09:00', '18:00', 5, 'driving', 'G')
    ids = [st['id'] for d in days for st in d['stops']]
    check('G 6 个候选不重复排入', len(ids) == len(set(ids)), ids)


def scenario_window_and_forced():
    print('\n=== 场景 H：自定义起止时间 ===')
    r = get_plan(go='1', days='1', start='10:30', end='16:00', pace='normal', mode='driving')
    days = parse_days(r.text)
    check('H 预览 200 且 1 个 day 块', r.status_code == 200 and len(days) == 1,
          (r.status_code, len(days)))
    if len(days) == 1:
        check('H 出发行为 10:30', days[0]['rows'][0].get('time') == '10:30',
              days[0]['rows'][0].get('time'))
        check('H 至少 1 站', len(days[0]['stops']) >= 1, len(days[0]['stops']))
        check_day(days[0], '10:30', '16:00', 5, 'driving', 'H')

    print('\n=== 场景 I：site_id 必去（候选模式）===')
    r = get_plan(go='1', days='1', pace='relaxed', mode='driving',
                 scope='candidate', sites='10,1,2', site_id='10')
    h = r.text
    days = parse_days(h)
    check('I 预览 200 且 1 个 day 块', r.status_code == 200 and len(days) == 1,
          (r.status_code, len(days)))
    if len(days) == 1:
        stops = days[0]['stops']
        ids = [st['id'] for st in stops]
        check('I 必去文物 10 已排入', 10 in ids, ids)
        st10 = next((st for st in stops if st['id'] == 10), None)
        check('I 必去文物带「必去」标签', bool(st10 and st10['forced']),
              st10 and st10['raw'][:40])
        check('I 必去文物排在第一天', 10 in ids, ids)
        check_day(days[0], '09:00', '18:00', 3, 'driving', 'I')


def scenario_suggestions():
    print('\n=== 场景 J：补位建议（≤5、仅未排入）===')
    r = get_plan(go='1', days='2', pace='normal', mode='driving')
    h = r.text
    days = parse_days(h)
    sugg = parse_suggestions(h)
    planned = {st['name'] for d in days for st in d['stops']}
    check('J 2 天 normal 预览有补位建议区块', '补位建议' in h and len(sugg) >= 1, len(sugg))
    check('J 补位建议条数 ≤ 5', len(sugg) <= 5, len(sugg))
    check('J 补位建议均不在已排入站点中',
          all(s['name'] not in planned for s in sugg),
          [s['name'] for s in sugg if s['name'] in planned])
    check('J 每条建议含第几天与约多花分钟',
          all(s['day'] in (1, 2) and (s['extra_min'] or 0) > 0 for s in sugg),
          [(s['name'], s['day'], s['extra_min']) for s in sugg])
    check('J 每条建议都有「加入候选并重排」按钮',
          h.count('加入候选并重排') == len(sugg),
          (h.count('加入候选并重排'), len(sugg)))
    s = parse_summary(h)
    if s and sugg:
        check('J 建议数 ≤ 未排入数', len(sugg) <= s['unplanned'],
              (len(sugg), s['unplanned']))


def main():
    print('=' * 74)
    print('参观计划时间线 HTTP 集成测试  base=%s' % BASE)
    print('=' * 74)
    try:
        r = requests.get(BASE + '/', timeout=TIMEOUT)
        if r.status_code != 200:
            print('站点不可用：GET / -> %s' % r.status_code)
            return 2
    except Exception as e:  # noqa: BLE001
        print('站点不可达：%r' % (e,))
        return 2

    scenario_single_day()
    scenario_paces()
    scenario_walking()
    scenario_multi_day()
    scenario_far_near()
    scenario_window_and_forced()
    scenario_suggestions()

    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    failed = len(RESULTS) - passed
    print('-' * 74)
    if failed:
        print('失败项：')
        for n, ok, d in RESULTS:
            if not ok:
                print('  - %s  -> %s' % (n, d))
    print('PASS %d / FAIL %d' % (passed, failed))
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
