"""全站共用的扩展对象。

起步模板里的 models.py 把 db 放在 models 里；我们拆成独立文件，避免循环导入。
app.py 里仍然可以 `from models import db`（models/__init__.py 已转出）。
"""
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
