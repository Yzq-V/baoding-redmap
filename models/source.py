"""出处表 source —— 基础数据，字段不改动。

6 个字段：id / title / publisher / publish_date / url / accessed_date
"""
from extensions import db


class Source(db.Model):
    __tablename__ = 'source'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    publisher = db.Column(db.String(100), nullable=False)
    publish_date = db.Column(db.Date, nullable=False)
    url = db.Column(db.String(300), nullable=False)
    accessed_date = db.Column(db.Date, nullable=False)

    def __repr__(self):
        return f'<Source {self.id} {self.title[:12]}>'
