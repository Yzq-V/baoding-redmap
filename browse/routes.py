"""① 浏览查找（/browse/...）。

验收第 3–8 条：
  3 按县区筛选   4 按级别筛选   5 按类别筛选
  6 按名称搜索   7 分页         8 详情页六字段 + 出处 + 关联馆
"""
from flask import render_template, request
from sqlalchemy import exists, or_
from sqlalchemy.orm import joinedload

from common.search import like_contains
from models import Museum, Photo, Site, SiteCoord, SiteIntro, Source, db

from . import bp

PER_PAGE = 20


def _options():
    """筛选下拉的三个维度，取库里真实存在的值。"""
    counties = [r[0] for r in db.session.query(Site.county).distinct().order_by(Site.county).all()]
    levels = [r[0] for r in db.session.query(Site.level).distinct().order_by(Site.level).all()]
    cats = [r[0] for r in db.session.query(Site.category).distinct().order_by(Site.category).all()]
    return counties, levels, cats


def _snippet(text, kw, before=18, after=42):
    """截取简介里命中关键词前后的一小段，用于搜索结果提示（模板里再做高亮）。"""
    if not text or not kw:
        return ''
    pos = text.lower().find(kw.lower())
    if pos < 0:
        return text[:after] + ('…' if len(text) > after else '')
    start = max(0, pos - before)
    end = min(len(text), pos + len(kw) + after)
    return ('…' if start > 0 else '') + text[start:end] + ('…' if end < len(text) else '')


def _match_notes(sites, kw):
    """为当前页结果补充「简介 / 纪念馆 / 地址」命中提示：一次批量查询，避免 N+1。"""
    ids = [s.id for s in sites]
    if not ids or not kw:
        return {}
    pat = like_contains(kw)
    notes = {}
    intros = SiteIntro.query.filter(
        SiteIntro.site_id.in_(ids), SiteIntro.summary.like(pat, escape='\\')).all()
    for it in intros:
        notes.setdefault(it.site_id, []).append(('简介', _snippet(it.summary, kw)))
    museums = Museum.query.filter(
        Museum.site_id.in_(ids),
        or_(Museum.name.like(pat, escape='\\'), Museum.address.like(pat, escape='\\'))).all()
    for m in museums:
        label = '纪念馆' if kw.lower() in (m.name or '').lower() else '纪念馆地址'
        notes.setdefault(m.site_id, []).append((label, m.name if label == '纪念馆' else m.address))
    coords = SiteCoord.query.filter(
        SiteCoord.site_id.in_(ids), SiteCoord.poi_address.like(pat, escape='\\')).all()
    for c in coords:
        notes.setdefault(c.site_id, []).append(('地址', c.poi_address))
    return notes


@bp.route('/')
def index():
    counties, levels, cats = _options()
    county = request.args.get('county', '').strip()
    level = request.args.get('level', '').strip()
    category = request.args.get('category', '').strip()
    kw = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int) or 1

    q = Site.query
    if county:
        q = q.filter(Site.county == county)
    if level:
        q = q.filter(Site.level == level)
    if category:
        q = q.filter(Site.category == category)
    museum_hits = []
    if kw:
        # 搜索范围：文物名 + 县区 + 标签 + 级别备注 + 简介 + 纪念馆名/地址 + 高德地址
        # 用 EXISTS 子查询而不是 join，避免一条文物因多条匹配记录在结果里重复出现
        pat = like_contains(kw)
        intro_hit = exists().where(
            SiteIntro.site_id == Site.id, SiteIntro.summary.like(pat, escape='\\'))
        museum_hit = exists().where(
            Museum.site_id == Site.id,
            or_(Museum.name.like(pat, escape='\\'), Museum.address.like(pat, escape='\\')))
        coord_hit = exists().where(
            SiteCoord.site_id == Site.id, SiteCoord.poi_address.like(pat, escape='\\'))
        q = q.filter(or_(
            Site.name.like(pat, escape='\\'),
            Site.county.like(pat, escape='\\'),
            Site.tags.like(pat, escape='\\'),
            Site.level_note.like(pat, escape='\\'),
            intro_hit, museum_hit, coord_hit,
        ))
        # 纪念馆单独搜：14 馆里 8 馆 site_id 为 NULL（老师 CSV 原样保留，不强行填充），
        # 只按 Museum.site_id == Site.id 关联会漏掉它们，所以另查一遍直接列在结果上方。
        museum_hits = (Museum.query.filter(or_(
            Museum.name.like(pat, escape='\\'),
            Museum.address.like(pat, escape='\\')))
            .order_by(Museum.id).limit(8).all())

    pag = q.order_by(Site.id).paginate(page=page, per_page=PER_PAGE, error_out=False)
    notes = _match_notes(pag.items, kw) if kw else {}

    return render_template(
        'browse/list.html',
        pag=pag, counties=counties, levels=levels, cats=cats,
        county=county, level=level, category=category, kw=kw,
        notes=notes, museum_hits=museum_hits,
        total=Site.query.count(),
    )


@bp.route('/site/<int:site_id>')
def site_detail(site_id):
    site = db.get_or_404(Site, site_id)
    intro = SiteIntro.query.filter_by(site_id=site_id).first()
    source = db.session.get(Source, site.source_id) if site.source_id else None
    museums = Museum.query.filter_by(site_id=site_id).order_by(Museum.id).all()
    # 预加载每张照片的出处，避免模板里逐张再查一次 source
    photos = (Photo.query.options(joinedload(Photo.source))
              .filter_by(site_id=site_id).order_by(Photo.id.desc()).all())
    coord = SiteCoord.query.filter_by(site_id=site_id).first()
    return render_template(
        'browse/site.html',
        site=site, intro=intro, source=source,
        museums=museums, photos=photos, coord=coord,
    )


@bp.route('/museum/<int:museum_id>')
def museum_detail(museum_id):
    museum = db.get_or_404(Museum, museum_id)
    site = db.session.get(Site, museum.site_id) if museum.site_id else None
    source = db.session.get(Source, museum.source_id) if museum.source_id else None
    sites_here = Site.query.filter_by(source_id=museum.source_id).limit(6).all() if museum.source_id else []
    return render_template(
        'browse/museum.html',
        museum=museum, site=site, source=source, sites_here=sites_here,
    )
