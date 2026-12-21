"""纪念馆表 museum —— 基础数据，字段不改动。

8 个字段：id / name / site_id / address / facilities / collection / exhibition / source_id
坑：exhibition 里有换行（museum 4/5/6/12/13），前端要 white-space: pre-line。
坑：一个馆可能对应多处文物，列关联文物要去重。
"""
from extensions import db


class Museum(db.Model):
    __tablename__ = 'museum'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'))
    address = db.Column(db.String(200), nullable=False)
    facilities = db.Column(db.Text, nullable=False)
    collection = db.Column(db.Text, nullable=False)
    exhibition = db.Column(db.Text, nullable=False)
    source_id = db.Column(db.Integer, db.ForeignKey('source.id'), nullable=False)

    source = db.relationship('Source', backref='museums')

    def __repr__(self):
        return f'<Museum {self.id} {self.name}>'
