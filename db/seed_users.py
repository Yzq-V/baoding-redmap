# -*- coding: utf-8 -*-
"""建两个账号：admin（管理员）与 testuser（普通用户），用于验收第 14 条权限测试。

用法：D:\\redmap\\.venv\\Scripts\\python.exe D:\\redmap\\db\\seed_users.py
"""
import os
import sys

sys.path.insert(0, r'D:\redmap')
os.chdir(r'D:\redmap')

from werkzeug.security import generate_password_hash

from app import create_app
from extensions import db
from models import AppUser

SEEDS = [
    ('admin', 'admin123', 'admin'),
    ('testuser', 'test123', 'user'),
]

app = create_app()
with app.app_context():
    db.create_all()
    for username, password, role in SEEDS:
        user = AppUser.query.filter_by(username=username).first()
        if user is None:
            db.session.add(AppUser(
                username=username,
                password_hash=generate_password_hash(password),
                role=role,
            ))
            print('新增', username, role)
        else:
            print('已存在', username, user.role)
    db.session.commit()
    print('全部账号：', [(u.id, u.username, u.role) for u in AppUser.query.order_by(AppUser.id).all()])
