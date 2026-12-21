"""用户表 app_user —— 本组新建，DDL 在 db/extra.sql。

密码只存 generate_password_hash 的结果（werkzeug 默认 scrypt，库里以 scrypt: 开头），
绝不存明文，也不存 md5/sha1。
"""
from extensions import db


class AppUser(db.Model):
    __tablename__ = 'app_user'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='user')  # user | admin
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())

    def __repr__(self):
        return f'<AppUser {self.id} {self.username} {self.role}>'
