"""注册页图形验证码。

纯 SVG 生成，不依赖 Pillow。会话里只存验证码的 sha256 摘要，不存明文：
Flask 的 session 是签名 cookie，内容可被 base64 解码，存明文等于把答案
直接发给浏览器。
"""
import hashlib
import hmac
import random
import secrets
import time

# 去掉 0/O、1/I/l 等肉眼易混字符
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CODE_LEN = 4
TTL = 300  # 5 分钟内有效


def _digest(code):
    return hashlib.sha256(code.strip().upper().encode('utf-8')).hexdigest()


def issue(session):
    """生成新验证码写入会话，返回明文供渲染。"""
    # 用 secrets 取随机字符，避免可预测的伪随机序列
    code = ''.join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
    session['captcha_hash'] = _digest(code)
    session['captcha_at'] = int(time.time())
    return code


def verify(session, answer, consume=True):
    """校验验证码，返回 (ok, message)。默认一次性作废。"""
    stored = session.get('captcha_hash')
    issued_at = session.get('captcha_at') or 0
    if consume:
        session.pop('captcha_hash', None)
        session.pop('captcha_at', None)
    if not stored:
        return False, '请先获取验证码'
    if time.time() - issued_at > TTL:
        return False, '验证码已过期，请点击图片换一张'
    if not (answer or '').strip():
        return False, '请填写验证码'
    if not hmac.compare_digest(stored, _digest(answer)):
        return False, '验证码不正确'
    return True, ''


def svg(code, width=128, height=46):
    """把验证码画成 SVG：字符随机旋转与位移，叠干扰线、噪点。"""
    rnd = random.Random()
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" role="img" aria-label="验证码">' % (width, height, width, height),
        '<rect width="100%" height="100%" fill="#FBF7EE"/>',
    ]
    # 干扰线
    for _ in range(5):
        out.append(
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1" opacity=".4"/>'
            % (rnd.randint(0, width), rnd.randint(0, height),
               rnd.randint(0, width), rnd.randint(0, height),
               rnd.choice(['#C9A227', '#9E2B25', '#2F4F52']))
        )
    # 噪点
    for _ in range(24):
        out.append(
            '<circle cx="%d" cy="%d" r="1" fill="#9E2B25" opacity=".22"/>'
            % (rnd.randint(0, width), rnd.randint(0, height))
        )
    # 字符
    step = width // (len(code) + 1)
    for i, ch in enumerate(code):
        x = step * (i + 1)
        y = height / 2 + rnd.randint(-3, 3)
        rot = rnd.randint(-16, 16)
        out.append(
            '<text x="%d" y="%d" font-family="Georgia,\'Times New Roman\',serif" '
            'font-size="27" font-weight="700" fill="%s" text-anchor="middle" '
            'dominant-baseline="middle" transform="rotate(%d %d %d)">%s</text>'
            % (x, y, rnd.choice(['#6E1B18', '#8C1A1D', '#2F4F52', '#7A5E18']), rot, x, y, ch)
        )
    out.append('</svg>')
    return ''.join(out)
