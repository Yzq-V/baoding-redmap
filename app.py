"""保定红色足迹地图：程序入口。运行：python app.py，然后浏览器打开 http://127.0.0.1:5000/

这里只做三件事：读设置、连数据库、把五块（五个蓝图）挂上来。各块的代码在各自的文件夹里。
"""
from flask import Flask, render_template
from sqlalchemy import text

from common.errors import register_error_handlers
from common.search import highlight
from common.security import register_security
from common.stats import get_counts, inject_counts
from config import Config
from models import db


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    register_error_handlers(app)
    register_security(app)
    # 模板里用到的全站统计数字（site_count / county_count / ...）统一由上下文处理器注入
    app.context_processor(inject_counts)
    # 搜索结果关键词高亮过滤器：{{ text | hl(kw) }}，先转义原文再包 <mark>，防 XSS
    app.jinja_env.filters['hl'] = highlight

    from auth import bp as auth_bp        # 公共部分：注册、登录、退出   /auth/...
    from browse import bp as browse_bp    # ① 浏览查找                 /browse/...
    from map import bp as map_bp          # ② 地图                     /map/...
    from footprint import bp as footprint_bp  # ③ 我的足迹             /footprint/...
    from admin import bp as admin_bp      # ④ 管理和统计               /admin/...
    from route import bp as lines_bp      # ⑤ 主题线路与红色护照        /route/...
    from trip import bp as trip_bp        # ⑥ 参观计划（行程规划）      /plan/...
    from scroll import bp as scroll_bp    # ⑦ 红迹长卷（滚动叙事）      /scroll/...
    from atlas import bp as atlas_bp      # ⑧ 薪火星图（点亮地图）      /atlas/...
    for bp in (auth_bp, browse_bp, map_bp, footprint_bp, admin_bp, lines_bp, trip_bp, scroll_bp, atlas_bp):
        app.register_blueprint(bp)

    @app.route('/')
    def index():
        # 首页数据条：全部是真实统计（与页头/线路页共用一份），查不到就给 0，绝不因为数据库挂了打不开首页
        counts = get_counts()
        stats = {
            'sites': counts['sites'], 'counties': counts['counties'],
            'categories': counts['categories'], 'national': counts['national'],
            'province': counts['province'], 'museums': counts['museums'],
            'with_intro': counts['with_intro'],
        }
        return render_template('index.html', stats=stats)

    return app


app = create_app()

if __name__ == '__main__':
    # 默认只在本机访问；想让同一 WiFi 下的手机打开，先设环境变量再启动：
    #   PowerShell:  $env:REDMAP_HOST='0.0.0.0'; python app.py
    #   然后手机浏览器访问  http://<电脑的局域网 IP>:5000
    import os
    host = os.environ.get('REDMAP_HOST', '127.0.0.1')
    port = int(os.environ.get('REDMAP_PORT', '5000'))
    # 默认关闭调试器（避免报错页泄露源码/栈信息）；需要热重载时设 REDMAP_DEBUG=1 再启动
    debug = os.environ.get('REDMAP_DEBUG') == '1'
    app.run(host=host, port=port, debug=debug)
