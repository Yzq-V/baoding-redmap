# -*- coding: utf-8 -*-
"""验收第 9~12 条：地图页可打开、标记来自数据库、可按县区/级别/类别筛选、弹窗带详情链接。"""
import json
import sys

import requests

B = 'http://127.0.0.1:5000'
ok = bad = 0


def check(name, cond, extra=''):
    global ok, bad
    if cond:
        ok += 1
        print('  [PASS]', name, extra)
    else:
        bad += 1
        print('  [FAIL]', name, extra)


s = requests.Session()

print('== 1. 页面 ==')
r = s.get(B + '/map/')
check('GET /map/ 200', r.status_code == 200, 'len=%d' % len(r.text))
check('页面引用了本地 leaflet.js', 'vendor/leaflet.js' in r.text)
check('页面引用了 map.js', 'map.js' in r.text)
check('页面不含写死的文物名（数据靠 fetch）', '冉庄' not in r.text and '育德' not in r.text)

print('== 2. 标记接口 ==')
r = s.get(B + '/map/markers')
d = r.json()
check('GET /map/markers 200', r.status_code == 200)
check('统一响应 code=0', d.get('code') == 0)
items = d['data']['items']
check('全部 106 条有坐标', len(items) == 106, 'total=%d' % len(items))
sample = items[0]
need = ['id', 'name', 'county', 'level', 'category', 'lat', 'lng', 'url']
check('字段齐全（含详情页 url）', all(k in sample for k in need))
check('lat/lng 是数字', isinstance(sample['lat'], float) and isinstance(sample['lng'], float))
check('县区覆盖 19 个', len(set(i['county'] for i in items)) == 19)
print('     样本：', json.dumps(sample, ensure_ascii=False))

print('== 3. 筛选 ==')
r = s.get(B + '/map/markers', params={'county': '阜平县'})
n = r.json()['data']['total']
check('按县区筛选（阜平县 26）', n == 26, 'n=%d' % n)
r = s.get(B + '/map/markers', params={'level': '省级'})
n = r.json()['data']['total']
check('按级别前缀筛选（省级 12）', n == 12, 'n=%d' % n)
r = s.get(B + '/map/markers', params={'category': '旧址'})
n = r.json()['data']['total']
check('按类别筛选（旧址 30）', n == 30, 'n=%d' % n)
r = s.get(B + '/map/markers', params={'county': '阜平县', 'category': '旧址'})
n = r.json()['data']['total']
check('组合筛选有结果且小于单条件', 0 < n < 26, 'n=%d' % n)
r = s.get(B + '/map/markers', params={'county': '不存在的县'})
n = r.json()['data']['total']
check('不存在的县返回 0 且不报错', n == 0)

print('== 4. 详情链接可达 ==')
url = items[0]['url']
check('详情 url 形如 /browse/site/<id>', url.startswith('/browse/site/'), url)
check('详情页 200', s.get(B + url).status_code == 200)

print()
print('结果：PASS %d / FAIL %d' % (ok, bad))
sys.exit(1 if bad else 0)
