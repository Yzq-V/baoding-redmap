"""③ 我的足迹（/footprint/...）：打卡、照片、删除、按时间排成路线。

验收对应：
  第 15 条 登录用户能给某处文物打卡（日期、感想、照片）
  第 16 条 打卡照片只收 jpg/png、限制大小、服务器上重命名
  第 17 条 能查看自己的足迹列表（按时间）
  第 18 条 能删除自己的打卡记录（且只能删自己的）
  第 19 条 足迹按 visit_date 排序展示成一条路线，不是按 id
"""
import os
import uuid
from datetime import date, datetime

from flask import current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy.orm import joinedload

from common.decorators import login_required
from common.uploads import check_image_file, safe_upload_path
from extensions import db
from models import Checkin, Site, SiteCoord

from . import bp

ALLOWED_EXT = {'.jpg', '.jpeg', '.png'}
MAX_PHOTO_BYTES = 5 * 1024 * 1024      # 与 config.MAX_CONTENT_LENGTH 一致
NOTE_MAX = 500
EARLIEST_VISIT = date(1900, 1, 1)      # 参观日期合理下限，挡住 0001 年之类的误填


def _my_rows():
    # joinedload 一次取回文物信息，避免模板里逐条再查 site
    return (Checkin.query
            .options(joinedload(Checkin.site))
            .filter_by(user_id=session['user_id'])
            .order_by(Checkin.visit_date.desc(), Checkin.id.desc())
            .all())


def _group_by_month(rows):
    """按「2026 年 12 月」分组，模板里画时间轴用。"""
    groups = []
    for r in rows:
        key = r.visit_date.strftime('%Y 年 %m 月')
        if not groups or groups[-1]['month'] != key:
            groups.append({'month': key, 'items': []})
        groups[-1]['items'].append(r)
    return groups


def _stats(rows):
    return {
        'checkins': len(rows),
        'sites': len({r.site_id for r in rows}),
        'counties': len({r.site.county for r in rows if r.site}),
        'photos': sum(1 for r in rows if r.photo_path),
    }


def _save_photo(fs, ext):
    """uuid 重命名后落到 static/uploads/YYYYMM/，返回相对 static 的路径。"""
    rel_dir = os.path.join('uploads', datetime.now().strftime('%Y%m'))
    abs_dir = os.path.join(current_app.static_folder, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    fname = uuid.uuid4().hex + ext
    fs.save(os.path.join(abs_dir, fname))
    return rel_dir.replace('\\', '/') + '/' + fname


def _remove_photo(rel_path):
    # 只删 static/uploads 目录内的文件，防止数据库里的异常路径越界删除
    path = safe_upload_path(current_app.static_folder, rel_path)
    if not path:
        return
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


@bp.route('/')
@login_required
def index():
    rows = _my_rows()
    # 第 19 条：有时间轴，也要把「没有地图坐标的地点」单独列出来，不能静默丢掉
    site_ids = {r.site_id for r in rows}
    coord_ids = set()
    if site_ids:
        coord_ids = {r[0] for r in db.session.query(SiteCoord.site_id)
                     .filter(SiteCoord.site_id.in_(site_ids)).all()}
    with_coord = [r for r in rows if r.site_id in coord_ids]
    without_coord = [r for r in rows if r.site_id not in coord_ids]
    return render_template(
        'footprint/index.html',
        groups=_group_by_month(with_coord),
        without_coord=without_coord,
        stats=_stats(rows),
        total_sites=db.session.query(db.func.count(Site.id)).scalar() or 0,
    )


@bp.route('/checkin', methods=['GET', 'POST'])
@login_required
def checkin():
    site_id = request.values.get('site_id', type=int)
    sites = Site.query.order_by(Site.county, Site.name).all()
    today = date.today()

    if request.method == 'GET':
        return render_template('footprint/checkin.html', sites=sites, site_id=site_id,
                               today=today.isoformat())

    # ---------- POST ----------
    errors = []

    site = db.session.get(Site, site_id) if site_id else None
    if site is None:
        errors.append('请选择要打卡的文物')

    raw_date = (request.form.get('visit_date') or '').strip()
    try:
        visit_date = datetime.strptime(raw_date, '%Y-%m-%d').date()
    except ValueError:
        visit_date = None
        errors.append('日期格式不正确')
    if visit_date and visit_date < EARLIEST_VISIT:
        errors.append('参观日期过早，请检查年份')
    if visit_date and visit_date > today:
        errors.append('参观日期不能晚于今天')

    note = (request.form.get('note') or '').strip()
    if len(note) > NOTE_MAX:
        errors.append('感想最多 %d 字，现在 %d 字' % (NOTE_MAX, len(note)))

    fs = request.files.get('photo')
    ext = None
    if fs is not None and fs.filename:
        ext = os.path.splitext(fs.filename)[1].lower()
        if ext not in ALLOWED_EXT:
            errors.append('照片只收 .jpg / .jpeg / .png')
        else:
            # 大小 + 文件头魔数校验，挡住「改后缀的假图片」
            img_err = check_image_file(fs, ext)
            if img_err:
                errors.append('照片只收 .jpg / .jpeg / .png' if '只收' in img_err else img_err)

    if errors:
        for e in errors:
            flash(e, 'warn')
        return render_template('footprint/checkin.html', sites=sites, site_id=site_id,
                               today=today.isoformat(), note=note, raw_date=raw_date), 400

    # 同一用户 + 同一文物 + 同一天只保留一条记录：已存在则更新原记录（note / photo_path），不新增行
    # 这样护照、足迹统计不会被重复打卡灌水，用户想补写感想或换照片也直接更新
    existing = Checkin.query.filter_by(
        user_id=session['user_id'], site_id=site.id, visit_date=visit_date).first()

    if existing is not None:
        new_photo = _save_photo(fs, ext) if ext else None
        if note:
            existing.note = note
        if new_photo:
            _remove_photo(existing.photo_path)   # 新图落盘成功后再删旧图，避免两头落空
            existing.photo_path = new_photo
        db.session.commit()
        flash('已更新同日打卡：%s（%s）' % (site.name, visit_date.isoformat()), 'ok')
        return redirect(url_for('footprint.index'))

    photo_path = _save_photo(fs, ext) if ext else None
    row = Checkin(
        user_id=session['user_id'],
        site_id=site.id,
        visit_date=visit_date,
        note=note or None,
        photo_path=photo_path,
    )
    db.session.add(row)
    db.session.commit()

    flash('已打卡：%s（%s）' % (site.name, visit_date.isoformat()), 'ok')
    return redirect(url_for('footprint.index'))


@bp.route('/checkin/<int:checkin_id>/delete', methods=['POST'])
@login_required
def delete(checkin_id):
    # 用 user_id 一起过滤：别人的记录查不到，既不泄露存在性也删不掉
    row = Checkin.query.filter_by(id=checkin_id, user_id=session['user_id']).first()
    if row is None:
        flash('这条记录不存在，或者不属于你', 'warn')
        return redirect(url_for('footprint.index'))

    _remove_photo(row.photo_path)
    db.session.delete(row)
    db.session.commit()
    flash('已删除这条打卡记录', 'ok')
    return redirect(url_for('footprint.index'))
