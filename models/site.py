"""文物表 site —— 基础数据，字段不改动。

10 个字段：id / name / county / level / batch / source_seq / level_note / category / tags / source_id
注意：没有 address、没有 summary、没有 era。详情页不要假装有简介。
"""
from extensions import db


class Site(db.Model):
    __tablename__ = 'site'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    county = db.Column(db.String(20), nullable=False)
    level = db.Column(db.String(20), nullable=False)
    batch = db.Column(db.SmallInteger, nullable=False)
    source_seq = db.Column(db.Integer, nullable=False)
    level_note = db.Column(db.String(300))
    category = db.Column(db.String(20), nullable=False)
    tags = db.Column(db.String(100))
    source_id = db.Column(db.Integer, db.ForeignKey('source.id'), nullable=False)

    source = db.relationship('Source', backref='sites')
    coord = db.relationship('SiteCoord', backref='site', uselist=False)
    museums = db.relationship('Museum', backref='site')

    def __repr__(self):
        return f'<Site {self.id} {self.name}>'
