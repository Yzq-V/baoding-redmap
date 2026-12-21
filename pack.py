"""pack.py：把要交的文件打成一个 zip，放在项目文件夹里的 packed 文件夹中，然后到 Moodle 上交这个 zip。

在项目文件夹（如 D:\\redmap）的地址栏输入 cmd 回车，打开命令行窗口，再输入：

中间节点和个人终版（交自己负责的那一块）：
    python pack.py map                         只交 map 文件夹（map 换成你负责的文件夹）
    python pack.py map templates/base.html     map 文件夹，加上这次改过的公共文件
小组终版（交整个网站，组里一人交）：
    python pack.py --all                       整个项目；先在项目文件夹里导出 数据库导出.sql
    （--all 也可以写成 --全部）

zip 里的路径从项目文件夹开始（map/routes.py、templates/base.html……）。
虚拟环境（venv、.venv、env）、__pycache__、packed 文件夹自动跳过。
"""
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKIP_DIRS = {'.venv', 'venv', 'env', '__pycache__', '.git', '.idea', '.vscode', 'packed', '打包', 'instance', 'node_modules'}
SKIP_FILES = {'_err.log', '_run.log', '_stdout.log', 'nohup.out'}
LIMIT_MB = {'个人': 20, '全部': 50}
# 可单独打包的代码块（文件夹名）：五个原有模块 + 线路 / 参观计划 / 红迹长卷 / 薪火星图
BLOCKS = ['auth', 'browse', 'map', 'footprint', 'admin', 'route', 'trip', 'scroll', 'atlas']


def files_under(p):
    if p.is_file():
        yield p
        return
    for f in sorted(p.rglob('*')):
        if f.is_file() and not (set(f.relative_to(ROOT).parts[:-1]) & SKIP_DIRS) and f.suffix != '.pyc' and f.name not in SKIP_FILES:
            yield f


def main(args):
    if not args or args[0] in ('-h', '--help', '/?'):
        print(__doc__)
        return 1
    whole = args[0] in ('--all', '--全部')
    targets = [ROOT] if whole else []
    if not whole:
        for a in args:
            p = (ROOT / a).resolve()
            if not p.exists():
                print('找不到：%s' % a)
                print('要写项目文件夹里的文件夹名，如：%s；公共文件写成 templates/base.html 这样。' % '、'.join(BLOCKS))
                return 1
            if ROOT not in p.parents and p != ROOT:
                print('只能打包项目文件夹里面的东西：%s' % a)
                return 1
            if p == ROOT:
                print('要交整个项目请用：python pack.py --all')
                return 1
            targets.append(p)
    files = []
    for t in targets:
        for f in files_under(t):
            if f not in files:
                files.append(f)
    if not files:
        print('没有可打包的文件：%s 里是空的。' % '、'.join(args))
        return 1
    if whole and not (ROOT / '数据库导出.sql').is_file():
        print('提醒：项目文件夹里没有 数据库导出.sql。小组终版要带上它，导出方法见 运行说明.txt 第 9 条。')
    out_dir = ROOT / 'packed'
    out_dir.mkdir(exist_ok=True)
    name = ('all' if whole else '-'.join(Path(a).name for a in args[:2])) + time.strftime('-%Y%m%d-%H%M') + '.zip'
    out = out_dir / name
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(ROOT).as_posix())
    mb = out.stat().st_size / 1024 / 1024
    print('打好了：%s（%d 个文件，%.1f MB）' % (out, len(files), mb))
    limit = LIMIT_MB['全部' if whole else '个人']
    if mb > limit:
        print('太大了：Moodle 上这个作业最多收 %d MB。把照片压小（每张 1 MB 以内）再打一次。' % limit)
        return 2
    print('下一步：打开项目文件夹里的 packed 文件夹，把这个 zip 拖到 Moodle 作业的上传框里，点“保存更改”。')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
