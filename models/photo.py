"""照片表 photo —— 本组新建。

验收第 22 条：出处必填，未填无法写入数据库（source_id NOT NULL）。
验收第 16 条：只收 jpg/png、限制大小、服务器上重命名。
"""
from extensions import db


class Photo(db.Model):
    __tablename__ = 'photo'

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey('site.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('app_user.id'), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.String(200))
    source_id = db.Column(db.Integer, db.ForeignKey('source.id'), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    source = db.relationship('Source', backref='photos')

    def __repr__(self):
        return f'<Photo {self.id} {self.file_path}>'
