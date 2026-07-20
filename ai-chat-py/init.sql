-- 初始化建表脚本（MySQL 8.x）
-- 用法：登录 MySQL 客户端后，source 本文件，或直接复制执行。

-- 1) 建库（若不存在）
CREATE DATABASE IF NOT EXISTS `ai_chat`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE `ai_chat`;

-- 2) 会话表
CREATE TABLE IF NOT EXISTS `conversations` (
    `id`          VARCHAR(32)   NOT NULL,
    `title`       VARCHAR(255)  NOT NULL DEFAULT '新对话',
    `provider`    VARCHAR(64)   NOT NULL DEFAULT '',
    `created_at`  DATETIME(3)   NOT NULL,
    `updated_at`  DATETIME(3)   NOT NULL,
    PRIMARY KEY (`id`),
    INDEX `idx_conv_updated` (`updated_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 3) 消息表（id 自增，保序；删除单条靠主键对齐前端下标）
CREATE TABLE IF NOT EXISTS `messages` (
    `id`              BIGINT       NOT NULL AUTO_INCREMENT,
    `conversation_id` VARCHAR(32)  NOT NULL,
    `role`            VARCHAR(16)  NOT NULL,
    `content`         MEDIUMTEXT   NOT NULL,
    `model`           VARCHAR(64)  DEFAULT NULL,
    `created_at`      DATETIME(3)  NOT NULL,
    PRIMARY KEY (`id`),
    INDEX `idx_msg_conv` (`conversation_id`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4) 限流计数表（参数限流护栏：单用户每日调用量）
--    cnt 用 INSERT ... ON DUPLICATE KEY UPDATE 原子 +1
CREATE TABLE IF NOT EXISTS `rate_limits` (
    `user_key` VARCHAR(128) NOT NULL,
    `day`      DATE         NOT NULL,
    `cnt`      INT          NOT NULL DEFAULT 0,
    PRIMARY KEY (`user_key`, `day`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 5) 安全审计日志表（日志审计护栏：拦截 / 拒绝 / 脱敏全量落库，支持溯源）
CREATE TABLE IF NOT EXISTS `guardrail_logs` (
    `id`        BIGINT       NOT NULL AUTO_INCREMENT,
    `ts`        DATETIME(3)  NOT NULL,
    `user_key`  VARCHAR(128) NOT NULL,
    `stage`     VARCHAR(16)  NOT NULL COMMENT 'input / output / rate / auth',
    `action`    VARCHAR(16)  NOT NULL COMMENT 'block / redact / allow / reject',
    `category`  VARCHAR(32)  NOT NULL COMMENT 'injection / pii / sensitive / rate / permission',
    `detail`    VARCHAR(255) DEFAULT NULL,
    `snippet`   MEDIUMTEXT,
    PRIMARY KEY (`id`),
    INDEX `idx_gl_ts` (`ts`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
