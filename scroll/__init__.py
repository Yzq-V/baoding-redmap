"""红迹长卷（骨架占位，由 dev-scroll 实现）。"""
from flask import Blueprint

bp = Blueprint('scroll', __name__, url_prefix='/scroll',
               template_folder='templates', static_folder='static')

from . import routes  # noqa: E402,F401
