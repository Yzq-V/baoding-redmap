"""国家级名录表 designation —— 基础数据，字段不改动。

8 个字段：id / list_name / item_name / address / site_id / museum_id / match_note / source_id
坑：site_id 空 8 条、museum_id 空 10 条、双空 4 条（9/12/14/16）——显示前必须判空。
"""
from extensions import db


class Designation(db.Model):
    __tablename__ = 'designation'

    id = db.Column(db.Integer, primary_key=True)
    list_name = db.Column(db.String(50), nullable=False)
    item_name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(200))
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'))
    museum_id = db.Column(db.Integer, db.ForeignKey('museum.id'))
    match_note = db.Column(db.String(200), nullable=False)
    source_id = db.Column(db.Integer, db.ForeignKey('source.id'), nullable=False)

    source = db.relationship('Source', backref='designations')

    def __repr__(self):
        return f'<Designation {self.id} {self.item_name[:12]}>'
