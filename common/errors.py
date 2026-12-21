"""统一错误页：不许把 traceback 吐给用户。"""
from flask import render_template

from extensions import db


def register_error_handlers(app):
    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html'), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        # 例如直接在地址栏 GET /auth/logout（只允许 POST）：给友好提示页而不是默认的 405 文本
        return render_template('errors/405.html'), 405

    @app.errorhandler(403)
    def forbidden(e):
        # 业务可 abort(403, description='中文说明') 覆盖默认的管理员文案；未传时保持原样
        desc = getattr(e, 'description', None) or ''
        detail = desc if '你' in desc else None
        return render_template('errors/403.html', detail=detail), 403

    @app.errorhandler(413)
    def too_large(e):
        return render_template('errors/413.html'), 413

    @app.errorhandler(500)
    def server_error(e):
        # 出错后回滚当前会话，避免半截事务影响后续请求
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass
        app.logger.exception('服务器内部错误')
        return render_template('errors/500.html'), 500
