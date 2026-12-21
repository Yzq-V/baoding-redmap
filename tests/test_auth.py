# -*- coding: utf-8 -*-
"""验收第 1/13/14 条的自动检查：注册、登录、退出、未登录跳转、普通用户越权。"""
import sys
import requests

B = 'http://127.0.0.1:5000'
ok = 0
bad = 0


def check(name, cond, extra=''):
    global ok, bad
    if cond:
        ok += 1
        print('  [PASS]', name, extra)
    else:
        bad += 1
        print('  [FAIL]', name, extra)


print('== 1. 页面可访问 ==')
s = requests.Session()
check('GET /auth/login', s.get(B + '/auth/login').status_code == 200)
check('GET /auth/register', s.get(B + '/auth/register').status_code == 200)

print('== 2. 登录校验 ==')
r = requests.post(B + '/auth/login', data={'username': 'admin', 'password': 'wrong'},
                  allow_redirects=False)
check('错误密码被拒', r.status_code == 401, 'status=%s' % r.status_code)

r = requests.post(B + '/auth/login', data={'username': 'nobody', 'password': 'x'},
                  allow_redirects=False)
check('不存在用户被拒', r.status_code == 401)

print('== 3. 管理员登录 ==')
r = s.post(B + '/auth/login', data={'username': 'admin', 'password': 'admin123'},
           allow_redirects=False)
check('admin 登录 302', r.status_code == 302, 'location=%s' % r.headers.get('Location'))
check('admin 能进后台', s.get(B + '/admin/').status_code == 200)
check('登录后导航含"管理与统计"', '管理与统计' in s.get(B + '/').text)

print('== 4. 普通用户越权 ==')
s2 = requests.Session()
s2.post(B + '/auth/login', data={'username': 'testuser', 'password': 'test123'},
        allow_redirects=False)
check('普通用户进后台 403', s2.get(B + '/admin/').status_code == 403)
check('普通用户导航不含后台入口', '管理与统计' not in s2.get(B + '/').text)

print('== 5. 未登录跳转 ==')
s3 = requests.Session()
r = s3.get(B + '/footprint/', allow_redirects=False)
check('未登录访问足迹 302', r.status_code == 302)
check('跳转到登录页并带 next',
      '/auth/login' in (r.headers.get('Location') or '') and 'next=' in (r.headers.get('Location') or ''),
      r.headers.get('Location'))

print('== 6. 注册（验证码与密码强度） ==')
s4 = requests.Session()
import random
uname = 'u%d' % random.randint(100000, 999999)
# 不取验证码直接提交，应被拦下
r = s4.post(B + '/auth/register',
            data={'username': uname, 'password': 'Redmap2026', 'password2': 'Redmap2026'},
            allow_redirects=False)
check('无验证码注册被拒', r.status_code == 400, 'status=%s' % r.status_code)
check('提示请先获取验证码', '请先获取验证码' in r.text)
# 验证码接口可用（SVG 是图片，字符无法反推，成功注册的用例见 test_register.py）
r = s4.get(B + '/auth/captcha')
check('验证码接口返回 SVG',
      r.status_code == 200 and 'svg' in r.headers.get('Content-Type', ''),
      r.headers.get('Content-Type'))
r = requests.post(B + '/auth/register',
                  data={'username': 'ab', 'password': '1', 'password2': '2'},
                  allow_redirects=False)
check('非法用户名+短密码+不一致被拒', r.status_code == 400)

print('== 7. 退出 ==')
r = s.post(B + '/auth/logout', allow_redirects=False)
check('退出 302', r.status_code == 302)
check('退出后后台不可访问', s.get(B + '/admin/', allow_redirects=False).status_code == 302)

print()
print('结果：PASS %d / FAIL %d' % (ok, bad))
sys.exit(1 if bad else 0)
