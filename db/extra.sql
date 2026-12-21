-- 本组新加的表、字段和演示数据写在这里（建表、ALTER、INSERT）。
-- 用法：先导入老师的 init.sql，再导入这个文件：
--   mysql -u root -p --default-character-set=utf8mb4 red_memory < db/extra.sql
-- 教师提供的四张表（source、site、museum、designation）的已有字段不要改。
USE red_memory;

-- ============================================================
-- 1. 用户表（注册 / 登录 / 管理员）
-- ============================================================
CREATE TABLE IF NOT EXISTS app_user (
  id            INT AUTO_INCREMENT PRIMARY KEY,
  username      VARCHAR(50)  NOT NULL UNIQUE COMMENT '登录名',
  password_hash VARCHAR(255) NOT NULL COMMENT 'werkzeug 哈希，绝不存明文',
  role          VARCHAR(20)  NOT NULL DEFAULT 'user' COMMENT 'user | admin',
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='本站用户';

-- ============================================================
-- 2. 坐标表（老师给的数据没有坐标，由高德 POI 采集补上）
-- ============================================================
CREATE TABLE IF NOT EXISTS site_coord (
  id          INT AUTO_INCREMENT PRIMARY KEY,
  site_id     INT           NOT NULL UNIQUE,
  lat         DECIMAL(10,6) NOT NULL COMMENT 'GCJ-02 纬度',
  lng         DECIMAL(10,6) NOT NULL COMMENT 'GCJ-02 经度',
  map_source  VARCHAR(30)   NOT NULL DEFAULT '高德地图',
  match_level VARCHAR(20)   NULL COMMENT 'exact/fuzzy/geocode/manual',
  poi_name    VARCHAR(100)  NULL COMMENT '高德返回的 POI 名称（与名录名称可能不同）',
  poi_address VARCHAR(200)  NULL COMMENT '高德返回的 POI 地址',
  note        VARCHAR(255)  NULL COMMENT '采集备注：区县级/建议复核等',
  created_at  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_coord_site FOREIGN KEY (site_id) REFERENCES site(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='文物坐标';

-- ============================================================
-- 3. 照片表（参观照片 + 补拍照片，出处必填）
-- ============================================================
CREATE TABLE IF NOT EXISTS photo (
  id         INT AUTO_INCREMENT PRIMARY KEY,
  site_id    INT          NOT NULL,
  user_id    INT          NOT NULL,
  file_path  VARCHAR(255) NOT NULL COMMENT 'static/uploads/ 下的相对路径',
  caption    VARCHAR(200) NULL,
  source_id  INT          NOT NULL COMMENT '出处必填（验收第 8 条）',
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_photo_site (site_id),
  CONSTRAINT fk_photo_site FOREIGN KEY (site_id)   REFERENCES site(id),
  CONSTRAINT fk_photo_user FOREIGN KEY (user_id)   REFERENCES app_user(id),
  CONSTRAINT fk_photo_src  FOREIGN KEY (source_id) REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户上传照片';

-- ============================================================
-- 4. 打卡表（我的足迹）
-- ============================================================
CREATE TABLE IF NOT EXISTS checkin (
  id         INT AUTO_INCREMENT PRIMARY KEY,
  user_id    INT  NOT NULL,
  site_id    INT  NOT NULL,
  visit_date DATE NOT NULL COMMENT '参观日期，不能晚于今天',
  note       TEXT NULL COMMENT '参观感想',
  photo_id   INT  NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_ck_user_date (user_id, visit_date),
  CONSTRAINT fk_ck_user  FOREIGN KEY (user_id)  REFERENCES app_user(id),
  CONSTRAINT fk_ck_site  FOREIGN KEY (site_id)  REFERENCES site(id),
  CONSTRAINT fk_ck_photo FOREIGN KEY (photo_id) REFERENCES photo(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='打卡记录';

-- ============================================================
-- 5. 初始管理员账号（用户名 admin / 密码 admin123，登录后请自行改）
--    password_hash 由 scripts/init_admin.py 生成后填入，避免在这里写死哈希
-- ============================================================
-- INSERT INTO app_user (username, password_hash, role)
-- VALUES ('admin', '<由 scripts/init_admin.py 生成>', 'admin')
-- ON DUPLICATE KEY UPDATE username = username;

-- ============================================================
-- 6. 参观计划（行程规划）：trip / trip_item（与 db/trip.sql 一致）
-- ============================================================
CREATE TABLE IF NOT EXISTS trip (
  trip_id        INT           NOT NULL AUTO_INCREMENT,
  user_id        INT           NOT NULL,
  title          VARCHAR(100)  NOT NULL DEFAULT '我的参观计划',
  origin_key     VARCHAR(20)   NOT NULL DEFAULT 'gov',
  origin_name    VARCHAR(50)   NOT NULL DEFAULT '保定市人民政府',
  days           TINYINT       NOT NULL DEFAULT 1,
  start_time     VARCHAR(5)    NOT NULL DEFAULT '09:00',
  end_time       VARCHAR(5)    NOT NULL DEFAULT '18:00',
  pace           ENUM('relaxed','normal','packed') NOT NULL DEFAULT 'normal',
  mode           ENUM('driving','walking')        NOT NULL DEFAULT 'driving',
  scope          ENUM('global','candidate')       NOT NULL DEFAULT 'global',
  only_national  TINYINT(1)    NOT NULL DEFAULT 0,
  prefer_intro   TINYINT(1)    NOT NULL DEFAULT 0,
  plan_json      LONGTEXT      NULL,
  share_token    VARCHAR(32)   DEFAULT NULL,
  created_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (trip_id),
  KEY idx_trip_user (user_id),
  UNIQUE KEY uk_trip_share (share_token),
  CONSTRAINT fk_trip_user FOREIGN KEY (user_id) REFERENCES app_user (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='参观计划行程';

CREATE TABLE IF NOT EXISTS trip_item (
  item_id    INT       NOT NULL AUTO_INCREMENT,
  trip_id    INT       NOT NULL,
  site_id    INT       NOT NULL,
  status     ENUM('candidate','scheduled','removed') NOT NULL DEFAULT 'candidate',
  sort_order INT       NOT NULL DEFAULT 0,
  created_at DATETIME  NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (item_id),
  UNIQUE KEY uk_trip_site (trip_id, site_id),
  KEY idx_item_trip (trip_id),
  KEY idx_item_site (site_id),
  CONSTRAINT fk_item_trip FOREIGN KEY (trip_id) REFERENCES trip (trip_id) ON DELETE CASCADE,
  CONSTRAINT fk_item_site FOREIGN KEY (site_id) REFERENCES site (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='参观计划候选/排程项';
