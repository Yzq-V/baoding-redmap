# 保定红色足迹地图 · Baoding Redmap

> 保定地区革命文物、纪念馆与国家级名录的红色文旅地图 Web 应用（Flask 课程小组项目）

## 功能

| 模块 | 说明 |
|---|---|
| 认证 `auth/` | 注册 / 登录 / 图形验证码，scrypt 密码哈希 |
| 地图 `map/` | Leaflet + MarkerCluster 地图打点与聚合 |
| 浏览 `browse/` | 按类别、关键词浏览革命文物与纪念馆 |
| 足迹 `footprint/` | 打卡足迹与个人统计 |
| 行程 `trip/` | 行程规划（`planner.py` / `service.py`） |
| 线路 `route/` | 红色主题线路（`lines.py`） |
| 图集 `atlas/` | 图片图集展示 |
| 卷轴 `scroll/` | 滚动叙事时间线（scrollama） |
| 后台 `admin/` | 数据与用户管理 |

## 技术栈

- 后端：Python + Flask 3.1 + Flask-SQLAlchemy + PyMySQL
- 前端：Jinja2 模板 + 原生 CSS/JS + Leaflet + MarkerCluster + scrollama
- 数据库：MySQL 8（库名 `red_memory`）

## 目录结构

```
app.py / config.py / extensions.py   应用入口与配置
admin/ atlas/ auth/ browse/ footprint/ map/ route/ scroll/ trip/   蓝图模块
models/                              数据模型（site、museum、designation、photo、trip…）
common/                              分页、安全校验、上传、搜索等公共工具
db/                                  建库/导入/演示数据脚本（init.sql、extra.sql 等）
static/ templates/                   静态资源与页面模板
tests/                               14 个测试脚本 + run_all.py
```

## 快速开始

```bash
pip install -r requirements.txt

# 1) 导入教师提供的四张表，再导入本组新增表与演示数据
mysql -u root -p --default-character-set=utf8mb4 < db/init.sql
mysql -u root -p --default-character-set=utf8mb4 red_memory < db/extra.sql

# 2) 通过环境变量配置（默认值仅为占位符）
set REDMAP_DATABASE_URI=mysql+pymysql://root:<密码>@localhost:3306/red_memory?charset=utf8mb4
set REDMAP_SECRET_KEY=<随机会话密钥>

python app.py   # http://127.0.0.1:5000
```

> 演示账号（仅用于本地演示）：管理员 `admin / admin123`，普通用户 `testuser / test123`，部署后请自行修改。

## 测试

```bash
python tests/run_all.py
```

## 说明

- 数据库密码、会话密钥均已改为环境变量读取（`config.py`），仓库内不含任何真实凭据。
- `packed/`、`数据库导出.sql`、虚拟环境等未纳入版本管理。
