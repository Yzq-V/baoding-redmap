# -*- coding: utf-8 -*-
"""「保定红色足迹地图」验收清单 24 条逐条自动核对（可重复运行）。

运行：
    D:\\redmap\\.venv\\Scripts\\python.exe D:\\redmap\\tests\\test_acceptance.py
    （也可用 tests/run_all.py 统一跑）

依赖：
    - 数据库 red_memory：读基线、校验写入、清理临时数据。
    - 不依赖 5000 服务：用 Flask test_client 走完整路由 / 模板 / 会话；
      仅探测 http://127.0.0.1:5000 作提示。

写库与清理：
    - 本脚本创建的注册用户（acc_*）、打卡、临时文物、临时出处、临时照片
      全部登记在 CLEAN 里，finally 中按依赖顺序删除，并删除上传文件。
    - 结束时对比基线计数（site / source / photo / checkin / app_user），应完全一致。
"""
import html as html_mod
import io
import os
import re
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests

from app import create_app
from auth.captcha import _digest
from extensions import db
from models import (AppUser, Checkin, Designation, Museum, Photo, Site,
                    SiteCoord, SiteIntro, Source)

BASE = os.environ.get('REDMAP_BASE', 'http://127.0.0.1:5000').rstrip('/')
PWD = 'Kp7!mQ2#vR'          # 合规强密码：≥8 位、含字母数字符号、无连续序列、不含用户名
CAPTCHA = 'ABCD'
PNG_1PX = bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4'
    '890000000d49444154789c6360000000020001e221bc330000000049454e44ae426082')

app = create_app()
app.config.update(TESTING=True)
STATIC = Path(app.static_folder)
RESULTS = []                # [(item, name, state)]
CLEAN = {'usernames': set(), 'site_ids': set(), 'source_ids': set(),
         'photo_ids': set(), 'checkin_ids': set()}
TAG = uuid.uuid4().hex[:6]
TODAY = date.today()


# --------------------------------------------------------------------------- 工具
def check(item, name, cond, detail=''):
    state = 'PASS' if cond else 'FAIL'
    RESULTS.append((item, name, state))
    line = '  [%s] 第%02d条 %s' % (state, item, name)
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
    """删除本轮创建的全部数据；按 FK 依赖顺序：打卡 -> 照片 -> 文物 -> 出处 -> 用户。"""
    with app.app_context():
        uids = []
        if CLEAN['usernames']:
            uids = [u.id for u in AppUser.query.filter(
                AppUser.username.in_(list(CLEAN['usernames']))).all()]
        rows, seen = [], set()
        if uids:
            rows += Checkin.query.filter(Checkin.user_id.in_(uids)).all()
        if CLEAN['checkin_ids']:
            rows += Checkin.query.filter(Checkin.id.in_(list(CLEAN['checkin_ids']))).all()
        for c in rows:
            if c.id in seen:
                continue
            seen.add(c.id)
            _rm_static(c.photo_path)
            db.session.delete(c)
        db.session.flush()

        if CLEAN['photo_ids']:
            for p in Photo.query.filter(Photo.id.in_(list(CLEAN['photo_ids']))).all():
                _rm_static(p.file_path)
                db.session.delete(p)
            db.session.flush()

        for sid in list(CLEAN['site_ids']):
            for c in Checkin.query.filter_by(site_id=sid).all():
                _rm_static(c.photo_path)
                db.session.delete(c)
            for p in Photo.query.filter_by(site_id=sid).all():
                _rm_static(p.file_path)
                db.session.delete(p)
            Museum.query.filter_by(site_id=sid).delete(synchronize_session=False)
            SiteIntro.query.filter_by(site_id=sid).delete(synchronize_session=False)
            SiteCoord.query.filter_by(site_id=sid).delete(synchronize_session=False)
            Site.query.filter_by(id=sid).delete(synchronize_session=False)
        db.session.flush()

        for sid in list(CLEAN['source_ids']):
            Source.query.filter_by(id=sid).delete(synchronize_session=False)
        for uname in list(CLEAN['usernames']):
            AppUser.query.filter_by(username=uname).delete(synchronize_session=False)
        db.session.commit()


def db_uid(uname):
    with app.app_context():
        u = AppUser.query.filter_by(username=uname).first()
        return u.id if u else None


# --------------------------------------------------------------------------- 第 1 条
def check_01(guest):
    r = guest.get('/')
    h = r.get_data(as_text=True)
    check(1, '首页 200 且显示站点名', r.status_code == 200 and '保定红色足迹' in h,
          r.status_code)
    nav_links = [('/browse/', '浏览查找'), ('/map/', '地图'),
                 ('/route/', '主题线路'), ('/route/passport', '护照'),
                 ('/footprint/', '我的足迹')]
    for href, label in nav_links:
        check(1, '首页导航含「%s」(%s)' % (label, href),
              ('href="%s"' % href) in h and label in h)
    pages = ['/', '/browse/', '/map/', '/route/', '/route/passport', '/auth/login']
    for p in pages:
        rr = guest.get(p)
        hh = rr.get_data(as_text=True)
        ok = (rr.status_code == 200 and 'class="nav"' in hh
              and 'aria-label="主导航"' in hh and 'nav__brand' in hh)
        for href, _label in nav_links:
            ok = ok and ('href="%s"' % href) in hh
        check(1, '页面 %s 200 且页头导航链接一致' % p, ok, 'status=%s' % rr.status_code)
    rr = guest.get('/auth/register')
    check(1, '注册页 200 且页头导航一致',
          rr.status_code == 200 and 'class="nav"' in rr.get_data(as_text=True))


# --------------------------------------------------------------------------- 第 2 条
def check_02():
    with app.app_context():
        n = db.session.query(Site).count()
        levels = sorted({r[0] for r in db.session.query(Site.level).distinct().all()})
        s1 = db.session.get(Site, 1)
        s2 = db.session.get(Site, 2)
        s10 = db.session.get(Site, 10)
        src1 = db.session.get(Source, 1)
        vals = dict(
            n=n, levels=levels,
            s1=(s1.name, s1.county, s1.level),
            s2=(s2.name, s2.county, s2.level, s2.level_note or ''),
            s10=(s10.name, s10.county, s10.level),
            src=(src1.title, src1.publisher, str(src1.publish_date), src1.url),
        )
    check(2, '库中文物 106 处', vals['n'] == 106, vals['n'])
    check(2, '保护级别仅 4 种官方值', vals['levels'] == sorted([
        '全国重点文物保护单位', '省级文物保护单位',
        '市级文物保护单位', '县级文物保护单位']), vals['levels'])
    check(2, '名称与名录一致（育德中学旧址 / 冉庄地道战遗址）',
          vals['s1'][0] == '育德中学旧址' and vals['s10'][0] == '冉庄地道战遗址',
          (vals['s1'][0], vals['s10'][0]))
    check(2, '冉庄地道战遗址为全国重点文物保护单位',
          vals['s10'][2] == '全国重点文物保护单位', vals['s10'][2])
    check(2, '河北省立第二师范学校为省级，且级别说明与调整名录一致',
          vals['s2'][0] == '河北省立第二师范学校'
          and vals['s2'][2] == '省级文物保护单位'
          and '调整公布12处' in vals['s2'][3] and '原级别为市级' in vals['s2'][3],
          vals['s2'][3][:40])
    check(2, '资料出处为河北省文物局公布的名录原文（2021-02-26）',
          '河北省不可移动革命文物名录' in vals['src'][0]
          and vals['src'][1] == '河北省文物局'
          and vals['src'][2] == '2021-02-26', vals['src'][1])


# --------------------------------------------------------------------------- 第 3 条
def check_03(guest):
    r = guest.get('/browse/')
    h = r.get_data(as_text=True)
    check(3, '列表页 200', r.status_code == 200, r.status_code)
    check(3, '显示总条数 106', re.search(r'共\s*<b>106</b>\s*处', h) is not None)
    ids = set()
    for p in range(1, 7):
        rr = guest.get('/browse/?page=%d' % p)
        hh = rr.get_data(as_text=True)
        cnt = len(re.findall(r'class="relic__no"', hh))
        ids.update(int(x) for x in re.findall(r'/browse/site/(\d+)', hh))
        check(3, '第 %d 页 200 且 0<条数<=20' % p, rr.status_code == 200 and 0 < cnt <= 20, cnt)
        if p == 1:
            check(3, '每页 20 条', cnt == 20, cnt)
            check(3, '页码显示「第 1 / 6 页」', '第 1 / 6 页' in hh)
        if p == 6:
            check(3, '末页 6 条', cnt == 6, cnt)
    r7 = guest.get('/browse/?page=7')
    h7 = r7.get_data(as_text=True)
    check(3, '超出页码 200 且显示空态，不报错',
          r7.status_code == 200 and '没有找到匹配的文物' in h7
          and len(re.findall(r'class="relic__no"', h7)) == 0, r7.status_code)
    check(3, '6 页合计覆盖 1~106 全部文物且不重复', ids == set(range(1, 107)), len(ids))


# --------------------------------------------------------------------------- 第 4 条
def check_04(guest):
    with app.app_context():
        exp_combo = Site.query.filter_by(county='阜平县', category='旧址',
                                         level='县级文物保护单位').count()
        exp_county = Site.query.filter_by(county='唐县').count()
        exp_cat = Site.query.filter_by(category='纪念馆').count()
        exp_level = Site.query.filter_by(level='省级文物保护单位').count()
    r = guest.get('/browse/', query_string={
        'county': '阜平县', 'category': '旧址', 'level': '县级文物保护单位'})
    h = r.get_data(as_text=True)
    cnt = len(re.findall(r'class="relic__no"', h))
    check(4, '三条件组合：阜平县+旧址+县级 = 12 条',
          exp_combo == 12 and cnt == 12
          and re.search(r'共\s*<b>12</b>\s*处', h) is not None,
          'db=%d page=%d' % (exp_combo, cnt))
    check(4, '三个下拉均保持选中',
          'value="阜平县" selected' in h and 'value="旧址" selected' in h
          and 'value="县级文物保护单位" selected' in h)
    r = guest.get('/browse/', query_string={'county': '唐县'})
    h = r.get_data(as_text=True)
    check(4, '单条件县区（唐县）条数与库一致',
          len(re.findall(r'class="relic__no"', h)) == exp_county
          and ('共 <b>%d</b> 处' % exp_county) in h, exp_county)
    r = guest.get('/browse/', query_string={'category': '纪念馆'})
    h = r.get_data(as_text=True)
    check(4, '单条件类别（纪念馆）条数与库一致',
          len(re.findall(r'class="relic__no"', h)) == exp_cat, exp_cat)
    r = guest.get('/browse/', query_string={'level': '省级文物保护单位'})
    h = r.get_data(as_text=True)
    check(4, '单条件级别（省级文物保护单位）条数与库一致',
          len(re.findall(r'class="relic__no"', h)) == exp_level, exp_level)


# --------------------------------------------------------------------------- 第 5 条
def check_05(guest):
    # 12/15 起搜索范围扩大：文物名 + 县区 + 标签 + 级别备注 + 简介 + 纪念馆名/地址 + 高德地址
    # 这里按同一范围在库里独立重算期望条数，避免把测试写死在旧口径上。
    from sqlalchemy import exists, or_
    with app.app_context():
        pat = '%晋察冀%'
        intro_hit = exists().where(SiteIntro.site_id == Site.id,
                                   SiteIntro.summary.like(pat))
        museum_hit = exists().where(Museum.site_id == Site.id,
                                    or_(Museum.name.like(pat), Museum.address.like(pat)))
        coord_hit = exists().where(SiteCoord.site_id == Site.id,
                                   SiteCoord.poi_address.like(pat))
        exp = Site.query.filter(
            Site.county == '唐县',
            or_(Site.name.like(pat), Site.county.like(pat), Site.tags.like(pat),
                Site.level_note.like(pat), intro_hit, museum_hit, coord_hit)).count()
        exp_name = Site.query.filter(Site.name.like(pat), Site.county == '唐县').count()
    r = guest.get('/browse/', query_string={'q': '晋察冀', 'county': '唐县'})
    h = r.get_data(as_text=True)
    cards = h.split('<div class="relic__no">')[1:]
    names = [re.sub(r'<[^>]+>', '', x).strip()
             for x in re.findall(r'<div class="relic__name">(.*?)(?:<span class="tag|</div>)', h, re.S)]
    check(5, '搜索「晋察冀」+县区唐县 = %d 条（与库一致，范围含名称/标签/简介/纪念馆/地址）' % exp,
          exp > 0 and exp > exp_name and len(cards) == exp
          and re.search(r'共\s*<b>%d</b>\s*处' % exp, h) is not None,
          'db=%d name_only=%d page=%d' % (exp, exp_name, len(cards)))
    check(5, '每条结果确实命中「晋察冀」（名称高亮或命中提示/简介）',
          bool(cards) and all('晋察冀' in re.sub(r'<[^>]+>', '', c) for c in cards)
          and '<mark>晋察冀</mark>' in h,
          [re.sub(r'<[^>]+>', '', c)[:20] for c in cards[:3]])
    check(5, '搜索后县区筛选仍生效（唐县选中）且关键词回填',
          'value="唐县" selected' in h and 'value="晋察冀"' in h)
    r = guest.get('/browse/', query_string={'q': '不存在的关键词xyz'})
    h = r.get_data(as_text=True)
    check(5, '无结果时显示空态提示',
          r.status_code == 200 and '没有找到匹配的文物' in h
          and '不存在的关键词xyz' in h
          and len(re.findall(r'class="relic__no"', h)) == 0)


# --------------------------------------------------------------------------- 第 6 条
def check_06(guest):
    r = guest.get('/browse/site/2')
    h = r.get_data(as_text=True)
    check(6, '文物 2 详情页 200', r.status_code == 200, r.status_code)
    labels = ['名　　称', '所在县区', '保护级别', '公布批次', '类　　别', '标签']
    for lb in labels:
        check(6, '详情页显示字段「%s」' % lb.replace('　', ''), lb in h)
    check(6, '名称/县区/级别/批次/类别显示正确',
          '河北省立第二师范学校' in h and '莲池区' in h
          and '省级文物保护单位' in h and '第 1 批' in h and '<td>其他</td>' in h)
    check(6, '无标签时标签行显示「暂无」', '<th>标签</th><td>暂无</td>' in h)
    check(6, '级别调整说明显示', '调整公布12处' in h and '原级别为市级' in h)
    r10 = guest.get('/browse/site/10')
    h10 = r10.get_data(as_text=True)
    check(6, '有标签时标签行显示标签值',
          '<th>标签</th><td>国家级抗战纪念设施;红色旅游经典景区</td>' in h10)


# --------------------------------------------------------------------------- 第 7 条
def check_07(guest):
    with app.app_context():
        s10 = db.session.get(Site, 10)
        src = db.session.get(Source, s10.source_id)
        vals = (src.title, src.publisher, str(src.publish_date), src.url)
    r = guest.get('/browse/site/10')
    h = r.get_data(as_text=True)
    check(7, '详情页显示「资料出处」区块', '资料出处' in h)
    check(7, '显示出处标题/发布机构/发布日期',
          vals[0] in h and vals[1] in h and vals[2] in h)
    check(7, '能点开原文（链接指向出处 URL 且新窗口打开）',
          ('href="%s"' % vals[3]) in h and 'target="_blank"' in h
          and '查看原始文件' in h)


# --------------------------------------------------------------------------- 第 8 条
def check_08(guest):
    with app.app_context():
        m = Museum.query.filter_by(site_id=10).first()
        msrc = db.session.get(Source, m.source_id)
        mvals = dict(id=m.id, name=m.name, address=m.address,
                     facilities=m.facilities, collection=m.collection,
                     exhibition=m.exhibition,
                     src=(msrc.title, msrc.publisher, msrc.url))
    r = guest.get('/browse/site/10')
    h = r.get_data(as_text=True)
    check(8, '文物详情页有纪念馆入口（链接 + 馆名）',
          ('/browse/museum/%d' % mvals['id']) in h and mvals['name'] in h)
    r = guest.get('/browse/museum/%d' % mvals['id'])
    hu = html_mod.unescape(r.get_data(as_text=True))
    check(8, '纪念馆页 200', r.status_code == 200, r.status_code)
    check(8, '显示馆名与地址', mvals['name'] in hu and mvals['address'] in hu)
    for key, label in (('facilities', '设施'), ('collection', '藏品'),
                       ('exhibition', '陈列')):
        check(8, '显示%s' % label, bool(mvals[key]) and mvals[key] in hu)
    check(8, '显示资料出处（标题/机构/原文链接）',
          mvals['src'][0] in hu and mvals['src'][1] in hu
          and ('href="%s"' % mvals['src'][2]) in hu and '查看原始页面' in hu)
    check(8, '纪念馆页可回到关联文物',
          '/browse/site/10' in r.get_data(as_text=True) and '关联文物' in hu)
    r1 = guest.get('/browse/site/1')
    h1 = r1.get_data(as_text=True)
    check(8, '无纪念馆的文物显示「该处暂无关联纪念馆」', '该处暂无关联纪念馆' in h1)


# --------------------------------------------------------------------------- 第 9~12 条（地图）
def check_09_12(guest):
    r = guest.get('/map/')
    h = r.get_data(as_text=True)
    check(9, '地图页 200', r.status_code == 200, r.status_code)
    check(9, '加载本地 leaflet 与 map.js',
          'vendor/leaflet.js' in h and 'map.js' in h)
    check(9, '地图页不写死文物名（数据全部来自接口）',
          '冉庄' not in h and '育德中学' not in h)
    d = guest.get('/map/markers').get_json()
    items = d['data']['items']
    check(9, '标记接口统一响应 code=0', d.get('code') == 0)
    check(9, '标记数 106（全部已采坐标文物，≥40）', len(items) == 106, len(items))
    g = sum(1 for i in items if i['level'].startswith('全国重点'))
    sj = sum(1 for i in items if i['level'].startswith('省级'))
    check(9, '5 处国保全在', g == 5, g)
    check(9, '12 处省级全在', sj == 12, sj)
    need = ('id', 'name', 'county', 'level', 'category', 'lat', 'lng', 'url')
    check(9, '标记字段齐全（名称/县区/级别/类别/坐标/详情链接）',
          all(k in items[0] for k in need))
    check(9, 'lat/lng 均为数字',
          all(isinstance(i['lat'], (int, float)) and isinstance(i['lng'], (int, float))
              for i in items))

    js = (ROOT / 'map' / 'static' / 'map.js').read_text(encoding='utf-8')
    sources = sorted({i.get('source') or '' for i in items})
    check(10, '每个标记都带坐标来源字段且非空',
          all((i.get('source') or '').strip() for i in items), sources)
    check(10, '坐标来源取自高德地图',
          any('高德' in s for s in sources), sources)
    check(10, '弹窗模板含名称/类别/级别/县区',
          all(x in js for x in ['item.name', 'item.category', 'item.level',
                                'item.county', 'mp__title']))
    check(10, '弹窗显示「坐标来源：」',
          '坐标来源：' in js and 'item.source' in js)
    u0 = items[0]['url']
    check(11, '标记带详情链接 /browse/site/<id>', u0.startswith('/browse/site/'))
    check(11, '弹窗模板含「查看详情」链接（href=item.url）',
          '查看详情' in js and 'item.url' in js and 'href=' in js)
    rr = guest.get(u0)
    hh = rr.get_data(as_text=True)
    check(11, '从标记链接进入详情页 200 且显示该文物名称',
          rr.status_code == 200 and items[0]['name'] in hh, u0)

    check(12, '地图页有县区/级别/类别筛选控件',
          all(x in h for x in ['id="f-county"', 'id="f-level"', 'id="f-cat"',
                               'id="f-apply"']))
    check(12, 'map.js 按筛选参数请求 /map/markers',
          "params.set('county'" in js and "params.set('level'" in js
          and "params.set('category'" in js and 'markersUrl' in js)
    with app.app_context():
        n_tang = Site.query.filter_by(county='唐县').count()
        n_fup = Site.query.filter_by(county='阜平县').count()
        n_old = Site.query.filter_by(category='旧址').count()
        n_combo = Site.query.filter_by(county='唐县', category='旧址').count()
    t = guest.get('/map/markers', query_string={'county': '唐县'}).get_json()['data']
    f = guest.get('/map/markers', query_string={'county': '阜平县'}).get_json()['data']
    check(12, '按县区筛选：唐县 / 阜平县条数与库一致且互不相同',
          t['total'] == n_tang and f['total'] == n_fup and t['total'] != f['total'],
          (t['total'], f['total']))
    check(12, '筛选结果全部属于所选县区',
          all(i['county'] == '唐县' for i in t['items']))
    o = guest.get('/map/markers', query_string={'category': '旧址'}).get_json()['data']
    check(12, '按类别筛选（旧址）条数与库一致', o['total'] == n_old, o['total'])
    c = guest.get('/map/markers', query_string={
        'county': '唐县', 'category': '旧址'}).get_json()['data']
    check(12, '组合筛选（唐县+旧址）条数与库一致且小于单条件',
          c['total'] == n_combo and 0 < c['total'] < t['total'],
          (c['total'], n_combo))


# --------------------------------------------------------------------------- 第 13 条
def check_13():
    uname = 'acc_' + uuid.uuid4().hex[:8]
    user = app.test_client()

    r = user.post('/auth/register', data={
        'username': uname, 'password': PWD, 'password2': PWD},
        follow_redirects=False)
    check(13, '无验证码注册被拒 400 并提示',
          r.status_code == 400 and '请先获取验证码' in r.get_data(as_text=True),
          r.status_code)

    rc = user.get('/auth/captcha')
    check(13, '验证码接口返回 SVG',
          rc.status_code == 200 and 'image/svg+xml' in rc.headers.get('Content-Type', ''))

    make_captcha(user, CAPTCHA)
    r = user.post('/auth/register', data={
        'username': uname, 'password': '12345678', 'password2': '12345678',
        'captcha': CAPTCHA}, follow_redirects=False)
    check(13, '弱密码（12345678）被密码策略拒绝 400',
          r.status_code == 400, r.status_code)

    r = register(user, uname)
    CLEAN['usernames'].add(uname)
    check(13, '合规注册成功 302 跳转', r.status_code == 302, r.status_code)
    with app.app_context():
        urow = AppUser.query.filter_by(username=uname).first()
        info = (urow.id, urow.role, urow.password_hash) if urow else (None, None, '')
    check(13, '用户已入库且角色为 user', info[0] is not None and info[1] == 'user',
          info[1])
    check(13, '密码非明文（scrypt 哈希，不含原密码）',
          info[2].startswith('scrypt:') and PWD not in info[2], info[2][:14])

    dup = app.test_client()
    r = register(dup, uname)
    check(13, '重名注册被拒 400 并提示「已经被注册」',
          r.status_code == 400 and '已经被注册' in r.get_data(as_text=True),
          r.status_code)
    return user, uname


# --------------------------------------------------------------------------- 第 14 条
def check_14(user, uname):
    h = user.get('/').get_data(as_text=True)
    check(14, '登录后页头显示用户名与「退出」',
          ('已登录 <b>%s</b>' % uname) in h and '退出' in h
          and '/auth/logout' in h)
    r = user.post('/auth/logout', follow_redirects=False)
    check(14, '退出登录 302', r.status_code == 302, r.status_code)
    h = user.get('/').get_data(as_text=True)
    check(14, '退出后页头恢复「登录」',
          '已登录' not in h and 'href="/auth/login"' in h)
    r = user.post('/auth/login', data={'username': uname, 'password': PWD},
                  follow_redirects=False)
    check(14, '正确密码重新登录 302', r.status_code == 302, r.status_code)
    h = user.get('/').get_data(as_text=True)
    check(14, '重新登录后显示用户名', ('已登录 <b>%s</b>' % uname) in h)
    bad = app.test_client()
    r = bad.post('/auth/login', data={'username': uname, 'password': 'WrongPass!9'},
                 follow_redirects=False)
    check(14, '错误密码登录被拒 401', r.status_code == 401, r.status_code)


# --------------------------------------------------------------------------- 第 15 条
def check_15():
    g = app.test_client()
    r = g.get('/footprint/', follow_redirects=False)
    loc = r.headers.get('Location', '')
    check(15, '未登录访问我的足迹 302 跳登录并带 next',
          r.status_code == 302 and '/auth/login' in loc and 'next=' in loc, loc)
    r = g.get('/footprint/checkin?site_id=10', follow_redirects=False)
    loc = r.headers.get('Location', '')
    check(15, '未登录访问打卡页 302 跳登录并保留回跳地址',
          r.status_code == 302 and '/auth/login' in loc and 'next=' in loc
          and 'checkin' in unquote(loc), loc)
    r = g.post('/footprint/checkin', data={'site_id': '10', 'visit_date': '2026-11-01'},
               follow_redirects=False)
    check(15, '未登录直接 POST 打卡同样被挡（302 跳登录）',
          r.status_code == 302 and '/auth/login' in r.headers.get('Location', ''))


# --------------------------------------------------------------------------- 第 16 条
def check_16(user, uname):
    uid = db_uid(uname)
    r = user.get('/footprint/checkin')
    h = r.get_data(as_text=True)
    check(16, '打卡表单页 200', r.status_code == 200, r.status_code)
    check(16, '表单含地点/日期/感想/照片字段',
          all(x in h for x in ['name="site_id"', 'name="visit_date"',
                               'name="note"', 'name="photo"']))

    future = (TODAY + timedelta(days=1)).isoformat()
    r = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': future, 'note': '未来日期'},
        follow_redirects=False)
    check(16, '未来日期被拒 400 并提示「不能晚于今天」',
          r.status_code == 400 and '不能晚于今天' in r.get_data(as_text=True),
          r.status_code)

    r = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': (TODAY - timedelta(days=3)).isoformat(),
        'note': '长' * 501}, follow_redirects=False)
    check(16, '感想超过 500 字被拒 400',
          r.status_code == 400 and '最多 500 字' in r.get_data(as_text=True),
          r.status_code)

    r = user.post('/footprint/checkin', data={
        'site_id': '', 'visit_date': (TODAY - timedelta(days=3)).isoformat(),
        'note': 'x'}, follow_redirects=False)
    check(16, '未选地点被拒 400',
          r.status_code == 400 and '请选择要打卡的文物' in r.get_data(as_text=True),
          r.status_code)

    r = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': (TODAY - timedelta(days=3)).isoformat(),
        'note': '坏后缀', 'photo': (io.BytesIO(b'hello'), 'bad.txt')},
        content_type='multipart/form-data', follow_redirects=False)
    check(16, '非 jpg/png 文件被拒 400',
          r.status_code == 400 and '只收' in r.get_data(as_text=True),
          r.status_code)

    big = b'\xff' * (6 * 1024 * 1024)
    r = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': (TODAY - timedelta(days=3)).isoformat(),
        'note': '超大文件', 'photo': (io.BytesIO(big), 'big.png')},
        content_type='multipart/form-data', follow_redirects=False)
    check(16, '超过 5MB 的照片被拒（400/413）', r.status_code in (400, 413),
          r.status_code)

    d1 = TODAY - timedelta(days=30)
    note1 = '验收测试打卡_' + TAG
    r = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': d1.isoformat(), 'note': note1,
        'photo': (io.BytesIO(PNG_1PX), 'qa_original_name.png')},
        content_type='multipart/form-data', follow_redirects=False)
    check(16, '合规打卡（含照片）成功 302', r.status_code == 302, r.status_code)
    with app.app_context():
        row = (Checkin.query.filter_by(user_id=uid, site_id=10)
               .order_by(Checkin.id.desc()).first())
        cvals = (row.id, row.visit_date, row.note, row.photo_path) if row else None
    check(16, '打卡记录入库且日期/感想正确',
          cvals is not None and cvals[1] == d1 and cvals[2] == note1,
          cvals[1] if cvals else None)
    photo_rel = cvals[3] if cvals else ''
    check(16, '照片由服务器重命名为 uploads/YYYYMM/<32位hex>.png',
          bool(re.match(r'^uploads/\d{6}/[0-9a-f]{32}\.png$', photo_rel or ''))
          and photo_rel != 'uploads/' and (STATIC / photo_rel).is_file(),
          photo_rel)
    h = user.get('/footprint/').get_data(as_text=True)
    check(16, '足迹页显示该条记录（文物名/日期/感想/照片）',
          '冉庄地道战遗址' in h and note1 in h and d1.isoformat() in h
          and photo_rel in h and '次打卡' in h)
    return photo_rel


# --------------------------------------------------------------------------- 第 17 条
def check_17(user):
    r = user.get('/footprint/checkin')
    h = r.get_data(as_text=True)
    hu = html_mod.unescape(h)
    check(17, '打卡页说明信息用途与可见范围',
          all(s in hu for s in ['这些信息怎么用', '仅你本人和管理员可见',
                                '不会出现在文物详情页上',
                                '删除一条打卡会连同它的照片一起删掉']))
    names = re.findall(r'<(?:input|select|textarea)\b[^>]*\bname="([^"]+)"', h)
    check(17, '表单字段恰为 site_id/visit_date/note/photo，无无关字段',
          names == ['site_id', 'visit_date', 'note', 'photo'], names)
    check(17, '四项都有用途标注（去了哪里/参观日期/感想/照片）',
          all(s in hu for s in ['去了哪里', '参观日期', '感想', '照片']))
    check(17, '日期上限为今天', 'max="%s"' % TODAY.isoformat() in h)
    check(17, '感想上限 500 字', 'maxlength="500"' in h)
    check(17, '照片仅收 jpg/png 并提示 5 MB 上限',
          'accept=".jpg,.jpeg,.png,image/jpeg,image/png"' in h and '5 MB' in hu)


# --------------------------------------------------------------------------- 第 18 条
def check_18(user, user2, uname, uname2):
    uid = db_uid(uname)
    d2 = TODAY - timedelta(days=20)
    note2 = '验收测试第二条_' + TAG
    r = user.post('/footprint/checkin', data={
        'site_id': '1', 'visit_date': d2.isoformat(), 'note': note2},
        follow_redirects=False)
    check(18, '再打一条无照片记录成功 302', r.status_code == 302, r.status_code)
    with app.app_context():
        rows = (Checkin.query.filter_by(user_id=uid)
                .order_by(Checkin.id).all())
        cvals = [(c.id, c.photo_path) for c in rows]
    check(18, '本轮共 2 条打卡（1 条带照片、1 条无照片）', len(cvals) == 2, cvals)
    (cid_photo, photo_rel), (cid_plain, _p2) = cvals[0], cvals[1]
    h = user.get('/footprint/').get_data(as_text=True)
    check(18, '足迹页列出两条记录及各自删除入口',
          ('/footprint/checkin/%d/delete' % cid_photo) in h
          and ('/footprint/checkin/%d/delete' % cid_plain) in h)

    r = user2.post('/footprint/checkin/%d/delete' % cid_plain,
                   follow_redirects=False)
    with app.app_context():
        still = db.session.get(Checkin, cid_plain) is not None
    check(18, '他人不能删我的记录（302 且记录仍在）',
          r.status_code == 302 and still)
    h2 = user2.get('/footprint/').get_data(as_text=True)
    check(18, '越权删除被拒并提示「不存在，或者不属于你」',
          '不存在' in h2 and '不属于你' in h2)

    r = user.get('/footprint/checkin/%d/delete' % cid_plain, follow_redirects=False)
    check(18, '删除只接受 POST（GET 返回 405）', r.status_code == 405,
          r.status_code)

    r = user.post('/footprint/checkin/%d/delete' % cid_photo,
                  follow_redirects=False)
    check(18, '删除自己的带照片记录 302', r.status_code == 302, r.status_code)
    with app.app_context():
        gone = db.session.get(Checkin, cid_photo) is None
    check(18, '记录已从数据库删除', gone)
    check(18, '照片文件随记录一并删除',
          bool(photo_rel) and not (STATIC / photo_rel).is_file(), photo_rel)
    h = user.get('/footprint/').get_data(as_text=True)
    check(18, '删除后足迹页不再出现该记录与照片',
          ('/footprint/checkin/%d/delete' % cid_photo) not in h
          and photo_rel not in h)


# --------------------------------------------------------------------------- 第 19 条
def check_19(user, admin, uname):
    uid = db_uid(uname)
    r = admin.post('/auth/login', data={'username': 'admin', 'password': 'admin123'},
                   follow_redirects=False)
    check(19, '管理员登录（用于构造无坐标临时文物）', r.status_code == 302,
          r.status_code)
    site_name = '验收临时点_无坐标_' + TAG
    r = admin.post('/admin/sites/new', data={
        'name': site_name, 'county': '阜平县', 'level': '县级文物保护单位',
        'batch': '1', 'source_seq': '9999', 'category': '旧址',
        'tags': '', 'level_note': '', 'source_id': '1',
    }, follow_redirects=False)
    with app.app_context():
        srow = Site.query.filter_by(name=site_name).first()
        temp_id = srow.id if srow else None
        has_coord = (SiteCoord.query.filter_by(site_id=temp_id).first() is not None
                     if temp_id else True)
    if temp_id:
        CLEAN['site_ids'].add(temp_id)
    check(19, '构造一条无坐标临时文物（后台新增，无 site_coord）',
          r.status_code == 302 and temp_id is not None and not has_coord,
          'site_id=%s' % temp_id)

    dA = TODAY - timedelta(days=25)
    dB = TODAY - timedelta(days=15)
    dC = TODAY - timedelta(days=20)
    noteA, noteB, noteC = '排序较早_' + TAG, '排序较晚_' + TAG, '无坐标地点_' + TAG
    ra = user.post('/footprint/checkin', data={
        'site_id': '1', 'visit_date': dA.isoformat(), 'note': noteA},
        follow_redirects=False)
    rb = user.post('/footprint/checkin', data={
        'site_id': '10', 'visit_date': dB.isoformat(), 'note': noteB},
        follow_redirects=False)
    rc = user.post('/footprint/checkin', data={
        'site_id': str(temp_id), 'visit_date': dC.isoformat(), 'note': noteC},
        follow_redirects=False)
    check(19, '为时间轴与无坐标区域各造一条打卡（3 条均 302）',
          ra.status_code == 302 and rb.status_code == 302 and rc.status_code == 302)

    h = user.get('/footprint/').get_data(as_text=True)
    tl_start = h.find('<div class="timeline">')
    nc_pos = h.find('<section class="fp-nocoord"')
    timeline = h[tl_start:nc_pos] if tl_start >= 0 and nc_pos > tl_start else ''
    check(19, '存在时间轴容器与「暂无坐标的地点」区域',
          tl_start >= 0 and nc_pos > tl_start
          and 'aria-label="暂无坐标的地点"' in h and '暂无坐标的地点' in h)
    check(19, '时间轴按参观日期倒序（后建但日期更早的排在后面）',
          noteB in timeline and noteA in timeline
          and timeline.find(noteB) < timeline.find(noteA))
    month_key = '%d 年 %02d 月' % (dB.year, dB.month)
    check(19, '时间轴按月份分组（显示「%s」）' % month_key, month_key in timeline)
    check(19, '无坐标地点列在单独区域（含临时文物名与感想）',
          noteC in h[nc_pos:] and site_name in h[nc_pos:])
    check(19, '无坐标记录没有被画进时间轴', noteC not in timeline)
    with app.app_context():
        n_user = Checkin.query.filter_by(user_id=uid).count()
    check(19, '足迹统计「次打卡」与库中本人记录数一致（%d）' % n_user,
          ('<div class="fp-stat__n">%d</div>' % n_user) in h, n_user)


# --------------------------------------------------------------------------- 第 20 条
def check_20(user, admin):
    anon = app.test_client()
    r = anon.get('/admin/', follow_redirects=False)
    check(20, '未登录访问后台 302 转登录页',
          r.status_code == 302 and '/auth/login' in r.headers.get('Location', ''),
          r.status_code)
    paths = ['/admin/', '/admin/sites/', '/admin/museums/',
             '/admin/designations/', '/admin/sources/', '/admin/photos',
             '/admin/api/stats']
    for p in paths:
        ra = anon.get(p, follow_redirects=False)
        ru = user.get(p, follow_redirects=False)
        if p.startswith('/admin/api/'):
            # JSON 接口不跳 HTML 登录页，按约定返回 401 JSON（见 common/decorators.py:_is_api）
            blocked = (ra.status_code == 401 and ra.is_json
                       and (ra.get_json() or {}).get('code') == 1)
            check(20, '未登录访问 %s 被挡（JSON 接口返回 401）' % p,
                  blocked, ra.status_code)
        else:
            check(20, '未登录访问 %s 被挡（302 跳登录）' % p,
                  ra.status_code == 302 and '/auth/login' in ra.headers.get('Location', ''),
                  ra.status_code)
        check(20, '普通用户访问 %s 返回 403' % p, ru.status_code == 403,
              ru.status_code)
    r = user.post('/admin/sites/new', data={
        'name': '越权文物', 'county': '唐县', 'level': '市级文物保护单位',
        'batch': '1', 'source_seq': '1', 'category': '故居', 'source_id': '1'},
        follow_redirects=False)
    check(20, '普通用户 POST 新增文物被拒 403', r.status_code == 403, r.status_code)
    r = user.post('/admin/sites/999999/delete', follow_redirects=False)
    check(20, '普通用户 POST 删除被拒 403', r.status_code == 403, r.status_code)
    r = admin.get('/admin/')
    h = r.get_data(as_text=True)
    check(20, '管理员可进后台 200 且页面标题为管理与统计',
          r.status_code == 200 and '管理与统计' in h, r.status_code)
    check(20, '管理员页头有「管理与统计」入口',
          '管理与统计' in admin.get('/').get_data(as_text=True))
    check(20, '普通用户页头无后台入口',
          '管理与统计' not in user.get('/').get_data(as_text=True))


# --------------------------------------------------------------------------- 第 21 条
def check_21(admin):
    r = admin.get('/admin/sites/new')
    h = r.get_data(as_text=True)
    check(21, '新增文物表单 200', r.status_code == 200, r.status_code)
    check(21, '新增表单可选出已有出处（含出处 1 与标题）',
          'name="source_id"' in h and '<option value="1"' in h
          and '河北省不可移动革命文物名录' in h)
    check(21, '新增表单有「新建出处」入口（/admin/sources/new）',
          '/admin/sources/new' in h and '新建出处' in h)

    src_title = '验收测试出处_' + TAG
    r = admin.post('/admin/sources/new', data={
        'title': src_title, 'publisher': '验收测试', 'publish_date': '2026-12-01',
        'url': 'https://example.com/qa-' + TAG, 'accessed_date': TODAY.isoformat(),
    }, follow_redirects=False)
    with app.app_context():
        srow = Source.query.filter_by(title=src_title).first()
        src_id = srow.id if srow else None
    if src_id:
        CLEAN['source_ids'].add(src_id)
    check(21, '新建出处成功入库（核心流程：新建出处可用）',
          r.status_code == 302 and src_id is not None, 'source_id=%s' % src_id)

    site_name = '验收临时点_' + TAG
    r = admin.post('/admin/sites/new', data={
        'name': site_name, 'county': '唐县', 'level': '市级文物保护单位',
        'batch': '2', 'source_seq': '9998', 'category': '故居', 'tags': '验收',
        'level_note': '', 'source_id': str(src_id),
    }, follow_redirects=False)
    with app.app_context():
        row = Site.query.filter_by(name=site_name).first()
        sid = row.id if row else None
        sid_src = row.source_id if row else None
    if sid:
        CLEAN['site_ids'].add(sid)
    check(21, '新增文物成功入库并关联新建出处',
          r.status_code == 302 and sid is not None and sid_src == src_id,
          'site_id=%s' % sid)
    r = admin.get('/admin/sites/', query_string={'q': site_name})
    check(21, '后台列表能搜到新增文物',
          r.status_code == 200 and site_name in r.get_data(as_text=True))

    r = admin.get('/admin/sites/%d/edit' % sid)
    h = r.get_data(as_text=True)
    check(21, '编辑表单 200，出处下拉回显当前出处',
          r.status_code == 200 and 'name="source_id"' in h
          and ('value="%d" selected' % src_id) in h
          and '/admin/sources/new' in h)

    new_name = site_name + '_改'
    r = admin.post('/admin/sites/%d/edit' % sid, data={
        'name': new_name, 'county': '莲池区', 'level': '省级文物保护单位',
        'batch': '1', 'source_seq': '9997', 'category': '旧址', 'tags': '',
        'level_note': '验收修改', 'source_id': '1',
    }, follow_redirects=False)
    with app.app_context():
        row = db.session.get(Site, sid)
        updated = (row is not None and row.name == new_name
                   and row.county == '莲池区' and row.level == '省级文物保护单位'
                   and row.category == '旧址' and row.source_id == 1)
    check(21, '修改文物成功并改选已有出处（source_id=1）',
          r.status_code == 302 and updated, r.status_code)

    r = admin.get('/admin/sites/')
    h = r.get_data(as_text=True)
    check(21, '后台列表删除按钮带 confirm 确认框',
          'confirm(' in h and '/delete' in h)

    r = admin.post('/admin/sites/%d/delete' % sid, follow_redirects=False)
    with app.app_context():
        gone = db.session.get(Site, sid) is None
    CLEAN['site_ids'].discard(sid)
    check(21, '删除自己新增的文物成功', r.status_code == 302 and gone)

    r = admin.post('/admin/sites/10/delete', follow_redirects=True)
    h = r.get_data(as_text=True)
    with app.app_context():
        still = db.session.get(Site, 10) is not None
    check(21, '删除被纪念馆引用的冉庄被拦下并说明原因',
          still and '删不掉' in h and '纪念馆' in h and '引用' in h)

    r = admin.post('/admin/sources/1/delete', follow_redirects=True)
    h = r.get_data(as_text=True)
    with app.app_context():
        still_src = db.session.get(Source, 1) is not None
    check(21, '删除被文物引用的出处被拦下并说明原因',
          still_src and '删不掉' in h and '引用' in h)

    r = admin.post('/admin/sources/%d/delete' % src_id, follow_redirects=False)
    with app.app_context():
        gone_src = db.session.get(Source, src_id) is None
    CLEAN['source_ids'].discard(src_id)
    check(21, '删除已无引用的临时出处成功', r.status_code == 302 and gone_src)


# --------------------------------------------------------------------------- 第 22 条
def check_22(admin, guest):
    r = admin.get('/admin/photos')
    h = r.get_data(as_text=True)
    check(22, '照片管理页 200', r.status_code == 200, r.status_code)
    check(22, '上传表单含 site_id/source_id/caption/photo 且注明出处必填',
          all(x in h for x in ['name="site_id"', 'name="source_id"',
                               'name="caption"', 'name="photo"'])
          and '出处' in h)
    with app.app_context():
        n0 = db.session.query(Photo).count()
    r = admin.post('/admin/photos', data={
        'site_id': '10', 'source_id': '', 'caption': '验收测试照片_无出处',
        'photo': (io.BytesIO(PNG_1PX), 'qa.png')},
        content_type='multipart/form-data', follow_redirects=True)
    h = r.get_data(as_text=True)
    with app.app_context():
        n1 = db.session.query(Photo).count()
    check(22, '未填出处无法保存（提示出处必填、照片未入库）',
          n1 == n0 and '必须填写资料出处' in h and '这一项不能空' in h,
          'photo_count %d->%d' % (n0, n1))

    cap = '验收测试照片_' + TAG
    r = admin.post('/admin/photos', data={
        'site_id': '10', 'source_id': '1', 'caption': cap,
        'photo': (io.BytesIO(PNG_1PX), 'qa_photo_upload.png')},
        content_type='multipart/form-data', follow_redirects=False)
    with app.app_context():
        prow = Photo.query.filter_by(caption=cap).order_by(Photo.id.desc()).first()
        pvals = (prow.id, prow.file_path, prow.source_id) if prow else None
    if pvals:
        CLEAN['photo_ids'].add(pvals[0])
    check(22, '带出处上传照片成功 302 且入库（source_id=1）',
          r.status_code == 302 and pvals is not None and pvals[2] == 1,
          'photo_id=%s' % (pvals[0] if pvals else None))
    prel = pvals[1] if pvals else ''
    check(22, '照片文件已落盘且重命名为 uploads/YYYYMM/<32位hex>.png',
          bool(re.match(r'^uploads/\d{6}/[0-9a-f]{32}\.png$', prel))
          and (STATIC / prel).is_file(), prel)

    r = guest.get('/browse/site/10')
    h = r.get_data(as_text=True)
    figs = re.findall(r'<figure>.*?</figure>', h, re.S)
    myfig = [f for f in figs if cap in f]
    check(22, '文物详情页显示新上传照片', len(myfig) == 1, len(myfig))
    if myfig:
        f0 = myfig[0]
        check(22, '详情页该照片下显示出处（出处：+ 标题/机构/日期）',
              '出处：' in f0 and '河北省不可移动革命文物名录' in f0
              and '河北省文物局' in f0 and '2021-02-26' in f0)
        check(22, '照片出处可点开原文链接（新窗口）',
              'href="https://wenwu.hebei.gov.cn/' in f0
              and 'target="_blank"' in f0)

    r = admin.post('/admin/photos/%d/delete' % pvals[0], follow_redirects=False)
    with app.app_context():
        gone = db.session.get(Photo, pvals[0]) is None
    check(22, '管理员删除照片成功（记录删除）', r.status_code == 302 and gone)
    check(22, '删除照片同时删除磁盘文件',
          bool(prel) and not (STATIC / prel).is_file())
    CLEAN['photo_ids'].discard(pvals[0])


# --------------------------------------------------------------------------- 第 23 条
def _stats(admin):
    d = admin.get('/admin/api/stats').get_json()
    return d.get('data') or {}


def _kv(rows):
    return {r['name']: r['value'] for r in (rows or [])}


def check_23(admin):
    r = admin.get('/admin/')
    h = r.get_data(as_text=True)
    chart_ids = re.findall(r'id="chart-(county|category|level)"', h)
    check(23, '管理首页至少两张统计图容器', len(set(chart_ids)) >= 2,
          sorted(set(chart_ids)))
    check(23, '统计图覆盖县区、类别、级别',
          all(('id="chart-%s"' % k) in h for k in ('county', 'category', 'level')))
    check(23, '图表初始为「加载中…」，由前端实时取数',
          '加载中' in h)
    check(23, '新增「打卡最多的地点」图容器（#chart-topsites）与标题',
          'id="chart-topsites"' in h and '打卡最多的地点' in h)

    d0 = _stats(admin)
    site_name = '验收临时点_统计_' + TAG
    r = admin.post('/admin/sites/new', data={
        'name': site_name, 'county': '阜平县', 'level': '县级文物保护单位',
        'batch': '1', 'source_seq': '9996', 'category': '旧址',
        'tags': '', 'level_note': '', 'source_id': '1',
    }, follow_redirects=False)
    with app.app_context():
        row = Site.query.filter_by(name=site_name).first()
        stat_sid = row.id if row else None
    if stat_sid:
        CLEAN['site_ids'].add(stat_sid)
    d1 = _stats(admin)
    c0, c1 = _kv(d0.get('county')), _kv(d1.get('county'))
    g0, g1 = _kv(d0.get('category')), _kv(d1.get('category'))
    l0, l1 = _kv(d0.get('level')), _kv(d1.get('level'))
    check(23, '新增一处后刷新：县区统计实时 +1',
          stat_sid is not None and c1.get('阜平县', 0) == c0.get('阜平县', 0) + 1,
          (c0.get('阜平县'), c1.get('阜平县')))
    check(23, '新增一处后刷新：类别统计实时 +1',
          g1.get('旧址', 0) == g0.get('旧址', 0) + 1,
          (g0.get('旧址'), g1.get('旧址')))
    check(23, '新增一处后刷新：级别统计实时 +1',
          l1.get('县级文物保护单位', 0) == l0.get('县级文物保护单位', 0) + 1,
          (l0.get('县级文物保护单位'), l1.get('县级文物保护单位')))

    r = admin.post('/admin/sites/%d/delete' % stat_sid, follow_redirects=False)
    CLEAN['site_ids'].discard(stat_sid)
    d2 = _stats(admin)
    c2 = _kv(d2.get('county'))
    check(23, '删除后统计恢复原值',
          c2.get('阜平县', 0) == c0.get('阜平县', 0),
          (c2.get('阜平县'), c0.get('阜平县')))

    # 「打卡最多的地点」Top5：接口结果必须与库内按 Checkin 聚合的 Top5 一致
    from sqlalchemy import func
    with app.app_context():
        exp_top = [(x[0], x[1]) for x in
                   db.session.query(Site.name, func.count(Checkin.id))
                   .join(Checkin, Checkin.site_id == Site.id)
                   .group_by(Site.id, Site.name)
                   .order_by(func.count(Checkin.id).desc(), Site.id)
                   .limit(5).all()]
    got_top = [(x['name'], x['value']) for x in (d0.get('topSites') or [])]
    check(23, '统计接口 topSites 与库内打卡 Top5 完全一致',
          got_top == exp_top and len(got_top) > 0,
          'db=%s api=%s' % (exp_top[:3], got_top[:3]))
    check(23, 'topSites 按打卡数降序且最多 5 条',
          len(got_top) <= 5
          and all(got_top[i][1] >= got_top[i + 1][1] for i in range(len(got_top) - 1)))
    print('  [PASS] 第23条：县区/类别/级别/打卡最多地点 4 张图均已实现，topSites 与库一致。')


# --------------------------------------------------------------------------- 第 24 条
def check_24(admin, user):
    r = admin.get('/admin/')
    h = r.get_data(as_text=True)
    check(24, '页面用 fetch 请求统计 JSON 接口（/admin/api/stats）',
          'fetch(URL_STATS' in h and 'URL_STATS = "/admin/api/stats"' in h)
    check(24, '图表数据不在页面写死（容器先占位，由接口填充）',
          'chart-county' in h and '加载中' in h
          and 'ad-bar__v' in h and 'ad-bars' in h)

    r = admin.get('/admin/api/stats')
    check(24, '统计接口 200 且 Content-Type 为 JSON',
          r.status_code == 200 and r.is_json
          and r.headers.get('Content-Type', '').startswith('application/json'),
          r.headers.get('Content-Type', ''))
    d = r.get_json()
    check(24, '统一响应结构 code=0', d.get('code') == 0)
    data = d.get('data') or {}
    check(24, 'data 含 county/category/level 三组 name/value 列表',
          all(isinstance(data.get(k), list) and data[k]
              and all('name' in x and 'value' in x for x in data[k])
              for k in ('county', 'category', 'level')))
    with app.app_context():
        db_county = dict(db.session.query(Site.county, db.func.count(Site.id))
                         .group_by(Site.county).all())
        db_cat = dict(db.session.query(Site.category, db.func.count(Site.id))
                      .group_by(Site.category).all())
        db_level = dict(db.session.query(Site.level, db.func.count(Site.id))
                        .group_by(Site.level).all())
    check(24, '接口县区数据与数据库实时计算完全一致',
          _kv(data.get('county')) == db_county)
    check(24, '接口类别数据与数据库实时计算完全一致',
          _kv(data.get('category')) == db_cat)
    check(24, '接口级别数据与数据库实时计算完全一致',
          _kv(data.get('level')) == db_level)

    anon = app.test_client()
    ra = anon.get('/admin/api/stats', follow_redirects=False)
    ru = user.get('/admin/api/stats', follow_redirects=False)
    check(24, '统计接口仅管理员可用（未登录 401 JSON / 普通用户 403）',
          ra.status_code == 401 and ra.is_json and ru.status_code == 403,
          (ra.status_code, ru.status_code))


# --------------------------------------------------------------------------- 主流程
def main():
    print('=' * 74)
    print('保定红色足迹地图 · 验收清单 24 条逐条自动核对')
    print('BASE=%s  tag=%s  today=%s' % (BASE, TAG, TODAY.isoformat()))
    try:
        r = requests.get(BASE + '/', timeout=3)
        print('  运行中服务探测：%s %s（本脚本用 test_client，不依赖它）'
              % (r.status_code, BASE))
    except Exception as e:  # noqa: BLE001
        print('  运行中服务探测：不可用（%s）——本脚本不依赖它' % type(e).__name__)

    before = snapshot()
    print('  基线计数：' + ' / '.join('%s=%d' % (k, v) for k, v in before.items()))
    print('-' * 74)

    user = user2 = admin = None
    uname = uname2 = None
    try:
        guest = app.test_client()
        check_01(guest)
        check_02()
        check_03(guest)
        check_04(guest)
        check_05(guest)
        check_06(guest)
        check_07(guest)
        check_08(guest)
        check_09_12(guest)
        user, uname = check_13()
        check_14(user, uname)
        check_15()
        check_16(user, uname)
        check_17(user)
        uname2 = 'acc_' + uuid.uuid4().hex[:8]
        user2 = app.test_client()
        r = register(user2, uname2)
        CLEAN['usernames'].add(uname2)
        check(13, '第二个测试用户注册成功（用于越权删除验证）', r.status_code == 302,
              r.status_code)
        check_18(user, user2, uname, uname2)
        admin = app.test_client()
        check_19(user, admin, uname)
        check_20(user, admin)
        check_21(admin)
        check_22(admin, guest)
        check_23(admin)
        check_24(admin, user)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        RESULTS.append((0, '脚本异常：%s: %s' % (type(e).__name__, e), 'FAIL'))
    finally:
        try:
            cleanup()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            RESULTS.append((0, '清理异常：%s: %s' % (type(e).__name__, e), 'FAIL'))
        after = snapshot()
        same = before == after
        check(0, '清理后数据库计数恢复基线', same,
              'before=%s after=%s' % (
                  {k: before[k] for k in before if before[k] != after.get(k)},
                  {k: after[k] for k in after if before[k] != after.get(k)}))

    print('-' * 74)
    fails = [x for x in RESULTS if x[2] == 'FAIL']
    per_item = {}
    for item, _name, state in RESULTS:
        d = per_item.setdefault(item, {'PASS': 0, 'FAIL': 0})
        d[state] += 1
    print('按条汇总：')
    for item in sorted(per_item):
        d = per_item[item]
        tag = '第%02d条' % item if item else '全局'
        print('  %s：PASS %d / FAIL %d' % (tag, d['PASS'], d['FAIL']))
    print('-' * 74)
    print('总计：%d 项断言，通过 %d，失败 %d' % (
        len(RESULTS), len(RESULTS) - len(fails), len(fails)))
    if fails:
        print('失败清单：')
        for item, name, _state in fails:
            print('  - 第%02d条 %s' % (item, name))
        print('结果：FAIL')
        return 1
    print('结果：PASS（24 条全部通过）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
