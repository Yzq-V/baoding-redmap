# -*- coding: utf-8 -*-
"""参观计划蓝图（/plan/...）：行程工作台、保存、详情、重排、候选库、分享。

路由表、参数与模板变量契约见 web/docs/_work/r5/SPEC.md §3.1 / §3.4；
业务逻辑与查库都在 trip/service.py，排程在 trip/planner.py。

权限约定：
- 工作台、候选搜索、分享页公开；
- 保存、行程列表、详情、重排、候选库、分享开关、删除都要登录（未登录 302 登录页）；
- 行程只对本人可见：不存在 404，非本人 403（写操作同样校验，不能靠隐藏按钮）。
"""
from flask import abort, flash, redirect, render_template, request, session, url_for

from common.decorators import login_required
from common.responses import ok
from extensions import db
from models import AppUser, Site, Trip

from . import bp, service
from .service import ORIGINS, PACE_LIST


def _current_user():
    """按 session 里的 user_id 查当前用户；未登录或账号已删除返回 None。"""
    uid = session.get('user_id')
    if not uid:
        return None
    return db.session.get(AppUser, uid)


def _owned_trip(trip_id):
    """取当前用户的行程：不存在 404，不是本人 403（403 页用行程专属说明，而非管理员文案）。"""
    trip = db.session.get(Trip, trip_id)
    if trip is None:
        abort(404)
    user = _current_user()
    if user is None or trip.user_id != user.id:
        abort(403, description='这不是你的行程，无法查看或修改。')
    return trip


@bp.route('/')
def index():
    """行程工作台：解析参数、按需排程，渲染设置表单 + 计划结果 + 我的行程。"""
    user = _current_user()
    logged_in = user is not None
    ctx = service.index_context(request.args)
    my_trips = service.my_trips(user.id, limit=5) if logged_in else []
    return render_template(
        'trip/index.html',
        origins=ORIGINS,
        paces=PACE_LIST,
        pace_map=service.PACES,
        settings=ctx['settings'],
        candidates_selected=ctx['candidates_selected'],
        plan=ctx['plan'],
        pool_size=ctx['pool_size'],
        my_trips=my_trips,
        error=ctx['error'],
        logged_in=logged_in,
        sites_json_url=url_for('trip.sites_json'),
        sites_param=ctx['sites_param'],
        all_sites=service.all_sites(),
        go=ctx['go'],
        site_id=ctx['site_id'],
    )


@bp.route('/sites.json')
def sites_json():
    """候选文物搜索接口（工作台添加候选用）：支持 q / county / level。"""
    q = (request.args.get('q') or '').strip()[:50]
    county = (request.args.get('county') or '').strip()
    level = (request.args.get('level') or '').strip()
    items = service.sites_json_items(q=q, county=county, level=level)
    return ok({'items': items, 'total': len(items)})


@bp.route('/save', methods=['POST'])
def save():
    """保存当前排程为一条行程（登录必需；未登录回登录页，next=/plan/）。"""
    user = _current_user()
    if user is None:
        session.clear()
        return redirect(url_for('auth.login', next=url_for('trip.index')))
    settings = service.parse_settings(request.form)
    site_ids = service.existing_site_ids(service.parse_site_ids(request.form))
    title = (request.form.get('title') or '').strip()
    trip, err = service.create_trip(user.id, settings, site_ids, title=title)
    if err:
        flash(err, 'warn')
        return redirect(url_for('trip.index', **service.settings_to_query(settings, site_ids)))
    flash('行程已保存，可以在「我的行程」里继续调整或分享。', 'ok')
    return redirect(url_for('trip.detail', trip_id=trip.trip_id))


@bp.route('/trips')
@login_required
def trips():
    """我的行程列表。"""
    user = _current_user()
    return render_template('trip/trips.html',
                           trips=service.my_trips(user.id, limit=0),
                           logged_in=True)


@bp.route('/<int:trip_id>')
@login_required
def detail(trip_id):
    """行程详情：查看计划、重排设置、候选库管理、分享与删除。"""
    trip = _owned_trip(trip_id)
    owner = db.session.get(AppUser, trip.user_id)
    candidates = service.candidate_library(trip)
    return render_template(
        'trip/detail.html',
        trip=service.trip_dict(trip),
        plan=service.plan_of(trip),
        candidates=candidates,
        origins=ORIGINS,
        paces=PACE_LIST,
        error=None,
        sites_json_url=url_for('trip.sites_json'),
        sites_param=','.join(str(c['id']) for c in candidates),
        logged_in=True,
        owner_name=owner.username if owner else '',
    )


@bp.route('/<int:trip_id>/plan', methods=['POST'])
@login_required
def replan(trip_id):
    """按表单重排行程（表单里出现的设置字段才更新，缺省保留原值）。"""
    trip = _owned_trip(trip_id)
    err = service.replan_trip(trip, request.form)
    if err:
        flash(err, 'warn')
    else:
        flash('已按新设置重新规划行程。', 'ok')
    return redirect(url_for('trip.detail', trip_id=trip_id))


@bp.route('/<int:trip_id>/items', methods=['POST'])
@login_required
def add_item(trip_id):
    """把一处文物加入候选库（site_id）。"""
    trip = _owned_trip(trip_id)
    site_id = service.arg_int(request.form, 'site_id')
    if site_id is None:
        flash('请填写要添加的文物编号。', 'warn')
        return redirect(url_for('trip.detail', trip_id=trip_id))
    if db.session.get(Site, site_id) is None:
        flash('没有找到编号为 %d 的文物。' % site_id, 'warn')
        return redirect(url_for('trip.detail', trip_id=trip_id))
    flash(service.add_item(trip, site_id), 'ok')
    return redirect(url_for('trip.detail', trip_id=trip_id))


@bp.route('/<int:trip_id>/items/<int:site_id>/remove', methods=['POST'])
@login_required
def remove_item(trip_id, site_id):
    """从候选库移除一处文物（status=removed，不物理删除）。"""
    trip = _owned_trip(trip_id)
    msg = service.remove_item(trip, site_id)
    if msg is None:
        flash('候选库中没有该文物。', 'warn')
    else:
        flash(msg, 'ok')
    return redirect(url_for('trip.detail', trip_id=trip_id))


@bp.route('/<int:trip_id>/share', methods=['POST'])
@login_required
def share(trip_id):
    """开启 / 取消分享链接：enable=1 生成，否则取消。"""
    trip = _owned_trip(trip_id)
    enable = str(request.form.get('enable') or '').strip() == '1'
    flash(service.set_share(trip, enable), 'ok')
    return redirect(url_for('trip.detail', trip_id=trip_id))


@bp.route('/<int:trip_id>/delete', methods=['POST'])
@login_required
def delete(trip_id):
    """删除自己的行程（连带 trip_item 由外键 / ORM 级联删除）。"""
    trip = _owned_trip(trip_id)
    db.session.delete(trip)
    db.session.commit()
    flash('行程已删除。', 'ok')
    return redirect(url_for('trip.trips'))


@bp.route('/share/<token>')
def share_view(token):
    """公开分享页：token 无效 404，不需要登录，也不暴露编辑入口。"""
    if not token or len(token) > 32:
        abort(404)
    trip = Trip.query.filter_by(share_token=token).first()
    if trip is None:
        abort(404)
    owner = db.session.get(AppUser, trip.user_id)
    return render_template(
        'trip/share.html',
        trip=service.trip_dict(trip),
        plan=service.plan_of(trip),
        owner_name=owner.username if owner else '',
        shared=True,
        logged_in=_current_user() is not None,
    )
