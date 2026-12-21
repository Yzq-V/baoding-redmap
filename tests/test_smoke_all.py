# -*- coding: utf-8 -*-
"""全站冒烟：游客 / 普通用户 / 管理员三种身份逐页检查状态码与关键内容。

第 5 轮：页面清单移除 /quiz/，新增 /plan/、/scroll/、/atlas/；旧 /map/plan 改由 test_route/test_trip 验证 302。
"""
import sys

sys.path.insert(0, r"D:\redmap")
from app import create_app  # noqa: E402

app = create_app()
app.config["WTF_CSRF_ENABLED"] = False

PUBLIC = [
    ("/", "保定红色足迹"),
    ("/browse/", "革命文物"),
    ("/browse/?county=%E9%98%9C%E5%B9%B3%E5%8E%BF", "阜平"),
    ("/browse/site/10", "冉庄"),
    ("/browse/site/20", "魏家峪"),
    ("/browse/site/51", "暂无公开权威简介"),
    ("/browse/museum/1", "设施"),
    ("/map/", "地图"),
    ("/map/markers", '"code"'),
    ("/plan/", "参观计划"),
    ("/scroll/", "红迹长卷"),
    ("/atlas/", "薪火星图"),
    ("/route/", "主题线路"),
    ("/route/jinchaji", "晋察冀"),
    ("/route/bethune", "白求恩"),
    ("/route/passport", "护照"),
    ("/route/timeline", "时间线"),
    ("/auth/login", "登录"),
    ("/auth/register", "注册"),
]

USER_PAGES = [("/footprint/", "足迹"), ("/footprint/checkin", "打卡"),
              ("/plan/trips", "我的行程")]
ADMIN_PAGES = [
    ("/admin/", "统计"),
    ("/admin/api/stats", '"county"'),
    ("/admin/sites/", "文物"),
    ("/admin/museums/", "纪念馆"),
    ("/admin/designations/", "名录"),
    ("/admin/sources/", "出处"),
    ("/admin/photos", "照片"),
    ("/admin/sites/new", "新增"),
]

fails = []


def check(c, url, kw, who):
    r = c.get(url, follow_redirects=False)
    ok = r.status_code in (200, 302, 308)
    body = r.get_data(as_text=True)
    if r.status_code == 200 and kw and kw not in body:
        ok = False
    if not ok:
        fails.append((who, url, r.status_code, kw))
    return r.status_code


with app.test_client() as c:
    for u, k in PUBLIC:
        check(c, u, k, "游客")

    # 登录普通用户
    c.post("/auth/login", data={"username": "testuser", "password": "test123"})
    for u, k in USER_PAGES:
        check(c, u, k, "用户")

    # 未登录访问受保护页应 302
    with app.test_client() as c2:
        for u in ("/footprint/", "/footprint/checkin", "/admin/"):
            r = c2.get(u, follow_redirects=False)
            if r.status_code != 302:
                fails.append(("游客", u, r.status_code, "应 302"))

with app.test_client() as c:
    c.post("/auth/login", data={"username": "admin", "password": "admin123"})
    for u, k in ADMIN_PAGES:
        check(c, u, k, "管理员")
    for u, k in USER_PAGES:
        check(c, u, k, "管理员")

print("失败项：", len(fails))
for f in fails:
    print("  ", f)
print("总计检查", len(PUBLIC) + 2 * len(USER_PAGES) + len(ADMIN_PAGES) + 3, "项")
sys.exit(1 if fails else 0)
