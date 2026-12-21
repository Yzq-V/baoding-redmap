"""④ 管理和统计（/admin/...）。

验收对应：
  第 20 条 管理员能增删改文物信息
  第 21 条 管理员能维护纪念馆、名录条目、资料出处
  第 22 条 能上传照片并补资料出处（source_id 必填，未填写不进库）
  第 23 条 能看统计（按县区、按类别），页面用 fetch 取 JSON 画图
  第 24 条 删除被引用的记录时给出提示、不 500

实现方式：四类实体用一张「实体注册表」驱动同一个列表模板和表单模板，
避免写四套几乎一样的代码。
"""
import os
import uuid
from datetime import datetime

from flask import (abort, current_app, flash, redirect, render_template,
                   request, session, url_for)
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from common.decorators import admin_required
from common.responses import ok
from common.search import like_contains
from common.uploads import check_image_file, safe_upload_path
from extensions import db
from models import (AppUser, Checkin, Designation, Museum, Photo, Site, SiteCoord,
                    SiteIntro, Source)

from . import bp

ALLOWED_EXT = {'.jpg', '.jpeg', '.png'}
MAX_PHOTO_BYTES = 5 * 1024 * 1024

ENTITIES = {
    'sites': {
        'model': Site,
        'label': '文物',
        'desc': '不可移动革命文物名录条目（基础数据四张表之一，字段不能改）',
        'columns': [('id', 'ID'), ('name', '名称'), ('county', '县区'), ('level', '级别'),
                    ('category', '类别'), ('batch', '批次'), ('source_id', '出处')],
        'fields': [
            ('name', '名称', 'text', True),
            ('county', '所在县区', 'text', True),
            ('level', '保护级别', 'text', True),
            ('batch', '公布批次', 'number', True),
            ('source_seq', '名录序号', 'number', False),
            ('category', '类别', 'text', True),
            ('tags', '标签', 'text', False),
            ('level_note', '级别说明', 'textarea', False),
            ('source_id', '资料出处', 'source', True),
        ],
        'search': ['name', 'county', 'category'],
    },
    'museums': {
        'model': Museum,
        'label': '纪念馆',
        'desc': '纪念馆的设施、藏品、陈列三段介绍',
        'columns': [('id', 'ID'), ('name', '名称'), ('site_id', '关联文物'),
                    ('address', '地址'), ('source_id', '出处')],
        'fields': [
            ('name', '名称', 'text', True),
            ('site_id', '关联文物 ID（可空）', 'number', False),
            ('address', '地址', 'text', False),
            ('facilities', '设施', 'textarea', False),
            ('collection', '藏品', 'textarea', False),
            ('exhibition', '陈列', 'textarea', False),
            ('source_id', '资料出处', 'source', True),
        ],
        'search': ['name', 'address'],
    },
    'designations': {
        'model': Designation,
        'label': '名录条目',
        'desc': '国家级抗战纪念设施、全国红色旅游经典景区等名单',
        'columns': [('id', 'ID'), ('list_name', '名单名称'), ('item_name', '条目'),
                    ('site_id', '对应文物'), ('museum_id', '对应纪念馆'), ('source_id', '出处')],
        'fields': [
            ('list_name', '名单名称', 'text', True),
            ('item_name', '条目名称', 'text', True),
            ('address', '地址', 'text', False),
            ('site_id', '对应文物 ID（可空）', 'number', False),
            ('museum_id', '对应纪念馆 ID（可空）', 'number', False),
            ('match_note', '对应说明', 'text', False),
            ('source_id', '资料出处', 'source', True),
        ],
        'search': ['list_name', 'item_name'],
    },
    'sources': {
        'model': Source,
        'label': '资料出处',
        'desc': '每条资料从哪来：标题、发布者、日期、链接',
        'columns': [('id', 'ID'), ('title', '标题'), ('publisher', '发布者'),
                    ('publish_date', '发布日期'), ('accessed_date', '访问日期')],
        'fields': [
            ('title', '标题', 'text', True),
            ('publisher', '发布者', 'text', True),
            ('publish_date', '发布日期', 'date', True),
            ('url', '链接', 'text', True),
            ('accessed_date', '访问日期', 'date', True),
        ],
        'search': ['title', 'publisher'],
    },
}

# 表单里各实体的外键字段：保存前先查目标记录是否存在，避免把坏 ID 交给数据库报 500
FOREIGN_KEYS = {
    'sites': [('source_id', Source, '资料出处')],
    'museums': [('site_id', Site, '关联文物'), ('source_id', Source, '资料出处')],
    'designations': [('site_id', Site, '对应文物'), ('museum_id', Museum, '对应纪念馆'),
                     ('source_id', Source, '资料出处')],
}


def _cfg(entity):
    cfg = ENTITIES.get(entity)
    if cfg is None:
        abort(404)
    return cfg


def _count(model):
    return db.session.query(func.count(model.id)).scalar() or 0


def _references(entity, obj):
    """列出还在引用这条记录的下游数据；空列表表示可以删。"""
    if entity == 'sites':
        refs = []
        for label, model in [('纪念馆', Museum), ('名录条目', Designation),
                             ('打卡记录', Checkin), ('照片', Photo)]:
            n = model.query.filter_by(site_id=obj.id).count()
            if n:
                refs.append('%s %d 条' % (label, n))
        return refs
    if entity == 'museums':
        n = Designation.query.filter_by(museum_id=obj.id).count()
        return ['名录条目 %d 条' % n] if n else []
    if entity == 'sources':
        refs = []
        for label, model in [('文物', Site), ('纪念馆', Museum),
                             ('名录条目', Designation), ('照片', Photo)]:
            n = model.query.filter_by(source_id=obj.id).count()
            if n:
                refs.append('%s %d 条' % (label, n))
        return refs
    return []


def _save(cfg, obj, entity):
    """按字段定义读表单、校验、写入；返回 (ok, msg, obj)。"""
    data, errors = {}, []
    for name, label, ftype, required in cfg['fields']:
        raw = (request.form.get(name) or '').strip()
        if required and raw == '':
            errors.append('%s不能为空' % label)
            continue
        if ftype in ('number', 'source'):
            if raw == '':
                data[name] = None
            else:
                try:
                    val = int(raw)
                except ValueError:
                    errors.append('%s必须是整数' % label)
                else:
                    if val < 0:
                        errors.append('%s不能为负数' % label)
                    else:
                        data[name] = val
        elif ftype == 'date':
            if raw == '':
                data[name] = None
            else:
                try:
                    data[name] = datetime.strptime(raw, '%Y-%m-%d').date()
                except ValueError:
                    errors.append('%s日期格式应为 YYYY-MM-DD' % label)
        else:
            if raw:
                col = cfg['model'].__table__.columns.get(name)
                max_len = getattr(col.type, 'length', None) if col is not None else None
                if max_len and len(raw) > max_len:
                    errors.append('%s最多 %d 个字符' % (label, max_len))
                    continue
            if cfg['model'] is Source and name == 'url' and raw:
                if not (raw.startswith('http://') or raw.startswith('https://')):
                    errors.append('链接需以 http:// 或 https:// 开头')
                    continue
            data[name] = raw or None

    # 外键存在性校验
    for fname, model, label in FOREIGN_KEYS.get(entity, []):
        val = data.get(fname)
        if val is not None and db.session.get(model, val) is None:
            errors.append('%s ID %s 不存在' % (label, val))

    # site.source_seq 在基础数据表里是 NOT NULL 且无默认值，表单留空时补 0
    if cfg['model'] is Site and data.get('source_seq') is None:
        data['source_seq'] = 0

    if errors:
        return False, '；'.join(errors), None

    if obj is None:
        obj = cfg['model'](**data)
        # 基础数据四张表（site/museum/designation/source）的 id 列没有 AUTO_INCREMENT，
        # init.sql 里是手写的 1..N。新增时自己取 max(id)+1，
        # 否则 MySQL 会报 "Field 'id' doesn't have a default value"。
        if obj.id is None:
            obj.id = (db.session.query(func.max(cfg['model'].id)).scalar() or 0) + 1
        db.session.add(obj)
    else:
        for k, v in data.items():
            setattr(obj, k, v)

    try:
        db.session.commit()
    except Exception as exc:          # 外键不存在、字段超长等
        db.session.rollback()
        return False, '保存失败：%s' % str(exc).split('\n')[0][:160], None
    return True, '', obj


# ---------------------------------------------------------------- 统计首页
@bp.route('/')
@admin_required
def index():
    counts = {
        'sites': _count(Site),
        'museums': _count(Museum),
        'designations': _count(Designation),
        'sources': _count(Source),
        'coords': db.session.query(func.count(SiteCoord.site_id)).scalar() or 0,
        'intros': db.session.query(func.count(SiteIntro.site_id)).scalar() or 0,
        'photos': _count(Photo),
        'checkins': _count(Checkin),
        'users': _count(AppUser),
    }
    # 预加载文物名，避免最近打卡列表逐行再查 site
    recent = (Checkin.query.options(joinedload(Checkin.site))
              .order_by(Checkin.id.desc()).limit(8).all())
    return render_template('admin/index.html', counts=counts, recent=recent,
                           entities=ENTITIES)


@bp.route('/api/stats')
@admin_required
def api_stats():
    """给前端 fetch 用的统计 JSON：按县区、按类别、按级别。"""
    by_county = (db.session.query(Site.county, func.count(Site.id))
                 .group_by(Site.county)
                 .order_by(func.count(Site.id).desc())
                 .all())
    by_category = (db.session.query(Site.category, func.count(Site.id))
                   .group_by(Site.category)
                   .order_by(func.count(Site.id).desc())
                   .all())
    by_level = (db.session.query(Site.level, func.count(Site.id))
                .group_by(Site.level)
                .order_by(func.count(Site.id).desc())
                .all())
    # 打卡最多的地点 Top 5（验收第 23 条示例：能看打卡最多的地点）
    top_sites = (db.session.query(Site.name, func.count(Checkin.id).label('n'))
                 .join(Checkin, Checkin.site_id == Site.id)
                 .group_by(Site.id, Site.name)
                 .order_by(func.count(Checkin.id).desc(), Site.id)
                 .limit(5).all())
    return ok({
        'county': [{'name': k, 'value': v} for k, v in by_county],
        'category': [{'name': k, 'value': v} for k, v in by_category],
        'level': [{'name': k, 'value': v} for k, v in by_level],
        'topSites': [{'name': k, 'value': v} for k, v in top_sites],
        'checkinByDay': [
            {'name': str(d), 'value': n} for d, n in
            (db.session.query(Checkin.visit_date, func.count(Checkin.id))
             .group_by(Checkin.visit_date)
             .order_by(Checkin.visit_date.desc())
             .limit(14).all())
        ],
    })


# ---------------------------------------------------------------- 返回来源
def _back_url(default):
    """编辑或删除完成后回到来的那一页（保留搜索词与页码）。

    只接受站内 /admin/ 开头的路径，防止被构造成跳去外部站点
    （//evil.com、/admin/..、反斜杠、控制字符等一律拒绝）。
    """
    nxt = (request.values.get('next') or '').strip()
    if not nxt.startswith('/admin/') or nxt.startswith('//'):
        return default
    if '\\' in nxt or any(ord(ch) < 32 or ord(ch) == 127 for ch in nxt):
        return default
    return nxt


# ---------------------------------------------------------------- 通用列表
@bp.route('/<entity>/')
@admin_required
def entity_list(entity):
    cfg = _cfg(entity)
    page = request.args.get('page', 1, type=int)
    kw = (request.args.get('q') or '').strip()
    q = cfg['model'].query
    if kw and cfg.get('search'):
        q = q.filter(or_(*[getattr(cfg['model'], f).like(like_contains(kw), escape='\\')
                           for f in cfg['search']]))
    pag = q.order_by(cfg['model'].id).paginate(page=page, per_page=20, error_out=False)
    return render_template('admin/list.html', entity=entity, cfg=cfg, pag=pag, kw=kw,
                           entities=ENTITIES)


# ---------------------------------------------------------------- 新增 / 编辑
def _form_ctx(entity, cfg, obj, form):
    """表单模板需要的上下文：出处下拉的数据源等。"""
    sources = []
    if any(f[2] == 'source' for f in cfg['fields']):
        sources = Source.query.order_by(Source.id).all()
    return dict(entity=entity, cfg=cfg, obj=obj, form=form,
                entities=ENTITIES, sources=sources)


@bp.route('/<entity>/new', methods=['GET', 'POST'])
@admin_required
def entity_new(entity):
    cfg = _cfg(entity)
    if request.method == 'POST':
        good, msg, obj = _save(cfg, None, entity)
        if good:
            flash('已新增一条%s' % cfg['label'], 'ok')
            return redirect(_back_url(url_for('admin.entity_list', entity=entity)))
        flash(msg, 'warn')
        return render_template('admin/form.html',
                               **_form_ctx(entity, cfg, None, request.form)), 400
    return render_template('admin/form.html',
                           **_form_ctx(entity, cfg, None, {}))


@bp.route('/<entity>/<int:obj_id>/edit', methods=['GET', 'POST'])
@admin_required
def entity_edit(entity, obj_id):
    cfg = _cfg(entity)
    obj = db.session.get(cfg['model'], obj_id)
    if obj is None:
        # 编辑不存在的记录按 404 处理（与详情页一致，不再静默 302 回列表）
        abort(404)
    if request.method == 'POST':
        good, msg, _ = _save(cfg, obj, entity)
        if good:
            flash('已保存修改', 'ok')
            return redirect(_back_url(url_for('admin.entity_list', entity=entity)))
        flash(msg, 'warn')
        return render_template('admin/form.html',
                               **_form_ctx(entity, cfg, obj, request.form)), 400
    return render_template('admin/form.html',
                           **_form_ctx(entity, cfg, obj, {}))


# ---------------------------------------------------------------- 删除
@bp.route('/<entity>/<int:obj_id>/delete', methods=['POST'])
@admin_required
def entity_delete(entity, obj_id):
    cfg = _cfg(entity)
    obj = db.session.get(cfg['model'], obj_id)
    if obj is None:
        flash('记录不存在', 'warn')
        return redirect(_back_url(url_for('admin.entity_list', entity=entity)))

    refs = _references(entity, obj)
    if refs:
        # 验收第 24 条：有引用时给原因、不崩
        flash('删不掉：「%s」还被 %s 引用，先处理那些记录再删。'
              % (getattr(obj, 'name', None) or getattr(obj, 'title', '这条记录'),
                 '、'.join(refs)), 'warn')
        return redirect(_back_url(url_for('admin.entity_list', entity=entity)))

    if entity == 'sites':
        # 坐标与简介是一对一附属数据，随文物一起清掉
        SiteCoord.query.filter_by(site_id=obj.id).delete()
        SiteIntro.query.filter_by(site_id=obj.id).delete()

    db.session.delete(obj)
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        flash('删除失败：%s' % str(exc).split('\n')[0][:160], 'warn')
        return redirect(_back_url(url_for('admin.entity_list', entity=entity)))

    flash('已删除一条%s' % cfg['label'], 'ok')
    return redirect(_back_url(url_for('admin.entity_list', entity=entity)))


# ---------------------------------------------------------------- 照片
def _save_photo(fs, ext):
    rel_dir = os.path.join('uploads', datetime.now().strftime('%Y%m'))
    abs_dir = os.path.join(current_app.static_folder, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    fname = uuid.uuid4().hex + ext
    fs.save(os.path.join(abs_dir, fname))
    return rel_dir.replace('\\', '/') + '/' + fname


@bp.route('/photos', methods=['GET', 'POST'], strict_slashes=False)
@admin_required
def photos():
    errors = []
    if request.method == 'POST':
        site_id = request.form.get('site_id', type=int)
        source_id = request.form.get('source_id', type=int)
        caption = (request.form.get('caption') or '').strip()[:200]
        fs = request.files.get('photo')

        if not site_id:
            errors.append('必须选择这张照片属于哪处文物')
        elif db.session.get(Site, site_id) is None:
            errors.append('文物 ID %s 不存在' % site_id)
        if not source_id:
            # 验收第 22 条硬要求：出处必填
            errors.append('必须填写资料出处（照片来自哪里），这一项不能空')
        elif db.session.get(Source, source_id) is None:
            errors.append('出处 ID %s 不存在' % source_id)

        ext = None
        if fs is None or not fs.filename:
            errors.append('必须选择一张图片')
        else:
            ext = os.path.splitext(fs.filename)[1].lower()
            # 扩展名 + 大小 + 文件头魔数，拒绝改后缀的假图片
            img_err = check_image_file(fs, ext)
            if img_err:
                errors.append(img_err.replace('照片只收', '只收'))

        if errors:
            for e in errors:
                flash(e, 'warn')
        else:
            rel = _save_photo(fs, ext)
            db.session.add(Photo(site_id=site_id, user_id=session['user_id'],
                                 file_path=rel, caption=caption or None,
                                 source_id=source_id))
            db.session.commit()
            flash('照片已上传并记录出处', 'ok')
            return redirect(url_for('admin.photos'))

    rows = Photo.query.order_by(Photo.id.desc()).limit(60).all()
    sites = Site.query.order_by(Site.county, Site.name).all()
    sources = Source.query.order_by(Source.id).all()
    # 校验失败返回 400（原来误用 200），GET 仍是 200
    return render_template('admin/photos.html', rows=rows, sites=sites,
                           sources=sources, entities=ENTITIES), 400 if errors else 200


@bp.route('/photos/<int:photo_id>/delete', methods=['POST'])
@admin_required
def photo_delete(photo_id):
    row = db.session.get(Photo, photo_id)
    if row is None:
        flash('照片不存在', 'warn')
        return redirect(url_for('admin.photos'))
    n = Checkin.query.filter_by(photo_id=row.id).count()
    if n:
        flash('删不掉：这张照片被 %d 条打卡记录引用' % n, 'warn')
        return redirect(url_for('admin.photos'))
    path = safe_upload_path(current_app.static_folder, row.file_path)
    if path:
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
    db.session.delete(row)
    db.session.commit()
    flash('照片已删除', 'ok')
    return redirect(url_for('admin.photos'))
