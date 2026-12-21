"""⑥ 参观计划（行程规划）。这一块的视图函数写在 routes.py，模板放 templates/trip/，样式和脚本放 static/。"""
from flask import Blueprint

bp = Blueprint('trip', __name__, url_prefix='/plan',
               template_folder='templates', static_folder='static')

from . import routes  # noqa: E402,F401  放在最后：routes.py 要用上面的 bp
