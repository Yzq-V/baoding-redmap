"""登录 / 管理员检查装饰器。

验收第 15 条：未登录访问打卡页要先引导登录。
验收第 20 条：普通用户直接输管理页地址也要被拒——所以检查必须放在视图函数上，
不能只靠页面上隐藏链接。

安全要点：
- 权限判断以数据库里的用户记录为准，而不是只信 session 里的 role：
  用户被删除 → 会话立即失效；role 被降级 → 立刻失去管理权限；被升级 → 自动放行。
- session 里的 user_id 查不到对应用户时清掉会话并重新引导登录，避免“幽灵登录”。
"""
from functools import wraps

from flask import abort, jsonify, redirect, request, session, url_for

from extensions import db
from models import AppUser


def _is_api():
    """管理后台的 JSON 接口（/admin/api/...）出错时返回 JSON 而不是登录页 HTML。"""
    return request.path.startswith('/admin/api/')


def _session_user():
    """按 session 里的 user_id 查当前用户；查不到返回 None。"""
    uid = session.get('user_id')
    if not uid:
        return None
    return db.session.get(AppUser, uid)


def _next_target():
    """当前请求的站内路径（带查询串），登录后能回到原页并保留筛选/预选参数。

    request.full_path 末尾会多带一个 '?'，需要去掉；只取 path+query，不含主机部分。
    """
    full = request.full_path or ''
    return full[:-1] if full.endswith('?') else full


def login_required(f):
    """未登录 → 跳登录页，并把当前路径（含查询串）带在 next 上。"""

    @wraps(f)
    def wrapper(*args, **kwargs):
        user = _session_user()
        if user is None:
            session.clear()
            return redirect(url_for('auth.login', next=_next_target()))
        session['role'] = user.role
        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    """未登录 → 跳登录；登录了但不是 admin → 403。"""

    @wraps(f)
    def wrapper(*args, **kwargs):
        user = _session_user()
        if user is None:
            session.clear()
            if _is_api():
                return jsonify({'code': 1, 'msg': '请先登录管理员账号', 'data': None}), 401
            return redirect(url_for('auth.login', next=_next_target()))
        if user.role != 'admin':
            if _is_api():
                return jsonify({'code': 1, 'msg': '需要管理员权限', 'data': None}), 403
            abort(403)
        session['role'] = user.role
        return f(*args, **kwargs)

    return wrapper
