"""上传文件的公共校验：大小、扩展名、文件头魔数、静态目录内的安全路径。

打卡照片（footprint）与管理端照片（admin）共用，避免两处规则各写一套。
"""
import os

ALLOWED_IMAGE_EXT = {'.jpg', '.jpeg', '.png'}
MAX_PHOTO_BYTES = 5 * 1024 * 1024  # 单张照片上限 5MB


def check_image_file(fs, ext):
    """校验上传文件（FileStorage 或测试里的 BytesIO）。

    返回 None 表示通过，否则返回给用户看的错误文案。
    顺序：扩展名 → 大小 → 文件头魔数（防止把 .exe 改名为 .jpg 传上来）。
    """
    if ext not in ALLOWED_IMAGE_EXT:
        return '只收 .jpg / .jpeg / .png 照片'
    stream = getattr(fs, 'stream', fs)
    try:
        pos = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(pos)
    except (OSError, AttributeError):
        size = None
    if size is not None and size > MAX_PHOTO_BYTES:
        return '照片不能超过 5 MB'
    try:
        pos = stream.tell()
        head = stream.read(8)
        stream.seek(pos)
    except (OSError, AttributeError):
        head = b''
    if ext == '.png' and not head.startswith(b'\x89PNG\r\n\x1a\n'):
        return '文件内容不是有效的 PNG 图片'
    if ext in ('.jpg', '.jpeg') and not head.startswith(b'\xff\xd8\xff'):
        return '文件内容不是有效的 JPG 图片'
    return None


def safe_upload_path(static_folder, rel_path):
    """把数据库里保存的相对路径解析成 static 目录内的绝对路径。

    rel_path 以 'uploads/...' 开头（相对于 static 目录）。任何试图跳出
    static/uploads 的路径（..、绝对路径、反斜杠穿越）一律返回 None，调用方不得删除文件。
    """
    if not rel_path or not isinstance(rel_path, str):
        return None
    rel = rel_path.replace('\\', '/').lstrip('/')
    if not rel.startswith('uploads/'):
        return None
    base = os.path.realpath(os.path.join(static_folder, 'uploads'))
    try:
        path = os.path.realpath(os.path.join(static_folder, rel.replace('/', os.sep)))
        if os.path.normcase(os.path.commonpath([base, path])) != os.path.normcase(base):
            return None
    except (ValueError, OSError):
        return None
    if os.path.normcase(path) == os.path.normcase(base):
        return None
    return path
