"""统一 JSON 返回格式。

成功：{"code": 0, "msg": "ok", "data": ...}
失败：{"code": 1, "msg": "人类可读的中文错误", "data": null}
"""
from flask import jsonify


def ok(data=None, msg='ok'):
    return jsonify({'code': 0, 'msg': msg, 'data': data})


def fail(msg='操作失败', code=1, http_status=400):
    resp = jsonify({'code': code, 'msg': msg, 'data': None})
    resp.status_code = http_status
    return resp
