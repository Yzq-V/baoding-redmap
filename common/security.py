"""全站安全加固：安全响应头 + 写请求的同源校验（轻量 CSRF 防护）。

思路：
1. 每个响应都补上 nosniff / 点击劫持 / 来源策略三个安全头，浏览器侧兜底。
2. 所有会改数据的请求（POST/PUT/PATCH/DELETE）在进入视图前检查 Origin / Referer：
   - 带 Origin：必须是本站（协议+主机+端口一致），`Origin: null`（file:// 或沙箱页面）直接拒绝；
   - 不带 Origin 但带 Referer：同样必须是本站；
   - 两者都没有（curl / requests / 测试脚本）：放行，靠会话 Cookie 的 SameSite=Lax 兜底。
   这样跨站伪造的表单（浏览器一定会带 Origin）会被 403 拦下，而现有脚本测试不受影响。
"""
from urllib.parse import urlsplit

from flask import abort, request

SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS', 'TRACE'}

SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'SAMEORIGIN',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
}


def _same_origin(host_url, value):
    """判断 Origin / Referer 是否与当前站点同源（只比主机与端口，忽略大小写）。"""
    if not value:
        return False
    try:
        # Origin 是 'http://host:port'；Referer 是完整 URL
        parsed = urlsplit(value if '://' in value else '//' + value)
    except ValueError:
        return False
    if not parsed.netloc:
        return False
    try:
        expected = urlsplit(host_url).netloc
    except ValueError:
        return False
    return parsed.netloc.lower() == expected.lower()


def _write_request_allowed():
    origin = request.headers.get('Origin')
    if origin is not None:
        if origin.strip().lower() == 'null':
            return False
        return _same_origin(request.host_url, origin.strip())
    referer = request.headers.get('Referer')
    if referer:
        return _same_origin(request.host_url, referer.strip())
    return True


def register_security(app):
    @app.before_request
    def _csrf_origin_guard():
        if request.method in SAFE_METHODS:
            return None
        if not _write_request_allowed():
            abort(403)
        return None

    @app.after_request
    def _security_headers(resp):
        for key, value in SECURITY_HEADERS.items():
            resp.headers.setdefault(key, value)
        return resp
