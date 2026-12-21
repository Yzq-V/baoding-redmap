"""注册页校验：图形验证码 + 密码强度。

验证码在会话里存的是 sha256 摘要，测试无法反推明文，因此直接用
session_transaction 写入摘要来模拟"已经取过一张验证码"。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from auth.captcha import _digest  # noqa: E402
from extensions import db  # noqa: E402
from models import AppUser  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  PASS  %s' % name)
    else:
        FAIL += 1
        print('  FAIL  %s %s' % (name, extra))


def put_captcha(c, code='ABCD', age=0):
    with c.session_transaction() as s:
        s['captcha_hash'] = _digest(code)
        s['captcha_at'] = int(time.time()) - age


def main():
    app = create_app()
    app.config['WTF_CSRF_ENABLED'] = False
    app.config['TESTING'] = True

    with app.app_context():
        AppUser.query.filter(AppUser.username.like('t_reg%')).delete(synchronize_session=False)
        db.session.commit()

    print('[1] 注册页与验证码接口')
    c = app.test_client()
    r = c.get('/auth/register')
    html = r.get_data(as_text=True)
    check('GET /auth/register 200', r.status_code == 200, r.status_code)
    check('页面含验证码图片', 'captchaImg' in html and '/auth/captcha' in html)
    check('页面含密码规则提示', '至少 8 位' in html)

    r = c.get('/auth/captcha')
    body = r.get_data(as_text=True)
    check('GET /auth/captcha 200', r.status_code == 200, r.status_code)
    check('返回 SVG', 'image/svg+xml' in r.headers.get('Content-Type', ''), r.headers.get('Content-Type'))
    check('SVG 含 4 个字符节点', body.count('<text') == 4, body.count('<text'))
    check('禁止缓存', 'no-store' in r.headers.get('Cache-Control', ''))

    print('[2] 验证码校验')
    c = app.test_client()
    r = c.post('/auth/register', data={
        'username': 't_reg_a', 'password': 'Redmap2026', 'password2': 'Redmap2026'})
    check('未取验证码直接提交被拒', r.status_code == 400, r.status_code)
    check('提示请先获取验证码', '请先获取验证码' in r.get_data(as_text=True))

    c = app.test_client()
    put_captcha(c, 'ABCD')
    r = c.post('/auth/register', data={
        'username': 't_reg_a', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'WXYZ'})
    check('验证码错误被拒', r.status_code == 400, r.status_code)
    check('提示验证码不正确', '验证码不正确' in r.get_data(as_text=True))

    c = app.test_client()
    put_captcha(c, 'ABCD', age=400)
    r = c.post('/auth/register', data={
        'username': 't_reg_a', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'ABCD'})
    check('验证码过期被拒', r.status_code == 400, r.status_code)
    check('提示已过期', '已过期' in r.get_data(as_text=True))

    c = app.test_client()
    put_captcha(c, 'ABCD')
    r1 = c.post('/auth/register', data={
        'username': 't_reg_once', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'abcd'})
    check('验证码大小写不敏感且可用', r1.status_code == 302, r1.status_code)

    c = app.test_client()
    put_captcha(c, 'ABCD')
    c.post('/auth/register', data={
        'username': 't_reg_x', 'password': 'Redmap2026', 'password2': 'Redmap9999',
        'captcha': 'ABCD'})          # 两次密码不一致：失败但验证码已被消耗
    r2 = c.post('/auth/register', data={
        'username': 't_reg_x', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'ABCD'})
    check('验证码一次性作废', r2.status_code == 400, r2.status_code)
    check('二次提交提示请先获取', '请先获取验证码' in r2.get_data(as_text=True))

    print('[3] 密码强度')
    cases = [
        ('太短', 'Ab1', '密码至少 8 位'),
        ('纯数字', '1234567890', '字母和数字'),
        ('常见弱口令', 'password123', '太常见'),
        ('纯字母', 'abcdefghij', '字母和数字'),
        ('连续数字', '12345678', '字母和数字'),
        ('无数字', 'RedmapOnly', '字母和数字'),
        ('无字母', '20261214', '字母和数字'),
        ('含用户名', 't_reg_pw2026', '包含用户名'),
        ('连续重复', 'aaaaaaaa1', '连续重复'),
        ('含空格', 'Redmap 2026', '空格'),
        ('序列字母', 'abcd1234', '太常见'),
    ]
    for label, pwd, expect in cases:
        c = app.test_client()
        put_captcha(c, 'ABCD')
        r = c.post('/auth/register', data={
            'username': 't_reg_pw', 'password': pwd, 'password2': pwd, 'captcha': 'ABCD'})
        text = r.get_data(as_text=True)
        check('拒绝%s：%s' % (label, pwd), r.status_code == 400, r.status_code)
        check('  提示含「%s」' % expect, expect in text)

    print('[4] 正常注册')
    c = app.test_client()
    put_captcha(c, 'ABCD')
    r = c.post('/auth/register', data={
        'username': 't_reg_ok', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'ABCD'})
    check('合规注册 302 跳转', r.status_code == 302, r.status_code)
    with app.app_context():
        u = AppUser.query.filter_by(username='t_reg_ok').first()
        check('账号已入库', u is not None)
        check('密码非明文', u is not None and 'Redmap2026' not in (u.password_hash or ''))

    c = app.test_client()
    put_captcha(c, 'ABCD')
    r = c.post('/auth/register', data={
        'username': 't_reg_ok', 'password': 'Redmap2026', 'password2': 'Redmap2026',
        'captcha': 'ABCD'})
    check('重名被拒', r.status_code == 400, r.status_code)
    check('提示已注册', '已经被注册' in r.get_data(as_text=True))

    print('[5] 用户名校验')
    for bad in ('ab', 'a' * 21, 'bad name', 'bad@name'):
        c = app.test_client()
        put_captcha(c, 'ABCD')
        r = c.post('/auth/register', data={
            'username': bad, 'password': 'Redmap2026', 'password2': 'Redmap2026',
            'captcha': 'ABCD'})
        check('拒绝非法用户名 %r' % bad, r.status_code == 400, r.status_code)

    with app.app_context():
        AppUser.query.filter(AppUser.username.like('t_reg%')).delete(synchronize_session=False)
        db.session.commit()

    print('\nPASS %d / FAIL %d' % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
