# -*- coding: utf-8 -*-
"""管理与统计模块验收测试（对应验收清单 20—24 条）

运行：  D:\\redmap\\.venv\\Scripts\\python.exe tests\\test_admin.py
"""
import io
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app                      # noqa: E402
from extensions import db                       # noqa: E402
from models import (Site, Museum, Designation,   # noqa: E402
                    Source, Photo, AppUser, SiteCoord, SiteIntro)

ADMIN = ('admin', 'admin123')
USER = ('testuser', 'test123')

results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond), detail))
    print(('  PASS  ' if cond else '  FAIL  ') + name + (('  -> ' + str(detail)) if detail else ''))


def login(c, username, password):
    return c.post('/auth/login', data={'username': username, 'password': password},
                  follow_redirects=False)


def main():
    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        n_sites = db.session.query(Site).count()
        n_photos = db.session.query(Photo).count()

    # ---------- 权限 ----------
    with app.test_client() as c:
        r = c.get('/admin/', follow_redirects=False)
        check('1 未登录访问 /admin/ 被挡', r.status_code == 302 and '/auth/login' in r.headers.get('Location', ''),
              r.status_code)

    with app.test_client() as c:
        login(c, *USER)
        r = c.get('/admin/', follow_redirects=False)
        check('2 普通用户访问 /admin/ 返回 403', r.status_code == 403, r.status_code)

        r = c.post('/admin/sites/new', data={'name': '越权测试', 'county': '阜平县',
                                             'level': '县级文物保护单位', 'category': '旧址',
                                             'source_id': '1'}, follow_redirects=False)
        check('3 普通用户提交新增被挡（403）', r.status_code == 403, r.status_code)

    # ---------- 管理员 ----------
    with app.test_client() as c:
        login(c, *ADMIN)

        r = c.get('/admin/')
        body = r.get_data(as_text=True)
        check('4 管理员打开统计首页 200', r.status_code == 200, r.status_code)
        check('5 首页显示统计卡（文物 106）', ('106' in body) and ('管理与统计' in body))

        r = c.get('/admin/api/stats')
        js = r.get_json() or {}
        data = js.get('data') or {}
        check('6 /admin/api/stats 返回 JSON', js.get('code') == 0 and r.status_code == 200, r.status_code)
        check('7 统计含 county/category/level 三组',
              all(isinstance(data.get(k), list) and data.get(k) for k in ('county', 'category', 'level')),
              {k: len(data.get(k) or []) for k in ('county', 'category', 'level')})
        check('8 县区统计第一项有数值', (data.get('county') or [{}])[0].get('value', 0) > 0,
              (data.get('county') or [{}])[0])

        # ---------- 列表 ----------
        for ent, label in (('sites', '文物'), ('museums', '纪念馆'),
                           ('designations', '名录条目'), ('sources', '资料出处')):
            r = c.get('/admin/%s/' % ent)
            check('9.%s %s列表 200' % (ent, label), r.status_code == 200, r.status_code)

        r = c.get('/admin/sites/')
        body = r.get_data(as_text=True)
        check('10 文物列表显示总数 106', ('106 rows' in body) or ('106' in body))

        r = c.get('/admin/sites/?q=冉庄')
        check('11 文物列表搜索「冉庄」命中', '冉庄' in r.get_data(as_text=True))

        # ---------- 新增 / 编辑 / 删除 ----------
        r = c.get('/admin/sites/new')
        body = r.get_data(as_text=True)
        check('12 新增页 200 且含表单字段', r.status_code == 200 and 'name="county"' in body, r.status_code)

        tag = uuid.uuid4().hex[:6]
        new_name = '测试文物-' + tag
        r = c.post('/admin/sites/new', data={
            'name': new_name, 'county': '阜平县', 'level': '县级文物保护单位',
            'batch': '1', 'source_seq': '999', 'category': '旧址', 'tags': '',
            'level_note': '测试用', 'source_id': '1',
        }, follow_redirects=False)
        check('13 新增文物跳转成功（302）', r.status_code == 302, r.status_code)

        with app.app_context():
            row = db.session.query(Site).filter_by(name=new_name).first()
            new_id = row.id if row else None
            check('14 新增记录已入库', row is not None, new_name)
            check('15 入库字段正确（县区/出处）',
                  row is not None and row.county == '阜平县' and row.source_id == 1)

        r = c.get('/admin/sites/?q=' + new_name)
        check('16 列表能搜到新增记录', new_name in r.get_data(as_text=True))

        if new_id:
            r = c.post('/admin/sites/%d/edit' % new_id, data={
                'name': new_name + '-改', 'county': '唐县', 'level': '市级文物保护单位',
                'batch': '2', 'source_seq': '998', 'category': '故居', 'tags': '',
                'level_note': '', 'source_id': '2',
            }, follow_redirects=False)
            check('17 编辑提交成功（302）', r.status_code == 302, r.status_code)
            with app.app_context():
                row = db.session.get(Site, new_id)
                check('18 编辑已生效（县区/类别）',
                      row is not None and row.county == '唐县' and row.category == '故居',
                      (row.county, row.category) if row else None)

            r = c.post('/admin/sites/%d/delete' % new_id, follow_redirects=True)
            with app.app_context():
                gone = db.session.get(Site, new_id) is None
            check('19 删除自己新增的记录成功', gone)

        # 被引用的记录删不掉
        with app.app_context():
            ref_site = db.session.query(Museum).filter(Museum.site_id.isnot(None)).first()
            ref_site_id = ref_site.site_id
        r = c.post('/admin/sites/%d/delete' % ref_site_id, follow_redirects=True)
        body = r.get_data(as_text=True)
        with app.app_context():
            still = db.session.get(Site, ref_site_id) is not None
        check('20 删除被纪念馆引用的文物被拦下', still and ('不能删除' in body or '引用' in body),
              'site_id=%s' % ref_site_id)

        r = c.post('/admin/sources/1/delete', follow_redirects=True)
        with app.app_context():
            src_still = db.session.get(Source, 1) is not None
        check('21 删除被 98 处文物引用的出处被拦下', src_still)

        # ---------- 照片 ----------
        png = b'\x89PNG\r\n\x1a\n' + b'0' * 2048
        r = c.post('/admin/photos', data={
            'site_id': '1', 'source_id': '1', 'caption': '测试照片',
            'photo': (io.BytesIO(png), 'test.png'),
        }, content_type='multipart/form-data', follow_redirects=True)
        with app.app_context():
            n_after = db.session.query(Photo).count()
        check('22 上传照片成功（photo 表 +1）', n_after == n_photos + 1, '%d -> %d' % (n_photos, n_after))

        r = c.post('/admin/photos', data={
            'site_id': '1', 'source_id': '', 'caption': '没出处',
            'photo': (io.BytesIO(png), 'test2.png'),
        }, content_type='multipart/form-data', follow_redirects=True)
        with app.app_context():
            n_after2 = db.session.query(Photo).count()
        check('23 不填出处拒绝入库', n_after2 == n_after, '%d -> %d' % (n_after, n_after2))

        r = c.post('/admin/photos', data={
            'site_id': '1', 'source_id': '1', 'caption': 'txt',
            'photo': (io.BytesIO(b'not an image'), 'evil.txt'),
        }, content_type='multipart/form-data', follow_redirects=True)
        with app.app_context():
            n_after3 = db.session.query(Photo).count()
        check('24 非图片文件被拒绝', n_after3 == n_after, '%d -> %d' % (n_after, n_after3))

        with app.app_context():
            pid = db.session.query(Photo).order_by(Photo.id.desc()).first().id
            path = db.session.get(Photo, pid).file_path
        r = c.post('/admin/photos/%d/delete' % pid, follow_redirects=True)
        with app.app_context():
            gone = db.session.get(Photo, pid) is None
        check('25 删除照片记录成功', gone)
        check('26 删除照片同时删掉磁盘文件', not os.path.exists(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static',
            path.replace('/', os.sep))) if path else True, path)

    # ---------- 汇总 ----------
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print('\n' + '=' * 60)
    print('PASS %d / FAIL %d  (共 %d 项)' % (passed, total - passed, total))
    for name, ok, detail in results:
        if not ok:
            print('  [FAIL] %s  %s' % (name, detail))
    print('=' * 60)
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
