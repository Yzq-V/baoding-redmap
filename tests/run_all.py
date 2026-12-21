# -*- coding: utf-8 -*-
"""统一测试入口：依次运行 tests/ 下全部脚本，汇总 PASS/FAIL 与退出码。

用法（在 D:\\redmap 下）：
    .venv\\Scripts\\python.exe tests\\run_all.py                  # 跑全部（要求 5000 已启动）
    .venv\\Scripts\\python.exe tests\\run_all.py --start-server   # 5000 未起则自动启动，跑完自动停
    .venv\\Scripts\\python.exe tests\\run_all.py --only test_acceptance.py
    .venv\\Scripts\\python.exe tests\\run_all.py --list

说明：
    - 每个脚本独立子进程运行，完整输出写入 web/docs/_work/qa/logs/<脚本>.log。
    - 运行前后各取一次数据库计数（site/source/photo/checkin/app_user/trip/trip_item），
      所有脚本自带清理，跑完计数应与跑前一致；不一致则整体判 FAIL。
    - 退出码：0 全部通过；1 有脚本失败或计数未恢复；2 环境问题（服务未启动等）。
"""
import argparse
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
PY = sys.executable
BASE = os.environ.get('REDMAP_BASE', 'http://127.0.0.1:5000').rstrip('/')
QA_DIR = Path(os.environ.get(
    'REDMAP_QA_DIR', r'C:\Users\Lenovo\Desktop\期末\web\docs\_work\qa'))
LOG_DIR = QA_DIR / 'logs'

# 运行顺序：先只读冒烟与功能，再写库的注册/后台/足迹，最后验收清单 24 条 + 第 5 轮参观计划/长卷/星图
SCRIPTS = [
    ('test_smoke_all.py', '全站冒烟（32 项）'),
    ('test_auth.py', '登录/注册/退出/权限'),
    ('test_register.py', '注册验证码与密码策略'),
    ('test_browse.py', '浏览/筛选/搜索/详情/纪念馆'),
    ('test_map.py', '地图/标记/筛选/详情链接'),
    ('test_route.py', '主题线路/护照/参观计划入口'),
    ('test_admin.py', '后台维护/引用保护/统计/照片'),
    ('test_footprint.py', '足迹/打卡/照片/删除/越权'),
    ('test_acceptance.py', '验收清单 24 条逐条核对'),
    ('test_iteration2.py', '第二轮迭代回归（11 组）'),
    ('test_trip_planner.py', '参观计划排程算法（单元/性能）'),
    ('test_trip.py', '参观计划（/plan/ 工作台/详情/分享/权限）'),
    ('test_plan_timeline.py', '参观计划时间线 HTTP 不变量（/plan/?go=1）'),
    ('test_scroll.py', '红迹长卷（/scroll/）'),
    ('test_atlas.py', '薪火星图（/atlas/）'),
]
SERVER_DEPENDENT = {'test_auth.py', 'test_footprint.py', 'test_map.py',
                    'test_plan_timeline.py'}
# 需要 5000 服务时额外传入 --with-server 的脚本（可选参数，服务不可达时自行 SKIP）
WITH_SERVER_FLAG = {'test_trip_planner.py'}


def http_ok(timeout=3):
    try:
        with urllib.request.urlopen(BASE + '/', timeout=timeout) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def start_server():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_DIR / 'server.log'
    f = open(log, 'ab')
    env = os.environ.copy()
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    f.write(('\n===== %s 启动 app.py =====\n' % datetime.now().isoformat()).encode('utf-8'))
    f.flush()
    proc = subprocess.Popen([PY, str(ROOT / 'app.py')], cwd=str(ROOT),
                            stdout=f, stderr=subprocess.STDOUT, env=env)
    for _ in range(60):
        time.sleep(0.5)
        if http_ok():
            return proc, log
        if proc.poll() is not None:
            return None, log
    return proc, log


def stop_server(proc):
    if proc is None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass


def parse_counts(out):
    """从脚本输出解析 (total, pass, fail)；解析不到则回退到逐行统计。"""
    m = re.search(r'总计：(\d+)\s*项断言，通过\s*(\d+)，失败\s*(\d+)', out)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    m = re.search(r'通过\s*(\d+)\s*项，失败\s*(\d+)\s*项，共\s*(\d+)\s*项', out)
    if m:
        p, f, total = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return total, p, f
    # 取最后一处「PASS x / FAIL y」：test_trip_planner 带 --with-server 时先输出单测行、
    # 再追加 HTTP 冒烟行，结尾才是含冒烟的总数
    ms = re.findall(r'PASS\s+(\d+)\s*/\s*FAIL\s+(\d+)', out)
    if ms:
        p, f = int(ms[-1][0]), int(ms[-1][1])
        return p + f, p, f
    m = re.search(r'失败项：\s*(\d+)\s*\n\s*总计检查\s*(\d+)\s*项', out)
    if m:
        f, total = int(m.group(1)), int(m.group(2))
        return total, total - f, f
    p = len(re.findall(r'\[PASS\]', out)) + len(re.findall(r'^\s*PASS\s', out, re.M))
    f = len(re.findall(r'\[FAIL\]', out)) + len(re.findall(r'^\s*FAIL\s', out, re.M))
    return p + f, p, f


def run_one(script, timeout=600, with_server=False):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_DIR / (script + '.log')
    t0 = time.time()
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    env['REDMAP_BASE'] = BASE
    cmd = [PY, str(TESTS / script)]
    if with_server and script in WITH_SERVER_FLAG:
        cmd.append('--with-server')
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True,
            text=True, encoding='utf-8', errors='replace', timeout=timeout, env=env)
        out, err, code = proc.stdout or '', proc.stderr or '', proc.returncode
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b'').decode('utf-8', 'replace') if isinstance(e.stdout, bytes) else (e.stdout or '')
        err = (e.stderr or b'').decode('utf-8', 'replace') if isinstance(e.stderr, bytes) else (e.stderr or '')
        code = -9
    except Exception as e:  # noqa: BLE001
        out, err, code = '', '启动脚本失败：%r' % (e,), -1
    dur = time.time() - t0
    full = out + (('\n--- stderr ---\n' + err) if err.strip() else '')
    try:
        log.write_text(full, encoding='utf-8')
    except OSError:
        pass
    total, passed, failed = parse_counts(out)
    ok = (code == 0 and failed == 0)
    return dict(script=script, code=code, total=total, passed=passed,
                failed=failed, dur=dur, ok=ok, out=out, err=err, log=log)


def db_snapshot():
    try:
        sys.path.insert(0, str(ROOT))
        from app import create_app
        from extensions import db
        from models import AppUser, Checkin, Photo, Site, Source
        tables = [Site, Source, Photo, Checkin, AppUser]
        try:
            from models import Trip, TripItem
            tables += [Trip, TripItem]
        except Exception:  # noqa: BLE001  trip 表尚未迁移时跳过
            pass
        app = create_app()
        with app.app_context():
            return {m.__tablename__: db.session.query(m).count() for m in tables}
    except Exception as e:  # noqa: BLE001
        print('  [WARN] 读取数据库计数失败：%r' % (e,))
        return None


def main():
    ap = argparse.ArgumentParser(description='保定红色足迹地图 · 统一测试入口')
    ap.add_argument('--start-server', action='store_true',
                    help='5000 未运行时自动启动 app.py，跑完自动停（已在运行则不动它）')
    ap.add_argument('--only', default='', help='只跑指定脚本（逗号分隔文件名）')
    ap.add_argument('--list', action='store_true', help='列出全部脚本后退出')
    args = ap.parse_args()

    if args.list:
        for s, desc in SCRIPTS:
            print('%-22s %s' % (s, desc))
        return 0

    selected = SCRIPTS
    if args.only:
        wanted = {x.strip() for x in args.only.split(',') if x.strip()}
        selected = [(s, d) for s, d in SCRIPTS if s in wanted]
        if not selected:
            print('未找到脚本：%s' % args.only)
            return 2

    print('=' * 78)
    print('保定红色足迹地图 · 统一测试入口  %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    print('项目：%s' % ROOT)
    print('解释器：%s' % PY)
    print('站点：%s' % BASE)
    print('日志目录：%s' % LOG_DIR)
    print('=' * 78)

    server_proc = None
    server_log = None
    need_server = any(s in SERVER_DEPENDENT for s, _ in selected)
    up = http_ok()
    if up:
        print('站点探测：已在运行（%s 200）' % BASE)
    elif need_server and args.start_server:
        print('站点探测：未运行，按 --start-server 启动 app.py ...')
        server_proc, server_log = start_server()
        if http_ok():
            print('站点探测：启动成功（%s 200），日志 %s' % (BASE, server_log))
        else:
            print('站点探测：启动失败，请查看 %s' % server_log)
            stop_server(server_proc)
            return 2
    elif need_server:
        print('站点探测：未运行。请先启动 app.py，或加 --start-server 自动起停。')
        return 2
    else:
        print('站点探测：未运行（所选脚本不依赖 5000 服务，继续）')

    before = db_snapshot()
    if before:
        print('跑前数据库计数：' + ' / '.join('%s=%d' % (k, v) for k, v in before.items()))
    print('-' * 78)

    results = []
    t_all = time.time()
    try:
        for script, desc in selected:
            print('>>> %-22s %s' % (script, desc), flush=True)
            res = run_one(script, with_server=(up or server_proc is not None))
            results.append(res)
            tag = 'PASS' if res['ok'] else 'FAIL'
            print('    %s  exit=%s  断言 %d 项（PASS %d / FAIL %d）  %.1fs'
                  % (tag, res['code'], res['total'], res['passed'], res['failed'], res['dur']))
            if not res['ok']:
                tail = [ln for ln in (res['out'] + '\n' + res['err']).splitlines() if ln.strip()][-14:]
                for ln in tail:
                    print('      | ' + ln)
                if res['err'].strip() and not res['out'].strip():
                    print('      | stderr: ' + res['err'].strip()[:400])
            print('    日志：%s' % res['log'], flush=True)
    finally:
        if server_proc is not None:
            stop_server(server_proc)
            print('已停止由本脚本启动的 5000 服务。')

    after = db_snapshot()
    db_same = True
    if before and after:
        db_same = before == after
        if db_same:
            print('跑后数据库计数：' + ' / '.join('%s=%d' % (k, v) for k, v in after.items())
                  + '（与跑前一致）')
        else:
            diff = {k: (before.get(k), after.get(k)) for k in before if before.get(k) != after.get(k)}
            print('跑后数据库计数：与跑前不一致 -> %s' % diff)

    print('-' * 78)
    print('汇总：')
    print('  %-22s %-6s %-8s %-10s %s' % ('脚本', '结果', '断言', '耗时', '说明'))
    for res, (_s, desc) in zip(results, selected):
        print('  %-22s %-6s %-8s %-10s %s' % (
            res['script'], 'PASS' if res['ok'] else 'FAIL',
            '%d/%d' % (res['passed'], res['total']),
            '%.1fs' % res['dur'], desc))
    n_ok = sum(1 for r in results if r['ok'])
    total_asserts = sum(r['total'] for r in results)
    total_pass = sum(r['passed'] for r in results)
    total_fail = sum(r['failed'] for r in results)
    print('-' * 78)
    print('脚本：%d/%d 通过；断言：%d 项，PASS %d / FAIL %d；总耗时 %.1fs'
          % (n_ok, len(results), total_asserts, total_pass, total_fail, time.time() - t_all))
    if not db_same:
        print('数据库计数：未恢复跑前基线（FAIL）')
    all_ok = (n_ok == len(results)) and db_same
    print('结果：%s' % ('PASS' if all_ok else 'FAIL'))
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
