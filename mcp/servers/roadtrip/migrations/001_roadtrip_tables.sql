-- 001_roadtrip_tables.sql — Phase 0 migration (chuck decision 2026-12-06:
-- existing `homelab` DB, user `ai`, checked-in SQL, no migration framework).
-- Apply: see README.md. Idempotent (CREATE TABLE IF NOT EXISTS).
-- Backups: the `homelab` schema is already dumped by
-- scripts/backup-hosts/thor.json (mysql/homelab) — nothing to add.

CREATE TABLE IF NOT EXISTS roadtrip_route_cache (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    cache_key       CHAR(64)     NOT NULL,             -- sha256(user|origin|destination|waypoints|vehicle)
    user_key_alias  VARCHAR(64)  NOT NULL,             -- LiteLLM key alias of the planner (attribution)
    origin          VARCHAR(255) NOT NULL,
    destination     VARCHAR(255) NOT NULL,
    waypoints       JSON         NULL,
    vehicle         VARCHAR(64)  NULL,
    response        JSON         NOT NULL,             -- full Directions/Matrix response payload
    polyline        MEDIUMTEXT   NULL,                 -- encoded polyline (phase 1)
    created_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    accessed_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
                                   ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_route_cache_key (cache_key),
    KEY idx_route_cache_user (user_key_alias)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS roadtrip_usage (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_key_alias  VARCHAR(64)   NOT NULL,            -- LiteLLM key alias (never the raw key)
    tool            VARCHAR(64)   NOT NULL,            -- get_route / search_hotels / ...
    google_api      VARCHAR(64)   NOT NULL,            -- directions / distance_matrix / places / static_maps
    est_cost_usd    DECIMAL(10,6) NOT NULL DEFAULT 0,  -- from the config rate card
    cache_hit       TINYINT(1)    NOT NULL DEFAULT 0,  -- 1 = served from cache ($0)
    created_at      TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_usage_created (created_at),
    KEY idx_usage_user (user_key_alias),
    KEY idx_usage_api (google_api)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;