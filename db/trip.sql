-- 参观计划（行程规划）建表脚本：trip / trip_item。
-- 用法：mysql -u root -p --default-character-set=utf8mb4 red_memory < db/trip.sql
-- 与 db/extra.sql 末尾第 6 节内容一致；线上库已执行过，重复执行安全（IF NOT EXISTS）。
USE red_memory;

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
