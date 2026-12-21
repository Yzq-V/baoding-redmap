"""① 浏览查找。这一块的视图函数写在 routes.py，模板放 templates/browse/，样式和脚本放 static/。"""
from flask import Blueprint

bp = Blueprint('browse', __name__, url_prefix='/browse',
               template_folder='templates', static_folder='static')

from . import routes  # noqa: E402,F401  放在最后：routes.py 要用上面的 bp
