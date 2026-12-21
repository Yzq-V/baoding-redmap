"""文物简介（数据溯源补充表）。

名录原文只有名称/县区/级别/批次/备注，没有简介。本表存放从权威来源补充的
简介，一条文物最多一条，来源（出处说明 + 链接）全部可追溯，绝不自造内容。

kind 区分两类内容：
  intro   —— 文物本体介绍（位置、始建年代、面积、纪念对象、修缮记录）
  history —— 相关史事背景（该处发生的具体历史事件、人物活动），非本体介绍
"""
from datetime import datetime

from extensions import db


class SiteIntro(db.Model):
    __tablename__ = 'site_intro'

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'), nullable=False, unique=True)
    summary = db.Column(db.Text, nullable=False)
    source_note = db.Column(db.String(200), nullable=False, default='')
    source_url = db.Column(db.String(300), nullable=False, default='')
    extra = db.Column(db.String(300), nullable=False, default='')
    kind = db.Column(db.String(20), nullable=False, default='intro')
    created_at = db.Column(db.DateTime, default=datetime.now)

    site = db.relationship('Site', backref=db.backref('intro', uselist=False))

    def __repr__(self):
        return f'<SiteIntro site={self.site_id}>'
