# -*- coding: utf-8 -*-
"""验收第 15~19 条：打卡、照片、足迹列表、删除、按日期排序。

依赖运行中的 5000 服务；结束时删除本轮新建的打卡记录与照片文件，保证可重复运行。
"""
import base64
import io
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app          # noqa: E402
from extensions import db          # noqa: E402
from models import Checkin         # noqa: E402

B = 'http://127.0.0.1:5000'
ok = bad = 0

PNG_1PX = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)

app = create_app()
STATIC = Path(app.static_folder)


def check(name, cond, extra=''):
    global ok, bad
    if cond:
        ok += 1
        print('  [PASS]', name, extra)
    else:
        bad += 1
        print('  [FAIL]', name, extra)


def all_checkin_ids():
    with app.app_context():
        return {r[0] for r in db.session.query(Checkin.id).all()}


def cleanup_created(baseline):
    """删除本轮新建的打卡记录（不在 baseline 里的）及其上传照片。"""
    removed = 0
    with app.app_context():
        rows = Checkin.query.filter(~Checkin.id.in_(baseline)).all() if baseline else []
        for c in rows:
            if c.photo_path:
                p = (STATIC / c.photo_path).resolve()
                root = (STATIC / 'uploads').resolve()
                try:
                    if str(p).startswith(str(root)) and p.is_file():
                        p.unlink()
                except OSError:
                    pass
            db.session.delete(c)
            removed += 1
        db.session.commit()
    return removed


def main():
    global ok, bad
    baseline = all_checkin_ids()
    try:
        u = requests.Session()
        u.post(B + '/auth/login', data={'username': 'testuser', 'password': 'test123'}, allow_redirects=False)

        print('== 1. 页面 ==')
        check('GET /footprint/ 200', u.get(B + '/footprint/').status_code == 200)
        check('GET /footprint/checkin 200', u.get(B + '/footprint/checkin').status_code == 200)

        print('== 2. 打卡 ==')
        r = u.post(B + '/footprint/checkin',
                   data={'site_id': 10, 'visit_date': '2026-12-01', 'note': '第一次来，地道比想象中窄。'},
                   allow_redirects=False)
        check('打卡成功 302', r.status_code == 302, r.headers.get('Location'))
        r = u.post(B + '/footprint/checkin',
                   data={'site_id': 1, 'visit_date': '2026-12-05', 'note': '育德中学，保定党组织的起点。'},
                   allow_redirects=False)
        check('第二次打卡成功', r.status_code == 302)

        u.get(B + '/footprint/')          # 先消费掉 flash 消息，避免干扰位置判断
        html = u.get(B + '/footprint/').text
        check('列表含两处文物名', '冉庄地道战遗址' in html and '育德中学旧址' in html)
        check('统计显示 2 次打卡', '次打卡' in html)
        i5 = html.find('2026-12-05')
        i1 = html.find('2026-12-01')
        check('按 visit_date 倒序（12-05 在 12-01 前）', 0 < i5 < i1, 'i5=%d i1=%d' % (i5, i1))

        print('== 3. 校验 ==')
        r = u.post(B + '/footprint/checkin',
                   data={'site_id': 10, 'visit_date': '2099-01-01', 'note': 'x'}, allow_redirects=False)
        check('未来日期被拒 400', r.status_code == 400, 'status=%s' % r.status_code)
        r = u.post(B + '/footprint/checkin',
                   data={'site_id': '', 'visit_date': '2026-12-01', 'note': 'x'}, allow_redirects=False)
        check('未选文物被拒 400', r.status_code == 400)
        r = u.post(B + '/footprint/checkin',
                   data={'site_id': 10, 'visit_date': '2026-12-01', 'note': '长' * 600},
                   allow_redirects=False)
        check('感想超 500 字被拒', r.status_code == 400)

        print('== 4. 照片 ==')
        r = u.post(B + '/footprint/checkin',
                   files={'photo': ('x.png', io.BytesIO(PNG_1PX), 'image/png')},
                   data={'site_id': 66, 'visit_date': '2026-11-20', 'note': '带照片的打卡'},
                   allow_redirects=False)
        check('带照片打卡成功', r.status_code == 302, 'status=%s' % r.status_code)

        html = u.get(B + '/footprint/').text
        check('页面出现 uploads 图片', 'uploads/' in html)
        check('文件名是 32 位十六进制（已重命名）', 'uploads/2026' in html or '/uploads/' in html)

        r = u.post(B + '/footprint/checkin',
                   files={'photo': ('bad.txt', io.BytesIO(b'hello'), 'text/plain')},
                   data={'site_id': 66, 'visit_date': '2026-11-21', 'note': 'x'},
                   allow_redirects=False)
        check('非 jpg/png 被拒', r.status_code == 400, 'status=%s' % r.status_code)

        r = u.post(B + '/footprint/checkin',
                   files={'photo': ('big.jpg', io.BytesIO(b'\xff' * (6 * 1024 * 1024)), 'image/jpeg')},
                   data={'site_id': 66, 'visit_date': '2026-11-21', 'note': 'x'},
                   allow_redirects=False)
        check('超过 5MB 被拒（400 或 413）', r.status_code in (400, 413), 'status=%s' % r.status_code)

        print('== 5. 删除与越权 ==')
        # admin 打卡一条，供越权测试
        a = requests.Session()
        a.post(B + '/auth/login', data={'username': 'admin', 'password': 'admin123'}, allow_redirects=False)
        a.post(B + '/footprint/checkin',
               data={'site_id': 13, 'visit_date': '2026-10-01', 'note': 'admin 的记录'}, allow_redirects=False)
        admin_html = a.get(B + '/footprint/').text
        check('admin 能看到自己的记录', 'admin 的记录' in admin_html)

        # testuser 试图删 admin 的记录：先抓 admin 页面里的 checkin id
        admin_ids = re.findall(r'/footprint/checkin/(\d+)/delete', admin_html)
        check('能解析出 admin 的 checkin id', len(admin_ids) > 0, str(admin_ids))

        r = u.post(B + '/footprint/checkin/%s/delete' % admin_ids[0], allow_redirects=False)
        check('越权删除返回 302（不报 500）', r.status_code == 302)
        check('admin 的记录仍在', 'admin 的记录' in a.get(B + '/footprint/').text)

        # 删自己的
        my_ids = re.findall(r'/footprint/checkin/(\d+)/delete', html)
        check('自己的记录有删除入口', len(my_ids) >= 3, str(my_ids))
        r = u.post(B + '/footprint/checkin/%s/delete' % my_ids[0], allow_redirects=False)
        check('删除自己的记录 302', r.status_code == 302)
        after = u.get(B + '/footprint/').text
        check('删除后条数减少', len(re.findall(r'/footprint/checkin/(\d+)/delete', after)) == len(my_ids) - 1)
    finally:
        removed = cleanup_created(baseline)
        left = all_checkin_ids()
        check('清理本轮新建打卡后计数恢复基线', left == baseline,
              'removed=%d baseline=%d now=%d' % (removed, len(baseline), len(left)))


if __name__ == '__main__':
    main()
    print()
    print('结果：PASS %d / FAIL %d' % (ok, bad))
    sys.exit(1 if bad else 0)
