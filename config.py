"""项目配置：数据库、会话密钥、上传限制。

所有关键值都可以用环境变量覆盖，默认值保证在本机/验收环境下开箱即用。
"""
import os


class Config:
    # 数据库连接。换到别的机器时，改这里的用户名、密码与库名（或设 REDMAP_DATABASE_URI）。
    # 这里用的是演示密码，不要写自己常用的密码。
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        'REDMAP_DATABASE_URI',
        'mysql+pymysql://root:change_me@localhost:3306/red_memory?charset=utf8mb4')

    # session（记住谁登录了）要用它签名。全组用同一个；生产部署时用环境变量换掉。
    SECRET_KEY = os.environ.get(
        'REDMAP_SECRET_KEY', 'change_me_session_secret')

    # 照片上传限制：单次请求 5MB 以内，只收 jpg / png
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    UPLOAD_FOLDER = 'static/uploads'
    ALLOWED_IMAGE_EXT = {'.jpg', '.jpeg', '.png'}

    # 会话 Cookie 加固：禁止脚本读取，跨站请求不带（配合 common/security.py 的同源校验）
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    # 仅当通过 HTTPS 部署时再打开：REDMAP_COOKIE_SECURE=1
    SESSION_COOKIE_SECURE = os.environ.get('REDMAP_COOKIE_SECURE') == '1'
