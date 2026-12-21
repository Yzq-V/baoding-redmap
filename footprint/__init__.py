"""③ 我的足迹。这一块的视图函数写在 routes.py，模板放 templates/footprint/，样式和脚本放 static/。"""
from flask import Blueprint

bp = Blueprint('footprint', __name__, url_prefix='/footprint',
               template_folder='templates', static_folder='static')

from . import routes  # noqa: E402,F401  放在最后：routes.py 要用上面的 bp
