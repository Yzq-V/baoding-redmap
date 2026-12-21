"""薪火星图（骨架占位，由 dev-atlas 实现）。"""
from flask import Blueprint

bp = Blueprint('atlas', __name__, url_prefix='/atlas',
               template_folder='templates', static_folder='static')

from . import routes  # noqa: E402,F401
