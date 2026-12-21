"""公共部分：注册、登录、退出（/auth/...）。

验收对应：第 1 条（注册/登录/退出可用，密码不得明文）、第 13 条（未登录访问受限页跳登录）、
第 14 条（登录状态与权限：普通用户进不了后台）。
"""
import re
from urllib.parse import urlsplit

from flask import (flash, make_response, redirect, render_template, request,
                   session, url_for)
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from models import AppUser

from . import bp
from . import captcha
from .passwords import check_password

# 用户名：3~20 位，允许中英文、数字、下划线
USERNAME_RE = re.compile(r'^[A-Za-z0-9_\u4e00-\u9fa5]{3,20}$')

# 用户不存在时也跑一次哈希校验，让「用户不存在」和「密码错」耗时接近，避免时序枚举
_DUMMY_HASH = generate_password_hash('redmap-dummy-password-not-used')


def _safe_next(target):
    """只接受站内相对路径，挡掉开放重定向（//evil.com、/\\evil.com、http://... 等）。"""
    if not target:
        return None
    target = target.strip()
    if not target.startswith('/') or target.startswith('//'):
        return None
    if '\\' in target or any(ord(ch) < 32 or ord(ch) == 127 for ch in target):
        return None
    try:
        parts = urlsplit(target)
    except ValueError:
        return None
    if parts.scheme or parts.netloc:
        return None
    return target


def _login_session(user):
    session.clear()
    session['user_id'] = user.id
    session['username'] = user.username
    session['role'] = user.role


@bp.route('/')
def index():
    return redirect(url_for('auth.login'))


@bp.route('/captcha')
def captcha_image():
    """注册页图形验证码，返回 SVG。"""
    code = captcha.issue(session)
    resp = make_response(captcha.svg(code))
    resp.headers['Content-Type'] = 'image/svg+xml; charset=utf-8'
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    return resp


@bp.route('/login', methods=['GET', 'POST'])
def login():
    next_url = _safe_next(request.values.get('next')) or url_for('index')
    if session.get('user_id'):
        return redirect(next_url)

    username = ''
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        if not username or not password:
            flash('请填写用户名和密码', 'warn')
            return render_template('auth/login.html', username=username, next_url=next_url), 400

        user = AppUser.query.filter_by(username=username).first()
        if user is None:
            check_password_hash(_DUMMY_HASH, password)
        if user is None or not check_password_hash(user.password_hash, password):
            # 不区分「用户不存在」和「密码错」，避免账号枚举
            flash('用户名或密码不正确', 'warn')
            return render_template('auth/login.html', username=username, next_url=next_url), 401

        _login_session(user)
        flash('欢迎回来，%s' % user.username, 'ok')
        return redirect(next_url)

    return render_template('auth/login.html', username=username, next_url=next_url)


@bp.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('user_id'):
        return redirect(url_for('index'))

    username = ''
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        password2 = request.form.get('password2') or ''

        errors = []
        captcha_ok, captcha_msg = captcha.verify(session, request.form.get('captcha'))
        if not captcha_ok:
            errors.append(captcha_msg)
        if not USERNAME_RE.match(username):
            errors.append('用户名需 3~20 位，可用中文、字母、数字、下划线')
        pw_ok, pw_msg = check_password(password, username)
        if not pw_ok:
            errors.append(pw_msg)
        if password != password2:
            errors.append('两次输入的密码不一致')
        if not errors and AppUser.query.filter_by(username=username).first():
            errors.append('这个用户名已经被注册了')

        if errors:
            for e in errors:
                flash(e, 'warn')
            return render_template('auth/register.html', username=username), 400

        user = AppUser(
            username=username,
            password_hash=generate_password_hash(password),
            role='user',
        )
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            # 并发注册同名用户时，由数据库唯一约束兜底
            db.session.rollback()
            flash('这个用户名已经被注册了', 'warn')
            return render_template('auth/register.html', username=username), 400

        _login_session(user)
        flash('注册成功，欢迎 %s' % user.username, 'ok')
        return redirect(url_for('index'))

    return render_template('auth/register.html', username=username)


@bp.route('/logout', methods=['POST'])
def logout():
    name = session.get('username')
    session.clear()
    if name:
        flash('已退出登录', 'ok')
    return redirect(url_for('index'))
