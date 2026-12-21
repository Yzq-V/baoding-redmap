# -*- coding: utf-8 -*-
"""参观计划（行程规划）引擎 —— 第 5 轮「参观计划」核心算法。

三段式（参考推荐系统课程《功能与算法说明》itinerary.py v3，并适配保定 106 处红色景点）：

1. ``select_sites`` 选点打分
   ``priority = 资料完整度 * 0.30 + 级别 * 0.35 + 距离 * 0.35``；
   ``prefer_intro`` 时带简介再 +0.08；``must_include`` 置顶。
   可选扩展（默认 None，不改变 SPEC 打分）：
   - ``theme``：主题契合 +0.12（支持六条主题线路 key/标题，或任意关键词）；
   - ``interests``：每个命中的兴趣 +0.06，封顶 +0.12；
   - ``start_county``：同县 +0.08；
   - ``level``：级别筛选（``gj``/``全国重点``/``省级``…），必去点不受筛选影响；
   - ``max_stops_per_day``：覆盖节奏的每日站数上限。

2. ``build_days`` 分天 / 排程
   - 每日预算 ``end_time - start_time``，每天从起点出发；
   - 多天：远郊（距起点 >60km）与城区（≤60km）分开做地理 K-Means
     （k = 天数，容量上限 ``ceil(n/k)+1``，seed 固定 42），远郊单独占天、不与城区混天；
   - 每天按离起点最近排序为 Day1、Day2…；单天按 ``priority / 耗时`` 贪心选点，
     先排必去点；**只有校验 ``leave <= end_time``（以及开放时间窗）通过后才同时写入 move+stop**，
     杜绝「幽灵车程」；无解站点留在当天待排列表，不静默丢弃。

3. ``refine_plan`` 微调 + 补位建议
   - 超预算（> 每日预算）删当天 priority 最低的非必去站并重建时间线，最多 2 轮；
   - 2-opt 缩短当天里程（保持可行性）；
   - 未排入的必去点尝试补插到任意一天；
   - 对仍未排入的候选生成补位建议（最多 5 条，扫描上限 12 个候选）。

对外主入口（SPEC §3.3）::

    plan(candidates, origin=None, days=1, start_time='09:00', end_time='18:00',
         pace='normal', mode='driving', prefer_intro=False, must_include=None, ...)

兼容入口（第 5 轮需求中的签名）::

    plan_trip(sites, days=1, hours=9, mode='driving', theme=None, interests=None,
              must_sites=None, start_county=None, origin=None, level=None,
              prefer_intro=False, max_stops_per_day=None, start_time='09:00',
              end_time=None, pace='normal', must_include=None)

纯 Python：不 import Flask、不访问数据库、不调高德 API。
时间一律用「从 00:00 起的整数分钟」计算，输出格式化为 HH:MM，保证 km / 分钟数值自洽。
"""

import math
import random
import re

# ---------------------------------------------------------------------------
# 常量与配置（与 SPEC §3.3 保持一致）
# ---------------------------------------------------------------------------

ORIGINS = [
    {'key': 'gov', 'name': '保定市人民政府', 'lat': 38.8739, 'lng': 115.4646},
    {'key': 'east', 'name': '保定东站', 'lat': 38.8916, 'lng': 115.5103},
    {'key': 'station', 'name': '保定站', 'lat': 38.8622, 'lng': 115.4879},
    {'key': 'zhili', 'name': '直隶总督署', 'lat': 38.8606, 'lng': 115.4896},
]
_ORIGIN_MAP = {o['key']: o for o in ORIGINS}

LEVEL_SCORE = {'全国重点': 1.00, '省级': 0.70, '市级': 0.50, '县级': 0.35}
STAY_MIN = {'全国重点': 60, '省级': 45, '市级': 40, '县级': 30}
SPEED_KMH = {'driving': 45.0, 'walking': 4.5}
PARKING_MIN = {'driving': 8, 'walking': 0}
PACES = {
    'relaxed': {'key': 'relaxed', 'label': '轻松', 'desc': '每天 2–3 处，慢一点',
                'max_per_day': 3, 'min_per_day': 2},
    'normal': {'key': 'normal', 'label': '适中', 'desc': '每天 3–5 处，推荐',
               'max_per_day': 5, 'min_per_day': 3},
    'packed': {'key': 'packed', 'label': '紧凑', 'desc': '每天 4–7 处，多逛几个',
               'max_per_day': 7, 'min_per_day': 4},
}

FAR_KM = 60.0            # 远郊阈值：距起点 > 60km
MAX_DAYS = 5             # 天数夹取范围 1–5
MIN_STAY = 30            # 每站最短停留 30 分钟 = 0.5h
EARTH_R_KM = 6371.0
SUGGESTION_MAX = 5       # 补位建议最多 5 条
SUGGESTION_SCAN = 12     # 补位建议最多扫描 12 个候选

_OPEN_TIME_REMINDER = '名录未收录开放时间，出发前请确认'

# 六条主题线路（与 route/lines.py 的 key/title/theme 对应）的关键词表。
# theme 传线路 key（jinchaji 等）、线路标题或主题名都能命中；其它字符串直接当关键词。
_THEME_DEFS = [
    (('jinchaji', '晋察冀首府线', '根据地建设', '晋察冀', '根据地'),
     ('晋察冀', '边区', '根据地', '分局', '参议会', '联合大学', '日报')),
    (('daodi', '地道战线', '平原抗战', '地道', '地道战'),
     ('地道', '高蠡', '暴动', '冉庄', '平原')),
    (('bethune', '白求恩与印度援华医疗队线', '国际友人', '白求恩'),
     ('白求恩', '柯棣华', '印度', '援华', '卫生学校', '后方医院', '手术室', '战地医院')),
    (('langyashan', '狼牙山五壮士线', '山地战斗', '狼牙山'),
     ('狼牙山', '五壮士', '黄土岭', '阿部规秀', '东团堡', '团堡', '跳崖')),
    (('liufa', '留法勤工俭学与军校线', '早期革命', '留法', '军校'),
     ('留法', '勤工俭学', '军校', '育德', '师范', '二师', '布里', '第一客栈')),
    (('gankao', '党中央进京赶考线', '走向新中国', '进京赶考', '赶考'),
     ('进京', '赶考', '路居', '住宿地', '第一客栈', '西下关', '涿州')),
]

_TIME_RE = re.compile(r'^\s*(\d{1,2})\s*[:：]\s*(\d{2})\s*$')
_RANGE_RE = re.compile(
    r'(\d{1,2})\s*[:：]\s*(\d{2})\s*(?:-|–|—|~|～|至|到)\s*(\d{1,2})\s*[:：]\s*(\d{2})')
_CLOSED_WORDS = ('关闭', '不开放', '暂停', '停止开放', '闭馆')
_HOURS_RANGE_RE = re.compile(
    r'^\s*(\d{1,2}\s*[:：]\s*\d{2})\s*(?:-|–|—|~|～|至|到)\s*(\d{1,2}\s*[:：]\s*\d{2})\s*$')


# ---------------------------------------------------------------------------
# 基础工具：时间 / 距离 / 级别 / 文本匹配
# ---------------------------------------------------------------------------

def parse_time(value):
    """把 ``HH:MM``（或 0–1440 的整数分钟）解析成分钟数；非法抛 ValueError。"""
    if isinstance(value, bool):
        raise ValueError('时间格式应为 HH:MM，例如 09:00')
    if isinstance(value, (int, float)):
        m = int(round(value))
        if 0 <= m <= 1440:
            return m
        raise ValueError('时间格式应为 HH:MM，例如 09:00')
    if isinstance(value, str):
        m = _TIME_RE.match(value)
        if m:
            h = int(m.group(1))
            mi = int(m.group(2))
            if 0 <= h <= 24 and 0 <= mi < 60:
                total = h * 60 + mi
                if total <= 1440:
                    return total
        raise ValueError('时间格式应为 HH:MM，例如 09:00')
    raise ValueError('时间格式应为 HH:MM，例如 09:00')


def fmt_time(minutes):
    """把分钟数格式化为 ``HH:MM``（1440 显示为 24:00）。"""
    m = int(round(minutes))
    if m == 1440:
        return '24:00'
    if m < 0:
        m = 0
    return '%02d:%02d' % ((m // 60) % 24, m % 60)


# 内部别名，保持模块内可读性
_parse_time = parse_time
_fmt = fmt_time


def parse_window(open_time):
    """解析可选的开放时间字段。

    返回：
    - ``(open_min, close_min)``：明确的开放区间（如 ``09:00-17:00``、``全天开放`` → (0, 1440)）；
    - ``'closed'``：明确关闭（如 ``全天关闭``、``周一闭馆``，且没有明确时间区间）；
    - ``None``：没有数据 / 无法识别（不做闭馆判断）。

    修复《行程评估报告》P1-7：先匹配 HH:MM-HH:MM 区间，再判断「全天」，
    「全天关闭」不会被误当成 24 小时开放。
    """
    if open_time is None:
        return None
    s = str(open_time).strip()
    if not s:
        return None
    m = _RANGE_RE.search(s)
    if m:
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if 0 <= h1 <= 24 and 0 <= h2 <= 24 and 0 <= m1 < 60 and 0 <= m2 < 60:
            a = h1 * 60 + m1
            b = h2 * 60 + m2
            if b > a:
                return (a, b)
        return None
    if any(w in s for w in _CLOSED_WORDS):
        return 'closed'
    if '全天' in s or '24小时' in s or '24 小时' in s:
        return (0, 1440)
    return None


def _window(site):
    return parse_window(site.get('open_time'))


def haversine(a, b):
    """两点（dict 含 lat/lng，或 (lat, lng) 元组）的球面距离（km）。"""
    lat1, lng1 = _latlng(a)
    lat2, lng2 = _latlng(b)
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    x = min(1.0, max(0.0, x))
    return 2.0 * EARTH_R_KM * math.asin(math.sqrt(x))


def _latlng(p):
    if isinstance(p, dict):
        return float(p['lat']), float(p['lng'])
    return float(p[0]), float(p[1])


def _detour(km):
    """绕路系数（沿用旧 map/planner.py 参数）。"""
    if km < 5:
        return 1.35
    if km < 30:
        return 1.25
    return 1.15


def travel_km(a, b):
    """估算实际行驶/步行里程（km）：球面距离 × 绕路系数。"""
    raw = haversine(a, b)
    return raw * _detour(raw)


def travel_min(km, mode='driving'):
    """按里程估算耗时（整数分钟）：km / 速度 * 60 + 停车/接驳时间。"""
    if mode not in SPEED_KMH:
        mode = 'driving'
    return int(round(km / SPEED_KMH[mode] * 60.0 + PARKING_MIN[mode]))


def _norm_level(level):
    """把各种级别写法归一到 LEVEL_SCORE 的四个 key。"""
    if not level:
        return '县级'
    s = str(level).strip()
    if s in LEVEL_SCORE:
        return s
    low = s.lower()
    if s.startswith('全国') or low in ('gj', 'national', '国家级', '国保'):
        return '全国重点'
    if s.startswith('省') or low in ('sj', 'provincial'):
        return '省级'
    if s.startswith('市') or low in ('shi', 'city'):
        return '市级'
    if s.startswith('县') or s.startswith('区') or low in ('xj', 'county'):
        return '县级'
    return '县级'


def _level_filter(level):
    """把 level 参数转成允许的级别集合；None 表示不过滤。"""
    if level is None or level is False or level == '':
        return None
    if level is True:
        return {'全国重点'}
    if isinstance(level, (list, tuple, set)):
        out = set()
        for x in level:
            if x in (None, ''):
                continue
            out.add(_norm_level(x))
        return out or None
    s = str(level).strip()
    if not s or s.lower() in ('all', '全部'):
        return None
    if s in LEVEL_SCORE:
        return {s}
    low = s.lower()
    if s.startswith('全国') or low in ('gj', 'national', '国家级'):
        return {'全国重点'}
    if s.startswith('省') or low in ('sj',):
        return {'省级'}
    if s.startswith('市') or low in ('shi',):
        return {'市级'}
    if s.startswith('县') or s.startswith('区') or low in ('xj',):
        return {'县级'}
    return None


def _id_order(site):
    """稳定排序用的 id 键：数字 id 按数值，其它按字符串。"""
    v = site.get('id')
    try:
        return (0, int(v))
    except (TypeError, ValueError):
        return (1, str(v))


def _id_text(site_or_id):
    if isinstance(site_or_id, dict):
        site_or_id = site_or_id.get('id')
    return str(site_or_id).strip() if site_or_id is not None else ''


def _norm_ids(ids):
    """把 must_include / must_sites 归一成字符串 id 集合。"""
    out = set()
    if ids is None:
        return out
    if isinstance(ids, (str, int, float)):
        ids = [ids]
    for x in ids:
        if isinstance(x, dict):
            x = x.get('id')
        if x is None:
            continue
        s = str(x).strip()
        if not s:
            continue
        if ',' in s or '，' in s or ' ' in s:
            for part in re.split(r'[,，\s]+', s):
                if part:
                    out.add(part)
        else:
            out.add(s)
    return out


def _theme_keywords(theme):
    if not theme:
        return []
    items = theme if isinstance(theme, (list, tuple, set)) else [theme]
    out = []
    for it in items:
        t = str(it).strip()
        if not t:
            continue
        low = t.lower()
        matched = False
        for aliases, kws in _THEME_DEFS:
            if t in aliases or low in [a.lower() for a in aliases]:
                out.extend(kws)
                matched = True
                break
        if not matched:
            out.append(t)
    seen = set()
    res = []
    for k in out:
        if k not in seen:
            seen.add(k)
            res.append(k)
    return res


def _interest_keywords(interests):
    if not interests:
        return []
    if isinstance(interests, str):
        items = [x for x in re.split(r'[,，、;；\s]+', interests) if x]
    else:
        items = list(interests)
    out = []
    for it in items:
        t = str(it).strip()
        if t:
            out.append(t)
    return out


def _site_text(site):
    """用于主题 / 兴趣匹配的文本：名称、县区、类别、级别、标签、简介。"""
    parts = [
        str(site.get('name') or ''),
        str(site.get('county') or ''),
        str(site.get('category') or ''),
        str(site.get('level_short') or ''),
        str(site.get('level') or ''),
    ]
    tags = site.get('tags')
    if isinstance(tags, (list, tuple, set)):
        parts.extend(str(t) for t in tags)
    elif tags:
        parts.append(str(tags))
    for k in ('summary', 'intro', 'description'):
        v = site.get(k)
        if v:
            parts.append(str(v))
    return ' '.join(parts)


def _dist_score(km):
    if km <= 5:
        return 1.0
    if km <= 15:
        return 0.85
    if km <= 30:
        return 0.65
    if km <= 60:
        return 0.40
    return 0.20


def _normalize_origin(origin):
    """规范化出发点：None → ORIGINS[0]；支持 key 字符串、ORIGINS 项或 {'key','name','lat','lng'}。"""
    if origin is None:
        return dict(ORIGINS[0])
    if isinstance(origin, str):
        key = origin.strip()
        if key in _ORIGIN_MAP:
            return dict(_ORIGIN_MAP[key])
        raise ValueError('未知的出发点：%s' % origin)
    if isinstance(origin, dict):
        if 'lat' in origin and 'lng' in origin:
            try:
                lat = float(origin['lat'])
                lng = float(origin['lng'])
            except (TypeError, ValueError):
                raise ValueError('出发点坐标格式不正确')
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError('出发点坐标格式不正确')
            o = dict(origin)
            o['lat'] = lat
            o['lng'] = lng
            o.setdefault('key', 'custom')
            o.setdefault('name', '出发点')
            return o
        key = origin.get('key')
        if key in _ORIGIN_MAP:
            return dict(_ORIGIN_MAP[key])
        raise ValueError('未知的出发点')
    raise ValueError('未知的出发点')


def _parse_days(days):
    """返回 (夹取后的天数, 是否被调整)。非法输入按 1 天处理。"""
    if days is None:
        return 1, False
    try:
        v = int(days)
    except (TypeError, ValueError):
        return 1, True
    c = max(1, min(MAX_DAYS, v))
    return c, (c != v)


def _resolve_max_per_day(pace_key, max_stops_per_day=None):
    base = PACES[pace_key]['max_per_day']
    if max_stops_per_day is None:
        return base
    try:
        v = int(max_stops_per_day)
    except (TypeError, ValueError):
        return base
    if v < 1:
        return base
    return min(v, 50)


def _stay(site):
    """单站停留分钟：候选自带 stay 时取 max(30, stay)，否则按级别 STAY_MIN。"""
    lv = _norm_level(site.get('level_short') or site.get('level'))
    base = STAY_MIN.get(lv, MIN_STAY)
    raw = site.get('stay')
    if raw is None:
        return base
    try:
        v = int(round(float(raw)))
    except (TypeError, ValueError):
        return base
    return max(MIN_STAY, v)


def _clean_candidates(candidates):
    """清洗候选：补齐字段、跳过无效项、按 id 去重（保留第一条）。返回 (有效列表, 跳过数)。"""
    valid = []
    skipped = 0
    seen = set()
    for raw in (candidates or []):
        if not isinstance(raw, dict):
            skipped += 1
            continue
        if raw.get('id') is None:
            skipped += 1
            continue
        try:
            lat = float(raw.get('lat'))
            lng = float(raw.get('lng'))
        except (TypeError, ValueError):
            skipped += 1
            continue
        if lat == 0 and lng == 0:
            skipped += 1
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            skipped += 1
            continue
        sid = _id_text(raw)
        if not sid or sid in seen:
            continue
        seen.add(sid)
        d = dict(raw)
        d['lat'] = lat
        d['lng'] = lng
        d['name'] = raw.get('name') or ('站点 %s' % raw['id'])
        d['county'] = raw.get('county') or ''
        d['category'] = raw.get('category') or ''
        d['level_short'] = _norm_level(raw.get('level_short') or raw.get('level'))
        d['precise'] = bool(raw.get('precise'))
        d['has_intro'] = bool(raw.get('has_intro'))
        d['url'] = raw.get('url') or '/browse/site/%s' % raw['id']
        valid.append(d)
    return valid, skipped


# ---------------------------------------------------------------------------
# 第一段：选点打分
# ---------------------------------------------------------------------------

def score_site(site, origin=None, prefer_intro=False, theme=None, interests=None,
               start_county=None):
    """单点评分，返回 ``(priority, detail)``。

    ``priority = 资料完整度*0.30 + 级别*0.35 + 距离*0.35``，其中
    资料完整度 = (has_intro?1.0:0.4)*0.6 + (precise?1.0:0.5)*0.4。
    扩展项默认关闭；开启后叠加：主题 +0.12、兴趣每个 +0.06（封顶 +0.12）、同县 +0.08。
    """
    origin = _normalize_origin(origin)
    level = _norm_level(site.get('level_short') or site.get('level'))
    has_intro = bool(site.get('has_intro'))
    precise = bool(site.get('precise'))
    info = (1.0 if has_intro else 0.4) * 0.6 + (1.0 if precise else 0.5) * 0.4
    lv = LEVEL_SCORE.get(level, 0.35)
    km = haversine(origin, site)
    ds = _dist_score(km)
    base = info * 0.30 + lv * 0.35 + ds * 0.35
    intro_bonus = 0.08 if (prefer_intro and has_intro) else 0.0

    text = _site_text(site)
    tk = _theme_keywords(theme)
    theme_bonus = 0.12 if (tk and any(k in text for k in tk)) else 0.0
    ik = _interest_keywords(interests)
    interest_bonus = 0.0
    if ik:
        hits = sum(1 for k in ik if k in text)
        interest_bonus = min(0.12, 0.06 * hits)
    county_bonus = 0.0
    if start_county and site.get('county') and str(site.get('county')) == str(start_county):
        county_bonus = 0.08

    priority = base + intro_bonus + theme_bonus + interest_bonus + county_bonus
    detail = {
        'info': info, 'level': lv, 'dist': ds, 'dist_km': km, 'intro_bonus': intro_bonus,
        'theme_bonus': theme_bonus, 'interest_bonus': interest_bonus,
        'county_bonus': county_bonus, 'priority': priority,
    }
    return priority, detail


def select_sites(candidates, origin=None, days=1, pace='normal', mode='driving',
                 prefer_intro=False, must_include=None, theme=None, interests=None,
                 start_county=None, level=None, max_stops_per_day=None):
    """第一段：选点打分。

    返回 dict::

        {'selected': [...],   # 入选站点（浅拷贝，附加 priority / forced / dist_km / score）
         'pool': [...],       # 全部有效候选（已按必去优先、priority 降序、id 升序排序）
         'capacity': int,     # days * max_per_day
         'max_per_day': int,
         'pace': str, 'mode': str, 'origin': dict, 'days': int, 'skipped': int,
         'must_ids': set}

    入选规则：必去点全部入选并置顶；其余按 priority 从高到低补足到 ``capacity``。
    """
    origin = _normalize_origin(origin)
    days_n, _ = _parse_days(days)
    pace_key = pace if pace in PACES else 'normal'
    mode_key = mode if mode in SPEED_KMH else 'driving'
    max_per_day = _resolve_max_per_day(pace_key, max_stops_per_day)
    must_set = _norm_ids(must_include)
    valid, skipped = _clean_candidates(candidates)
    lf = _level_filter(level)

    pool = []
    for s in valid:
        if lf is None or s['level_short'] in lf or _id_text(s) in must_set:
            pool.append(s)
    for s in pool:
        s['priority'], s['score'] = score_site(
            s, origin=origin, prefer_intro=prefer_intro, theme=theme,
            interests=interests, start_county=start_county)
        s['forced'] = _id_text(s) in must_set
        s['dist_km'] = s['score']['dist_km']
    pool.sort(key=lambda s: (0 if s['forced'] else 1, -s['priority'], _id_order(s)))

    capacity = days_n * max_per_day
    n_must = sum(1 for s in pool if s['forced'])
    limit = max(capacity, n_must)
    selected = [dict(s) for s in pool[:limit]]
    return {
        'selected': selected, 'pool': pool, 'capacity': capacity,
        'max_per_day': max_per_day, 'pace': pace_key, 'mode': mode_key,
        'origin': origin, 'days': days_n, 'skipped': skipped, 'must_ids': must_set,
    }


# ---------------------------------------------------------------------------
# 第二段：分天 / 排程
# ---------------------------------------------------------------------------

def _build_stops(order, origin, start_min, end_min, mode):
    """按给定顺序重建一天的 stops / timeline / totals。

    返回 ``(stops, timeline, totals, window_ok)``。
    - 只有可行站点才写入 move+stop；move 与 stop 成对 append（修复幽灵车程）。
    - 若开放时间标注为关闭，该站被跳过并令 window_ok=False。
    - 时间线允许「超出 end_time」以便 refine 阶段识别 over_budget，但调度阶段只接收可行结果。
    """
    timeline = [{'kind': 'start', 'time': fmt_time(start_min), 'name': origin.get('name', '出发点')}]
    stops = []
    cur = origin
    t = start_min
    window_ok = True
    skipped = 0
    for site in order:
        w = _window(site)
        if w == 'closed':
            window_ok = False
            skipped += 1
            continue
        stay = _stay(site)
        km = travel_km(cur, site)
        km_r = round(km, 1)
        tmin = travel_min(km, mode)
        arrive = t + tmin
        if isinstance(w, tuple):
            if arrive < w[0]:
                arrive = w[0]
            if arrive + stay > w[1]:
                window_ok = False
        leave = arrive + stay
        stop = {
            'kind': 'stop',
            'id': site['id'],
            'name': site['name'],
            'county': site.get('county', ''),
            'level_short': site.get('level_short', '县级'),
            'category': site.get('category', ''),
            'arrive': fmt_time(arrive),
            'leave': fmt_time(leave),
            'stay': stay,
            'km_from_prev': km_r,
            'travel_min': tmin,
            'url': site.get('url') or '/browse/site/%s' % site['id'],
            'precise': bool(site.get('precise')),
            'has_intro': bool(site.get('has_intro')),
            'forced': bool(site.get('forced')),
            'lat': site.get('lat'),
            'lng': site.get('lng'),
        }
        move = {
            'kind': 'move',
            'time': fmt_time(arrive),
            'from': cur.get('name', '出发点'),
            'to': site['name'],
            'km': km_r,
            'min': tmin,
        }
        timeline.append(move)
        timeline.append(stop)
        stops.append(stop)
        cur = site
        t = leave

    over = t > end_min
    totals = {
        'km': round(sum(s['km_from_prev'] for s in stops), 1),
        'min': (t - start_min) if stops else 0,
        'visit_min': sum(s['stay'] for s in stops),
        'travel_min': sum(s['travel_min'] for s in stops),
        'end_time': fmt_time(t) if stops else fmt_time(start_min),
        'over_budget': bool(over or (not window_ok) or skipped),
    }
    return stops, timeline, totals, (window_ok and skipped == 0)


def _day_warnings(dp):
    """生成单天告警（文案里的分钟数全部为整数，修复浮点告警 P1-10）。"""
    w = []
    stops = dp['stops']
    totals = dp['totals']
    day = dp['day']
    if not stops:
        w.append('第 %d 天未排入任何站点：可用时间内没有可安排的站点' % day)
        return w
    if totals['over_budget']:
        w.append('第 %d 天行程无法在计划结束时间 %s 前完成（末站 %s），请减少必去点或延长天数'
                 % (day, fmt_time(dp['end_min']), totals['end_time']))
    if totals['km'] > 120:
        w.append('第 %d 天总里程约 %.1f km（超过 120 km），偏长，注意驾驶疲劳' % (day, totals['km']))
    if dp['mode'] == 'walking' and totals['km'] > 12:
        w.append('第 %d 天步行约 %.1f km（超过 12 km），建议改为驾车或拆分更多天数'
                 % (day, totals['km']))
    fuzzy = sum(1 for s in stops if not s.get('precise'))
    if fuzzy:
        w.append('第 %d 天有 %d 处站点坐标仅到县区，导航请以实际地址为准' % (day, fuzzy))
    if len(stops) < dp['min_per_day']:
        w.append('第 %d 天仅排入 %d 处，少于「%s」节奏建议的 %d 处'
                 % (day, len(stops), dp['pace_label'], dp['min_per_day']))
    if dp.get('days_count', 1) > 1 and all(haversine(dp['origin'], s) > FAR_KM for s in stops):
        w.append('第 %d 天均为远郊站点（距起点超过 60 km），以交通为主，请留意返程时间' % day)
    return w


def _make_day_plan(day_no, order, origin, start_min, end_min, mode, max_per_day,
                   min_per_day, days_count, pace_key):
    """由站点顺序生成内部 day_plan（含 order 等 refine 需要的字段）。"""
    stops, timeline, totals, window_ok = _build_stops(order, origin, start_min, end_min, mode)
    dp = {
        'day': day_no,
        'order': list(order),
        'origin': origin,
        'start_min': start_min,
        'end_min': end_min,
        'mode': mode,
        'max_per_day': max_per_day,
        'min_per_day': min_per_day,
        'pace_label': PACES[pace_key]['label'],
        'days_count': days_count,
        'window_ok': window_ok,
        'timeline': timeline,
        'stops': stops,
        'totals': totals,
        'warnings': [],
    }
    dp['warnings'] = _day_warnings(dp)
    return dp


def _rebuild_day(dp):
    """按 dp['order'] 重建 timeline / stops / totals / warnings（保证时间自洽）。"""
    stops, timeline, totals, window_ok = _build_stops(
        dp['order'], dp['origin'], dp['start_min'], dp['end_min'], dp['mode'])
    dp['timeline'] = timeline
    dp['stops'] = stops
    dp['totals'] = totals
    dp['window_ok'] = window_ok
    dp['warnings'] = _day_warnings(dp)
    return dp


def _greedy_order(cluster, origin, start_min, end_min, mode, max_per_day):
    """单天贪心排程：从起点出发，每次选「priority / 耗时」最高的可行站。

    - 必去点（forced）优先尝试；某必去点在本天已不可行时，剩余时间继续排普通点。
    - 只有 ``leave <= end_min`` 且满足开放时间窗的站点才会入选。
    返回 ``(order, leftover)``。
    """
    remaining = sorted(cluster, key=lambda s: (
        0 if s.get('forced') else 1, -s.get('priority', 0.0), _id_order(s)))
    order = []
    cur = origin
    t = start_min

    def pick(pool):
        best = None
        best_rank = None
        best_state = None
        for s in pool:
            w = _window(s)
            if w == 'closed':
                continue
            stay = _stay(s)
            km = travel_km(cur, s)
            tmin = travel_min(km, mode)
            arrive = t + tmin
            if isinstance(w, tuple):
                if arrive < w[0]:
                    arrive = w[0]
                if arrive + stay > w[1]:
                    continue
            leave = arrive + stay
            if leave > end_min:
                continue
            need = (arrive - t) + stay
            val = s.get('priority', 0.0) / max(need, 1)
            rank = (-val, -s.get('priority', 0.0), tmin, _id_order(s))
            if best_rank is None or rank < best_rank:
                best = s
                best_rank = rank
                best_state = (leave, km, tmin)
        return best, best_state

    while len(order) < max_per_day and remaining:
        forced_rem = [s for s in remaining if s.get('forced')]
        pool = forced_rem if forced_rem else remaining
        best, state = pick(pool)
        if best is None and forced_rem:
            # 本天已排不下必去点：不阻塞普通点，必去点留给 refine 阶段换天补插 / 进 unplanned
            pool = [s for s in remaining if not s.get('forced')]
            best, state = pick(pool)
        if best is None:
            break
        order.append(best)
        remaining.remove(best)
        leave, km, tmin = state
        t = leave
        cur = best
    return order, remaining


def _kmeans_geo(points, k, seed=42, iters=40):
    """纯 Python 地理 K-Means，带容量上限 ``ceil(n/k)+1``。

    返回 k 个簇，每个簇是 ``points`` 的下标列表；``n < k`` 时多出的簇为空。
    固定 seed，可复现。
    """
    n = len(points)
    if k <= 0:
        return []
    if n == 0:
        return [[] for _ in range(k)]
    if k >= n:
        return [[i] for i in range(n)] + [[] for _ in range(k - n)]

    capacity = int(math.ceil(n / float(k))) + 1
    rng = random.Random(seed)

    # k-means++ 初始化（固定 seed）
    chosen = [rng.randrange(n)]
    while len(chosen) < k:
        d2 = []
        for p in points:
            dmin = min(haversine(p, points[c]) for c in chosen)
            d2.append(dmin * dmin)
        total = sum(d2)
        if total <= 0:
            idx = rng.randrange(n)
        else:
            r = rng.random() * total
            acc = 0.0
            idx = n - 1
            for i, v in enumerate(d2):
                acc += v
                if acc >= r:
                    idx = i
                    break
        chosen.append(idx)
    centers = [(float(points[c]['lat']), float(points[c]['lng'])) for c in chosen]

    assign = [-1] * n
    for _ in range(iters):
        # 1) 归到最近中心
        new_assign = []
        for p in points:
            ds = [haversine(p, centers[j]) for j in range(k)]
            j = min(range(k), key=lambda j: (ds[j], j))
            new_assign.append(j)
        sizes = [0] * k
        for j in new_assign:
            sizes[j] += 1

        # 2) 容量修复：超员簇把离中心最远的点挪到最近的未满簇
        for j in range(k):
            if sizes[j] <= capacity:
                continue
            members = [i for i in range(n) if new_assign[i] == j]
            members.sort(key=lambda i: (-haversine(points[i], centers[j]), i))
            for i in members:
                if sizes[j] <= capacity:
                    break
                opts = [t for t in range(k) if t != j and sizes[t] < capacity]
                if not opts:
                    break
                t = min(opts, key=lambda t: (haversine(points[i], centers[t]), sizes[t], t))
                new_assign[i] = t
                sizes[j] -= 1
                sizes[t] += 1

        # 3) 空簇修复：从最大簇里拿走离中心最远的点
        for j in range(k):
            if sizes[j] != 0:
                continue
            big = max(range(k), key=lambda t: (sizes[t], -t))
            members = [i for i in range(n) if new_assign[i] == big]
            i = max(members, key=lambda i: (haversine(points[i], centers[big]), -i))
            new_assign[i] = j
            sizes[big] -= 1
            sizes[j] += 1

        if new_assign == assign:
            break
        assign = new_assign
        for j in range(k):
            members = [i for i in range(n) if assign[i] == j]
            if members:
                centers[j] = (
                    sum(float(points[i]['lat']) for i in members) / len(members),
                    sum(float(points[i]['lng']) for i in members) / len(members),
                )
    return [[i for i in range(n) if assign[i] == j] for j in range(k)]


def build_days(selected, origin=None, days=1, start_time='09:00', end_time='18:00',
               pace='normal', mode='driving', max_stops_per_day=None,
               must_include=None, theme=None, interests=None, start_county=None):
    """第二段：分天 / 排程，返回内部 day_plan 列表（含 order 等 refine 所需字段）。

    - days==1：全部入选点进同一天（远郊规则仅多天生效）。
    - days>1：远郊（>60km）与城区（≤60km）分开聚类，远郊单独占天、绝不混天；
      每天按离起点最近排序为 Day1、Day2…；空天保留并给出 warning（不静默缩水）。
    - 传入的站点若未带 priority/dist_km（直接调用本函数），会按 SPEC 公式现算。
    """
    origin = _normalize_origin(origin)
    days_n, _ = _parse_days(days)
    pace_key = pace if pace in PACES else 'normal'
    mode_key = mode if mode in SPEED_KMH else 'driving'
    start_min = parse_time(start_time)
    end_min = parse_time(end_time)
    if start_min >= end_min:
        raise ValueError('结束时间需要晚于出发时间')
    max_per_day = _resolve_max_per_day(pace_key, max_stops_per_day)
    min_per_day = min(PACES[pace_key]['min_per_day'], max_per_day)
    must_set = _norm_ids(must_include)

    sites = []
    for raw in (selected or []):
        if not isinstance(raw, dict) or raw.get('id') is None:
            continue
        try:
            lat = float(raw.get('lat'))
            lng = float(raw.get('lng'))
        except (TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            continue
        d = dict(raw)
        d['lat'] = lat
        d['lng'] = lng
        d['name'] = raw.get('name') or ('站点 %s' % raw['id'])
        d['county'] = raw.get('county') or ''
        d['category'] = raw.get('category') or ''
        d['level_short'] = _norm_level(raw.get('level_short') or raw.get('level'))
        d['precise'] = bool(raw.get('precise'))
        d['has_intro'] = bool(raw.get('has_intro'))
        d['url'] = raw.get('url') or '/browse/site/%s' % raw['id']
        d['forced'] = bool(raw.get('forced')) or _id_text(d) in must_set
        if 'priority' not in d or 'dist_km' not in d:
            pr, detail = score_site(
                d, origin=origin, theme=theme, interests=interests, start_county=start_county)
            if 'priority' not in d:
                d['priority'] = pr
            if 'dist_km' not in d:
                d['dist_km'] = detail['dist_km']
        d['priority'] = float(d.get('priority') or 0.0)
        d['dist_km'] = float(d['dist_km'])
        sites.append(d)

    sites.sort(key=lambda s: (0 if s['forced'] else 1, -s['priority'], _id_order(s)))

    if not sites:
        clusters = [[] for _ in range(days_n)]
    elif days_n == 1:
        clusters = [list(sites)]
    else:
        far = [s for s in sites if s['dist_km'] > FAR_KM]
        near = [s for s in sites if s['dist_km'] <= FAR_KM]
        if far and near:
            kf = int(days_n * len(far) / float(len(far) + len(near)) + 0.5)
            kf = max(1, min(days_n - 1, kf))
            kn = days_n - kf
        elif far:
            kf, kn = days_n, 0
        else:
            kf, kn = 0, days_n
        clusters = []
        if kn > 0 and near:
            near_sorted = sorted(near, key=lambda s: (0 if s['forced'] else 1, -s['priority'], _id_order(s)))
            for idxs in _kmeans_geo(near_sorted, kn, seed=42):
                clusters.append([near_sorted[i] for i in idxs])
        elif kn > 0:
            clusters.extend([[] for _ in range(kn)])
        if kf > 0 and far:
            far_sorted = sorted(far, key=lambda s: (0 if s['forced'] else 1, -s['priority'], _id_order(s)))
            for idxs in _kmeans_geo(far_sorted, kf, seed=42):
                clusters.append([far_sorted[i] for i in idxs])
        elif kf > 0:
            clusters.extend([[] for _ in range(kf)])

        def _cluster_key(cl):
            if not cl:
                return (float('inf'), float('inf'), 0)
            ds = sorted(s['dist_km'] for s in cl)
            return (ds[0], sum(ds) / len(ds), len(cl))

        clusters.sort(key=_cluster_key)

    day_plans = []
    for i, cluster in enumerate(clusters):
        day_no = i + 1
        order, leftover = _greedy_order(
            cluster, origin, start_min, end_min, mode_key, max_per_day)
        dp = _make_day_plan(day_no, order, origin, start_min, end_min, mode_key,
                            max_per_day, min_per_day, days_n, pace_key)
        dp['leftover'] = leftover
        day_plans.append(dp)
    return day_plans


# ---------------------------------------------------------------------------
# 第三段：微调 + 补位建议
# ---------------------------------------------------------------------------

def _route_km(order, origin):
    total = 0.0
    cur = origin
    for s in order:
        total += travel_km(cur, s)
        cur = s
    return total


def _two_opt(dp):
    """2-opt：反转子路径缩短当天总里程，只接受不破坏可行性的改进。"""
    order = list(dp['order'])
    n = len(order)
    if n < 3:
        return dp
    origin = dp['origin']
    start_min = dp['start_min']
    end_min = dp['end_min']
    mode = dp['mode']
    best_km = _route_km(order, origin)
    improved = True
    passes = 0
    while improved and passes < 20:
        improved = False
        passes += 1
        n = len(order)
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = order[:i] + list(reversed(order[i:j + 1])) + order[j + 1:]
                km = _route_km(cand, origin)
                if km >= best_km - 1e-9:
                    continue
                stops, timeline, totals, ok = _build_stops(
                    cand, origin, start_min, end_min, mode)
                if len(stops) != len(cand):
                    continue
                if not ok or totals['over_budget']:
                    continue
                order = cand
                best_km = km
                improved = True
    dp['order'] = order
    _rebuild_day(dp)
    return dp


def _best_insertion(dp, site, days_count):
    """检查把 site 插入 dp 的某个位置是否可行，返回最优（extra_min 最小）方案或 None。"""
    sid = _id_text(site)
    if not sid:
        return None
    if any(_id_text(s) == sid for s in dp['stops']):
        return None
    if len(dp['stops']) >= dp['max_per_day']:
        return None
    if _window(site) == 'closed':
        return None
    origin = dp['origin']
    if days_count > 1 and dp['stops']:
        site_far = haversine(origin, site) > FAR_KM
        day_far = any(haversine(origin, s) > FAR_KM for s in dp['stops'])
        if site_far != day_far:
            return None
    order = dp['order']
    best = None
    for pos in range(len(order) + 1):
        cand = order[:pos] + [site] + order[pos:]
        stops, timeline, totals, ok = _build_stops(
            cand, origin, dp['start_min'], dp['end_min'], dp['mode'])
        if not ok or totals['over_budget'] or len(stops) != len(cand):
            continue
        extra_min = totals['min'] - dp['totals']['min']
        extra_km = round(totals['km'] - dp['totals']['km'], 1)
        key = (extra_min, extra_km, pos)
        if best is None or key < best[0]:
            best = (key, pos, int(extra_min), extra_km, cand)
    if best is None:
        return None
    key, pos, extra_min, extra_km, cand = best
    if not order:
        reason = '第 %d 天尚空，可单独排入（约多 %d 分钟）' % (dp['day'], extra_min)
    elif pos >= len(order):
        reason = '可追加到第 %d 天末尾（约多 %d 分钟）' % (dp['day'], extra_min)
    else:
        reason = '可插入第 %d 天「%s」之后（约多 %d 分钟）' % (dp['day'], order[pos - 1]['name'], extra_min)
    return {
        'day': dp['day'], 'pos': pos, 'extra_min': extra_min,
        'extra_km': round(float(extra_km), 1), 'reason': reason, 'new_order': cand,
    }


def refine_plan(day_plans, unplanned_sites=None, max_suggestions=SUGGESTION_MAX,
                scan_limit=SUGGESTION_SCAN):
    """第三段：微调 + 补位建议。

    步骤：
    1. 超预算删点：某天 ``totals['over_budget']`` 为真时，删当天 priority 最低的非必去站并
       重建时间线，最多 2 轮；仅剩必去点时保留并告警。
    2. 2-opt：缩短每天里程，保持时间自洽。
    3. 必去补插：把未排入的必去点尝试插入任意一天（满足 end_time / max_per_day / 远郊规则）。
    4. 补位建议：对仍未排入的候选按 priority 降序扫描至多 ``scan_limit`` 个，
       逐个找最优可插入天/位置，最多输出 ``max_suggestions`` 条。

    ``unplanned_sites`` 为未排入的候选站点（dict，需含 id/name/county/level_short/lat/lng/
    priority/forced 等）。返回 ``{'days': day_plans, 'suggestions': [...]}``。
    """
    unplanned_sites = list(unplanned_sites or [])
    days_count = len(day_plans)

    # 1) 超预算删点（最多 2 轮）
    for dp in day_plans:
        for _ in range(2):
            if not dp['totals']['over_budget']:
                break
            cands = [s for s in dp['order'] if not s.get('forced')]
            if not cands:
                break
            victim = min(cands, key=lambda s: (s.get('priority', 0.0), _id_order(s)))
            dp['order'] = [s for s in dp['order'] if _id_text(s) != _id_text(victim)]
            _rebuild_day(dp)

    # 2) 2-opt
    for dp in day_plans:
        _two_opt(dp)

    # 3) 必去补插
    must_rem = sorted(
        [s for s in unplanned_sites if s.get('forced')],
        key=lambda s: (-s.get('priority', 0.0), _id_order(s)))
    for site in must_rem:
        best = None
        for dp in day_plans:
            opt = _best_insertion(dp, site, days_count)
            if opt is None:
                continue
            if best is None or (opt['extra_min'], opt['extra_km'], opt['day']) < (
                    best[0]['extra_min'], best[0]['extra_km'], best[0]['day']):
                best = (opt, dp)
        if best is not None:
            opt, dp = best
            dp['order'] = opt['new_order']
            _rebuild_day(dp)

    # 4) 补位建议
    scheduled_ids = set()
    for dp in day_plans:
        for s in dp['stops']:
            scheduled_ids.add(_id_text(s))
    cands = [s for s in unplanned_sites if _id_text(s) not in scheduled_ids]
    cands.sort(key=lambda s: (0 if s.get('forced') else 1, -s.get('priority', 0.0), _id_order(s)))
    suggestions = []
    try:
        limit = max(0, int(scan_limit))
    except (TypeError, ValueError):
        limit = SUGGESTION_SCAN
    for site in cands[:limit]:
        best = None
        for dp in day_plans:
            opt = _best_insertion(dp, site, days_count)
            if opt is None:
                continue
            if best is None or (opt['extra_min'], opt['extra_km'], opt['day']) < (
                    best['extra_min'], best['extra_km'], best['day']):
                best = opt
        if best is not None:
            suggestions.append({
                'site_id': site['id'],
                'name': site.get('name', ''),
                'county': site.get('county', ''),
                'level_short': site.get('level_short', ''),
                'day': best['day'],
                'extra_min': best['extra_min'],
                'extra_km': best['extra_km'],
                'reason': best['reason'],
            })
            if len(suggestions) >= max_suggestions:
                break
    return {'days': day_plans, 'suggestions': suggestions}


# ---------------------------------------------------------------------------
# 顶层入口
# ---------------------------------------------------------------------------

def _public_day(dp):
    """只保留 SPEC 契约里的 day 字段。"""
    return {
        'day': dp['day'],
        'timeline': dp['timeline'],
        'stops': dp['stops'],
        'totals': dp['totals'],
        'warnings': dp['warnings'],
    }


def plan(candidates, origin=None, days=1, start_time='09:00', end_time='18:00',
         pace='normal', mode='driving', prefer_intro=False, must_include=None,
         theme=None, interests=None, start_county=None, level=None,
         max_stops_per_day=None):
    """参观计划主入口（SPEC §3.3）。

    - 时间非法（格式错 / start >= end）抛 ``ValueError``（中文信息）。
    - 空候选 / 必去排不下 / 候选不足不抛异常：返回完整结构 + warnings + unplanned。
    - 返回结构：``config / days / summary / warnings / suggestions / unplanned``。
    """
    origin = _normalize_origin(origin)
    days_n, clamped = _parse_days(days)
    pace_key = pace if pace in PACES else 'normal'
    mode_key = mode if mode in SPEED_KMH else 'driving'
    start_min = parse_time(start_time)
    end_min = parse_time(end_time)
    if start_min >= end_min:
        raise ValueError('结束时间需要晚于出发时间')
    max_per_day = _resolve_max_per_day(pace_key, max_stops_per_day)
    min_per_day = min(PACES[pace_key]['min_per_day'], max_per_day)
    pace_label = PACES[pace_key]['label']
    must_set = _norm_ids(must_include)

    # 1) 选点
    sel = select_sites(
        candidates, origin=origin, days=days_n, pace=pace_key, mode=mode_key,
        prefer_intro=prefer_intro, must_include=must_include, theme=theme,
        interests=interests, start_county=start_county, level=level,
        max_stops_per_day=max_stops_per_day)
    selected = sel['selected']
    pool = sel['pool']
    selected_ids = {_id_text(s) for s in selected}

    # 2) 分天 / 排程
    day_plans = build_days(
        selected, origin=origin, days=days_n, start_time=start_time, end_time=end_time,
        pace=pace_key, mode=mode_key, max_stops_per_day=max_per_day,
        must_include=must_include, theme=theme, interests=interests,
        start_county=start_county)

    # 3) 微调 + 补位建议
    scheduled = {_id_text(s) for dp in day_plans for s in dp['stops']}
    unplanned_sites = [s for s in pool if _id_text(s) not in scheduled]
    refined = refine_plan(
        day_plans, unplanned_sites=unplanned_sites,
        max_suggestions=SUGGESTION_MAX, scan_limit=SUGGESTION_SCAN)
    day_plans = refined['days']
    suggestions = refined['suggestions']

    scheduled = {_id_text(s) for dp in day_plans for s in dp['stops']}
    pool_ids = {_id_text(s) for s in pool}
    missing_must = sorted(m for m in must_set if m not in pool_ids)

    # 4) 未排入清单
    unplanned = []
    for s in pool:
        sid = _id_text(s)
        if sid in scheduled:
            continue
        if _window(s) == 'closed':
            if sid in must_set:
                reason = '必去点，但开放时间标注为关闭，未排入'
            else:
                reason = '开放时间标注为关闭，未排入'
        elif sid in must_set:
            reason = '必去点：可用时间或每日名额不足，未能排入'
        elif sid in selected_ids:
            reason = '已入选：受当天时间或每日名额限制，未能排入'
        else:
            reason = '未入选：优先级低于入选线'
        unplanned.append({
            'id': s['id'],
            'name': s.get('name', ''),
            'county': s.get('county', ''),
            'level_short': s.get('level_short', ''),
            'reason': reason,
        })

    # 5) 汇总与告警
    total_km = round(sum(dp['totals']['km'] for dp in day_plans), 1)
    total_min = sum(dp['totals']['min'] for dp in day_plans)
    visit_min = sum(dp['totals']['visit_min'] for dp in day_plans)
    travel_min_sum = sum(dp['totals']['travel_min'] for dp in day_plans)
    total_stops = sum(len(dp['stops']) for dp in day_plans)
    days_with_stops = sum(1 for dp in day_plans if dp['stops'])

    warnings = []
    if clamped:
        warnings.append('天数超出 1–5 天范围，已按 %d 天规划' % days_n)
    if sel['skipped']:
        warnings.append('已忽略 %d 条无效候选（缺少编号或坐标）' % sel['skipped'])
    for mid in missing_must:
        warnings.append('必去点编号 %s 不在候选范围内，已忽略' % mid)
    for item in unplanned:
        if _id_text(item) in must_set:
            warnings.append('必去点「%s」未能排入行程：可用时间或每日名额不足，已列入未排入清单'
                            % item['name'])
    for dp in day_plans:
        if not dp['stops']:
            warnings.append('第 %d 天未排入任何站点：可用时间内没有可安排的站点' % dp['day'])
        elif dp['totals']['over_budget']:
            warnings.append('第 %d 天行程超出可用时长，请减少必去点或延长天数' % dp['day'])
    capacity = days_n * max_per_day
    if len(pool) < capacity:
        warnings.append('可排候选仅 %d 处，少于按「%s」节奏 %d 天可安排的 %d 处'
                        % (len(pool), pace_label, days_n, capacity))
    for dp in day_plans:
        if dp['totals']['km'] > 120:
            warnings.append('第 %d 天总里程约 %.1f km（超过 120 km），偏长，注意驾驶疲劳'
                            % (dp['day'], dp['totals']['km']))
    if total_km > 240:
        warnings.append('全程总里程约 %.1f km（超过 240 km），建议增加天数或选择更近的出发点'
                        % total_km)
    if mode_key == 'walking' and total_km > 12:
        warnings.append('全程步行约 %.1f km（超过 12 km），建议改为驾车或增加天数' % total_km)
    fuzzy = sum(1 for dp in day_plans for s in dp['stops'] if not s.get('precise'))
    if fuzzy:
        warnings.append('有 %d 处站点坐标仅到县区，导航请以实际地址为准' % fuzzy)
    if unplanned:
        warnings.append('共 %d 处候选未排入行程，可查看补位建议或调整天数 / 节奏' % len(unplanned))
    warnings.append(_OPEN_TIME_REMINDER)

    config = {
        'origin_key': origin.get('key', 'custom'),
        'origin_name': origin.get('name', '出发点'),
        'days': days_n,
        'start_time': fmt_time(start_min),
        'end_time': fmt_time(end_min),
        'pace': pace_key,
        'pace_label': pace_label,
        'mode': mode_key,
        'prefer_intro': bool(prefer_intro),
        'daily_budget_min': end_min - start_min,
    }
    summary = {
        'days': days_n,
        'days_with_stops': days_with_stops,
        'stops': total_stops,
        'candidates': len(pool),
        'unplanned': len(unplanned),
        'total_km': total_km,
        'total_min': total_min,
        'visit_min': visit_min,
        'travel_min': travel_min_sum,
    }
    return {
        'config': config,
        'days': [_public_day(dp) for dp in day_plans],
        'summary': summary,
        'warnings': warnings,
        'suggestions': suggestions,
        'unplanned': unplanned,
    }


def _end_from_hours(start_time, hours):
    sm = parse_time(start_time)
    try:
        h = float(hours)
    except (TypeError, ValueError):
        raise ValueError('时长格式应为小时数或 HH:MM-HH:MM')
    em = sm + int(round(h * 60.0))
    if em > 1440:
        em = 1440
    if em <= sm:
        raise ValueError('结束时间需要晚于出发时间')
    return fmt_time(sm), fmt_time(em)


def plan_trip(sites, days=1, hours=9, mode='driving', theme=None, interests=None,
              must_sites=None, start_county=None, origin=None, level=None,
              prefer_intro=False, max_stops_per_day=None, start_time='09:00',
              end_time=None, pace='normal', must_include=None):
    """兼容入口（第 5 轮需求签名）：把 ``hours`` 换算成结束时间后调用 ``plan``。

    - ``hours``：每日可用小时数（数字，如 9 → 09:00 出发则 18:00 结束），
      或 ``'09:00-17:00'`` 形式的区间字符串；``end_time`` 显式给出时忽略 ``hours``。
    - ``must_sites`` 与 ``must_include`` 等价，可同时传（合并去重）。
    - ``theme / interests / start_county / level / max_stops_per_day`` 作为选点扩展透传。
    """
    start_s = start_time
    end_s = end_time
    if end_s is None:
        if hours is None:
            end_s = '18:00'
        elif isinstance(hours, str):
            s = hours.strip()
            m = _HOURS_RANGE_RE.match(s)
            if m:
                start_s = m.group(1)
                end_s = m.group(2)
            else:
                try:
                    h = float(s)
                except ValueError:
                    raise ValueError('时长格式应为小时数或 HH:MM-HH:MM')
                start_s, end_s = _end_from_hours(start_time, h)
        elif isinstance(hours, bool):
            raise ValueError('时长格式应为小时数或 HH:MM-HH:MM')
        elif isinstance(hours, (int, float)):
            start_s, end_s = _end_from_hours(start_time, hours)
        else:
            raise ValueError('时长格式应为小时数或 HH:MM-HH:MM')
    must = []
    if must_include:
        must.extend(must_include if isinstance(must_include, (list, tuple, set)) else [must_include])
    if must_sites:
        must.extend(must_sites if isinstance(must_sites, (list, tuple, set)) else [must_sites])
    return plan(
        sites, origin=origin, days=days, start_time=start_s, end_time=end_s, pace=pace,
        mode=mode, prefer_intro=prefer_intro, must_include=must, theme=theme,
        interests=interests, start_county=start_county, level=level,
        max_stops_per_day=max_stops_per_day)
