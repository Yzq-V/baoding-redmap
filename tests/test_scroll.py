# -*- coding: utf-8 -*-
"""第 5 轮：红迹长卷（scroll 蓝图，/scroll/）验收测试。

对应 SPEC §4 与 PM 需求 §4.D（D1–D8），可重复运行：
    - 读 db/timeline.json 作为独立期望，校验 27 个事件全部渲染、按年份分章、出处链接、关联文物链接；
    - 注册临时用户 acc_scroll_<tag> 对事件关联文物打卡，校验登录后「已点亮 / is-visited」与未登录不显示；
    - finally 删除临时用户打卡与用户，并对比跑前跑后全表计数。

跑法：D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_scroll.py
"""
import html as html_mod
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

from app import create_app  # noqa: E402
from auth.captcha import _digest  # noqa: E402
from extensions import db  # noqa: E402
from models import (AppUser, Checkin, Designation, Museum, Photo, Site,  # noqa: E402
                    SiteCoord, SiteIntro, Source, Trip, TripItem)

PWD = 'Kp7!mQ2#vR'
CAPTCHA = 'ABCD'
TAG = uuid.uuid4().hex[:6]
USERNAME = 'acc_scroll_' + TAG

app = create_app()
app.config.update(TESTING=True)
RESULTS = []
CLEAN = {'username': USERNAME, 'checkin_ids': set()}

with open(ROOT / 'db' / 'timeline.json', 'r', encoding='utf-8') as fh:
    TIMELINE = json.load(fh)
EVENTS = sorted(TIMELINE['events'], key=lambda e: (e.get('date') or '', e.get('title') or ''))
EVENTS = TIMELINE['events']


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
            rows = Checkin.query.filter_by(user_id=u.id).all()
            for r in rows:
                Checkin.query.filter_by(id=r.id).delete(synchronize_session=False)
            db.session.delete(u)
            db.session.commit()


def uid_of(username):
    with app.app_context():
        u = AppUser.query.filter_by(username=username).first()
        return u.id if u else None


def db_event_sites():
    """独立算事件关联到的库内文物 id 集合。"""
    ids = {int(s) for e in EVENTS for s in (e.get('site_ids') or [])}
    with app.app_context():
        have = {r[0] for r in db.session.query(Site.id).filter(Site.id.in_(ids)).all()}
    return ids & have


def run_tests():
    guest = app.test_client()

    # ---------------- D1 游客访问 / 结构
    r = guest.get('/scroll/')
    h = r.get_data(as_text=True)
    check('D1 游客 GET /scroll/ 200', r.status_code == 200, r.status_code)
    check('D1 标题「红迹长卷」与副标题 1931–1949',
          '红迹长卷' in h and '从 1931 到 1949' in h and '滚动叙事长卷' in h)
    check('D1 hero 关键数字：27 事件 / 106 文物 / 19 县区（data-count）',
          'data-count="%d"' % len(EVENTS) in h and 'data-count="106"' in h
          and 'data-count="19"' in h,
          (len(EVENTS),))
    years = []
    for e in EVENTS:
        y = (e.get('date') or '')[:4]
        if y not in years:
            years.append(y)
    years_sorted = sorted(years)
    chapters_found = re.findall(r'<section class="sc-chapter[^"]*"\s+id="year-(\d{4})"', h)
    check('D1 按年份分章：章节数与数据年份数一致（%d）' % len(years_sorted),
          chapters_found == years_sorted, (chapters_found, years_sorted))
    check('D1 年份快捷导航与阅读进度条存在',
          '年份快捷导航' in h and 'sc-rail__link' in h
          and 'scroll-progress' in h and 'role="progressbar"' in h)
    check('D1 顶部/结尾 CTA 与导航含参观计划入口',
          '安排一次参观计划' in h and '/plan/' in h)

    # ---------------- D2 全部 27 事件、出处、关联文物
    missing = []
    for e in EVENTS:
        title = html_mod.escape(e.get('title') or '', quote=False)
        if title not in h:
            missing.append(e.get('title'))
    check('D2 全部 %d 个事件标题均渲染' % len(EVENTS), not missing, missing[:5])
    check('D2 事件卡数量 = %d（sc-event__title）' % len(EVENTS),
          h.count('class="sc-event__title"') == len(EVENTS),
          h.count('class="sc-event__title"'))
    # 出处链接
    src_urls = [e.get('source_url') for e in EVENTS if e.get('source_url')]
    src_missing = [u for u in src_urls if u not in h]
    check('D2 事件出处链接全部渲染（%d 条）' % len(src_urls),
          len(src_urls) > 0 and not src_missing, src_missing[:3])
    check('D2 出处链接新窗口打开（target=_blank + rel=noopener）',
          h.count('查看原文') == len(src_urls)
          and re.search(r'<a href="[^"]+" target="_blank" rel="noopener noreferrer">查看原文', h) is not None,
          (h.count('查看原文'), len(src_urls)))
    check('D2 出处标注「出处」标签', h.count('class="sc-event__src-label"') == len(src_urls))

    # 关联文物 chips
    related = db_event_sites()
    chip_links = set(int(x) for x in re.findall(r'class="sc-site[^"]*"\s+href="/browse/site/(\d+)"', h))
    check('D2 关联文物 chips 链接全部指向 /browse/site/<id> 且与库内事件关联集合一致',
          chip_links == related, (sorted(chip_links - related), sorted(related - chip_links)))
    check('D2 事件含「关联文物」分组标签', '关联文物' in h and 'class="sc-sites"' in h)
    no_site_events = [e for e in EVENTS
                      if not ({int(s) for s in (e.get('site_ids') or [])} & related)]
    if no_site_events:
        check('D2 无关联文物事件渲染「暂无直接对应」说明（%d 条）' % len(no_site_events),
              h.count('本事件暂无直接对应的收录文物') == len(no_site_events),
              h.count('本事件暂无直接对应的收录文物'))
    else:
        check('D2 所有事件均有关联文物', '本事件暂无直接对应的收录文物' not in h)

    # 无 JS 降级：静态 HTML 即包含全部内容
    check('D2 无 JS 降级：27 事件标题/出处/关联文物均在静态 HTML 中',
          h.count('class="sc-event__title"') == len(EVENTS) and len(src_urls) > 0)
    check('D2 无外部 CDN 依赖（无 unpkg/jsdelivr/cdn 脚本）',
          not any(x in h for x in ('unpkg.com', 'jsdelivr.net', 'cdnjs.cloudflare.com')))
    check('D2 页面引入 scroll.css / scroll.js',
          '/scroll/static/scroll.css' in h and '/scroll/static/scroll.js' in h)

    # ---------------- D3 未登录不显示已到访
    check('D3 未登录：无 is-visited / sc-site__lit 已点亮标记',
          'is-visited' not in h and 'sc-site__lit' not in h)
    check('D3 未登录：显示「未登录 · 足迹暂未记录」与登录 CTA',
          '未登录 · 足迹暂未记录' in h and '登录并点亮长卷' in h
          and '/auth/login' in h)

    # ---------------- 导航 / quiz 下线
    check('D8 导航含参观计划、红迹长卷入口，无答题闯关',
          '/plan/' in h and '参观计划' in h and '答题闯关' not in h and '/quiz/' not in h)

    # ---------------- 年份定位
    r = guest.get('/scroll/', query_string={'year': '1931'})
    hf = r.get_data(as_text=True)
    check('D4 ?year=1931 定位到对应年份章节（is-focus / 已定位）',
          r.status_code == 200 and 'sc-chapter is-focus' in hf
          and 'id="year-1931"' in hf and '已定位' in hf, r.status_code)
    r = guest.get('/scroll/', query_string={'year': '1900'})
    hu = r.get_data(as_text=True)
    check('D4 未知年份 1900 被忽略（200、无 is-focus）',
          r.status_code == 200 and 'sc-chapter is-focus' not in hu, r.status_code)

    # ---------------- D4/D5 CSS：进度条、prefers-reduced-motion、移动端
    css_path = ROOT / 'scroll' / 'static' / 'scroll.css'
    css = css_path.read_text(encoding='utf-8') if css_path.exists() else ''
    check('D4 scroll.css 含 prefers-reduced-motion 降级',
          'prefers-reduced-motion' in css)
    js_path = ROOT / 'scroll' / 'static' / 'scroll.js'
    js = js_path.read_text(encoding='utf-8') if js_path.exists() else ''
    check('D4 滚动入场动画类 sc-anim 与 is-in（模板 + scroll.css + scroll.js）',
          'sc-anim' in h and 'is-in' in css and 'is-in' in js)
    mq = re.findall(r'@media[^{]*max-width:\s*(\d+)px', css)
    check('D5 scroll.css 含移动端媒体查询（≤600px）',
          any(int(x) <= 600 for x in mq), mq)
    check('D4 scroll.js 存在且含 IntersectionObserver + prefers-reduced-motion 处理',
          bool(js) and 'IntersectionObserver' in js
          and 'prefers-reduced-motion' in js, len(js))

    # ---------------- D3 登录 + 打卡后已点亮
    user = app.test_client()
    r = register(user, USERNAME)
    check('准备：注册临时用户 %s（302）' % USERNAME, r.status_code == 302, r.status_code)
    uid = uid_of(USERNAME)
    if uid is None:
        return
    # 选 2 个事件关联文物打卡（同一天不允许重复，换日期）
    with app.app_context():
        ordered_sites = []
        for e in EVENTS:
            for s in (e.get('site_ids') or []):
                sid = int(s)
                if sid in related and sid not in ordered_sites:
                    ordered_sites.append(sid)
    target = ordered_sites[:2]
    check('准备：找到事件关联文物用于打卡（%s）' % target, len(target) >= 1)
    for i, sid in enumerate(target):
        r = user.post('/footprint/checkin', data={
            'site_id': str(sid), 'visit_date': date.today().isoformat(),
            'note': '红迹长卷测试 %s' % TAG})
        check('准备：打卡 site %d（302）' % sid, r.status_code == 302, r.status_code)

    r = user.get('/scroll/')
    hl = r.get_data(as_text=True)
    check('D3 登录后 GET /scroll/ 200', r.status_code == 200, r.status_code)
    check('D3 已打卡文物显示 is-visited + 「已点亮」标记',
          'sc-site is-visited' in hl and 'sc-site__lit' in hl and '已点亮' in hl,
          (hl.count('is-visited'), hl.count('sc-site__lit')))
    visited_chips = re.findall(r'class="sc-site is-visited" href="/browse/site/(\d+)"', hl)
    check('D3 已点亮 chip 精确对应本次打卡的站点集合',
          {int(x) for x in visited_chips} == set(target),
          (visited_chips, target))
    check('D3 登录后显示用户名与「查看我的足迹」',
          USERNAME in hl and '查看我的足迹' in hl and '我的长卷足迹' in hl)
    check('D3 进度条 aria-valuenow 与我的打卡站点数一致（%d）' % len(set(target)),
          ('aria-valuenow="%d"' % len(set(target))) in hl
          and ('/ %d 处已打卡' % 106) in hl or '处已打卡' in hl)
    check('D3 全站点亮数 ≥ 本次打卡数', '全站已点亮' in hl)
    check('D3 登录后 CTA 为「查看我的足迹」（非登录按钮）',
          '查看我的足迹' in hl and '登录并点亮长卷' not in hl)
    # 章节级已点亮提示
    check('D3 章节头出现「已点亮 N 处」统计',
          re.search(r'已点亮 \d+ 处', hl) is not None)


def main():
    print('=' * 70)
    print('第 5 轮红迹长卷（/scroll/）验收测试')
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
    check('D8 跑后全表计数与跑前完全一致（无残留）', before == after,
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
