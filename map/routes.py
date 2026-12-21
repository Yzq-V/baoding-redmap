"""地图页（/map/...）：加载全部已采坐标的文物，支持县区/级别/类别筛选。

验收对应：第 9 条（地图页能打开、加载所有已采坐标文物）、第 10 条（点标记看名称/级别/县区/类别，
数据来自数据库而非写死）、第 11 条（按县区或类别筛选标记）、第 12 条（点「查看详情」跳详情页）。
"""
from flask import redirect, render_template, request, session, url_for
from sqlalchemy import func, or_

from common.responses import ok
from common.search import like_contains, like_prefix
from extensions import db
from models import Checkin, Site, SiteCoord

from . import bp

# 保定市地理中心（GCJ-02），地图初始视角
CENTER = (38.87, 115.46)
DEFAULT_ZOOM = 9


@bp.route('/')
def index():
    counties = [r[0] for r in db.session.query(Site.county).distinct().order_by(Site.county).all()]
    cats = [r[0] for r in db.session.query(Site.category).distinct().order_by(Site.category).all()]
    levels = [r[0] for r in db.session.query(Site.level).distinct().order_by(Site.level).all()]
    total = db.session.query(func.count(SiteCoord.site_id)).scalar() or 0

    # 联动参数：从浏览页 / 详情页 / 足迹页带过来的初始筛选（县区、级别、类别、关键词、去过、精确坐标）
    # 以及要定位打开的文物 site_id。只接受库里真实存在的选项，乱填的值忽略。
    county = (request.args.get('county') or '').strip()
    category = (request.args.get('category') or '').strip()
    level = (request.args.get('level') or '').strip()
    kw = (request.args.get('q') or '').strip()[:50]
    only_visited = (request.args.get('visited') or '').strip().lower() in ('1', 'true', 'yes')
    only_precise = (request.args.get('precise') or '').strip().lower() in ('1', 'true', 'yes')
    site_id = request.args.get('site_id', type=int)
    if county not in counties:
        county = ''
    if category not in cats:
        category = ''
    if level not in levels:
        level = ''
    initial = {
        'county': county, 'category': category, 'level': level,
        'visited': only_visited, 'precise': only_precise,
        'q': kw, 'site_id': site_id,
    }
    return render_template(
        'map/index.html',
        counties=counties, cats=cats, levels=levels,
        total=total, center=CENTER, zoom=DEFAULT_ZOOM,
        initial=initial,
    )


@bp.route('/markers')
def markers():
    """返回 GeoJSON 风格的标记列表；筛选参数全部来自查询串。"""
    county = (request.args.get('county') or '').strip()
    category = (request.args.get('category') or '').strip()
    level = (request.args.get('level') or '').strip()
    kw = (request.args.get('q') or '').strip()
    # visited=1 只看当前登录用户去过的；precise=1 只看精确/较精确坐标（exact/fuzzy）
    only_visited = (request.args.get('visited') or '').strip().lower() in ('1', 'true', 'yes')
    only_precise = (request.args.get('precise') or '').strip().lower() in ('1', 'true', 'yes')

    q = db.session.query(Site, SiteCoord).join(SiteCoord, SiteCoord.site_id == Site.id)
    if county:
        q = q.filter(Site.county == county)
    if category:
        q = q.filter(Site.category == category)
    if level:
        # level 在库里是「省级文物保护单位」这类全称，按前缀匹配（转义 % _ \ 防止通配符注入）
        q = q.filter(Site.level.like(like_prefix(level), escape='\\'))
    if kw:
        # 关键词匹配名称、地址、县区、类别；like_contains 会转义 % _ \ 防止通配符注入
        pat = like_contains(kw)
        q = q.filter(or_(Site.name.like(pat, escape='\\'),
                         Site.county.like(pat, escape='\\'),
                         Site.category.like(pat, escape='\\'),
                         SiteCoord.poi_address.like(pat, escape='\\')))
    if only_precise:
        q = q.filter(SiteCoord.match_level.in_(('exact', 'fuzzy')))

    # 已登录时把「去过」的文物标出来，地图上实心金点与红色空心点一眼可分
    uid = session.get('user_id')
    visited_sub = None
    if uid:
        visited_sub = db.session.query(Checkin.site_id).filter(Checkin.user_id == uid)
    if only_visited:
        if visited_sub is None:
            # 未登录没有「去过」记录，直接返回空集
            q = q.filter(Site.id < 0)
        else:
            q = q.filter(Site.id.in_(visited_sub))
    visited = {r[0] for r in visited_sub.distinct()} if visited_sub is not None else set()

    items = []
    for site, coord in q.order_by(Site.id).all():
        items.append({
            'id': site.id,
            'name': site.name,
            'county': site.county,
            'level': site.level,
            'levelShort': _level_short(site.level),
            'category': site.category,
            'tags': site.tags or '',
            'lat': float(coord.lat),
            'lng': float(coord.lng),
            'precise': coord.match_level in ('exact', 'fuzzy'),
            'visited': site.id in visited,
            'address': coord.poi_address or '',
            'url': url_for('browse.site_detail', site_id=site.id),
            'source': coord.map_source or '高德地图',
        })
    resp = ok({'items': items, 'total': len(items)})
    # 带登录态的「去过」标记因人而异，只允许浏览器私有缓存，避免多人共用设备时串号
    resp.headers['Cache-Control'] = 'private, max-age=30'
    return resp


def _level_short(level):
    if not level:
        return ''
    if level.startswith('全国重点'):
        return '全国重点'
    if level.startswith('省级'):
        return '省级'
    if level.startswith('市级'):
        return '市级'
    if level.startswith('县级'):
        return '县级'
    return level


@bp.route('/plan')
def plan_view():
    """旧入口兼容：参观计划已迁移到 trip 蓝图（/plan/），这里 302 过去并保留预选文物 site_id。"""
    site_id = request.args.get('site_id', type=int)
    target = url_for('trip.index')
    if site_id is not None:
        target = url_for('trip.index', site_id=site_id)
    return redirect(target)
