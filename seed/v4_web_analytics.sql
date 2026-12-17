-- MIRROR of report-hub/seed/v4_web_analytics.sql — the bootstrap applies THIS copy
-- because Thor's report-hub git clone has broken GitHub HTTPS auth (the harness repo pulls fine).
-- Keep in sync with the report-hub repo copy (canonical home).
-- ==========================================================
-- v4 web-analytics dashboards seed (report-hub)
--
-- Seeds one dashboard into the `reports` database:
--   * `web-analytics` — "Web Analytics — Site Detail": what people are
--     actually doing on the tracked sites (choukalos.com,
--     invest.choukalos.com, bluebovinegroup.com).
--     Site-level KPIs + daily trend come from hub.ds_plausible (the daily
--     aggregates exported by homelab/scripts/plausible-export.sh);
--     top paths / files / posts come from hub.ds_plausible_pages (the
--     per-page detail exported by homelab/scripts/plausible-pages-export.sh).
--
-- DEPENDENCY: hub.ds_plausible_pages is created by data-hub on FIRST ingest
-- of a plausible-pages-*.csv file. Apply this seed AFTER the first pages
-- export has been ingested (the bootstrap script does the ordering), or the
-- pages cards will error until data lands.
--
-- IDEMPOTENT: delete-then-insert per dashboard slug; safe to re-run.
-- Apply manually as dh_reports (NOT via the migration runner):
--   mysql -h thor.local -u dh_reports -p reports < seed/v4_web_analytics.sql
--
-- Conventions (same as v3_datahub.sql):
--   * Card queries run on the finance connection; hub tables are referenced
--     fully qualified (dh_reports has SELECT on hub.*).
--   * Orphaned site rows show domain='unknown' — filtered out everywhere.
--   * 90-day window matches the exporters' DAYS default.
-- ==========================================================

-- 1) previous seed state (cards cascade from dashboards)
DELETE FROM cards WHERE dashboard_id IN (SELECT id FROM dashboards WHERE slug = 'web-analytics');
DELETE FROM dashboards WHERE slug = 'web-analytics';
DELETE FROM queries WHERE name IN ('wa_daily_by_site', 'wa_per_site_90d', 'wa_top_paths', 'wa_top_files', 'wa_top_posts');

-- 2) saved queries

INSERT INTO queries (name, sql_text, params, description) VALUES ('wa_daily_by_site', 'SELECT DATE_FORMAT(date, ''%Y-%m-%d'') day,
       domain,
       pageviews
FROM hub.ds_plausible
WHERE domain <> ''unknown''
  AND date >= CURDATE() - INTERVAL 90 DAY
ORDER BY day, domain', NULL, 'Daily pageviews per site, trailing 90 days (hub.ds_plausible)');

INSERT INTO queries (name, sql_text, params, description) VALUES ('wa_per_site_90d', 'SELECT domain,
       SUM(pageviews) pageviews,
       SUM(unique_visitors) unique_visitors,
       SUM(custom_events) custom_events,
       COUNT(DISTINCT date) days
FROM hub.ds_plausible
WHERE domain <> ''unknown''
  AND date >= CURDATE() - INTERVAL 90 DAY
GROUP BY domain
ORDER BY pageviews DESC', NULL, 'Per-site 90-day totals (hub.ds_plausible)');

INSERT INTO queries (name, sql_text, params, description) VALUES ('wa_top_paths', 'SELECT domain,
       path,
       SUM(pageviews) pageviews,
       SUM(visitors) visitors
FROM hub.ds_plausible_pages
WHERE domain <> ''unknown''
  AND path <> ''__other__''
  AND date >= CURDATE() - INTERVAL 90 DAY
GROUP BY domain, path
ORDER BY pageviews DESC
LIMIT 25', NULL, 'Top 25 paths across all sites, trailing 90 days (hub.ds_plausible_pages)');

INSERT INTO queries (name, sql_text, params, description) VALUES ('wa_top_files', 'SELECT domain,
       path,
       SUM(pageviews) pageviews,
       SUM(visitors) visitors
FROM hub.ds_plausible_pages
WHERE domain <> ''unknown''
  AND lower(path) LIKE ''/files/%''
  AND date >= CURDATE() - INTERVAL 90 DAY
GROUP BY domain, path
ORDER BY pageviews DESC
LIMIT 25', NULL, 'Top 25 published files (/files/...), trailing 90 days (hub.ds_plausible_pages)');

INSERT INTO queries (name, sql_text, params, description) VALUES ('wa_top_posts', 'SELECT domain,
       path,
       SUM(pageviews) pageviews,
       SUM(visitors) visitors
FROM hub.ds_plausible_pages
WHERE domain <> ''unknown''
  AND (lower(path) LIKE ''/blog/%'' OR lower(path) LIKE ''/posts/%''
       OR lower(path) LIKE ''/articles/%'' OR lower(path) LIKE ''/writing/%'')
  AND date >= CURDATE() - INTERVAL 90 DAY
GROUP BY domain, path
ORDER BY pageviews DESC
LIMIT 25', NULL, 'Top 25 posts/articles, trailing 90 days (hub.ds_plausible_pages)');

-- 3) web-analytics dashboard + cards

INSERT INTO dashboards (slug, title, description, layout, section, sort_order, is_active) VALUES ('web-analytics', 'Web Analytics — Site Detail', 'What people are doing on the tracked sites: KPIs, daily trend, and top paths/files/posts. Data: hub.ds_plausible + hub.ds_plausible_pages (nightly Plausible ClickHouse exports).', NULL, 'analytics', 10, 1);

INSERT INTO cards (dashboard_id, position, type, title, query_id, config)
VALUES
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 1, 'label', 'Pageviews (90d)', NULL, '{"level": 2, "value_query": "SELECT COALESCE(SUM(pageviews), 0)\\nFROM hub.ds_plausible\\nWHERE domain <> ''unknown''\\n  AND date >= CURDATE() - INTERVAL 90 DAY", "format": "number"}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 2, 'label', 'Unique visitors (90d)', NULL, '{"level": 2, "value_query": "SELECT COALESCE(SUM(unique_visitors), 0)\\nFROM hub.ds_plausible\\nWHERE domain <> ''unknown''\\n  AND date >= CURDATE() - INTERVAL 90 DAY", "format": "number"}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 3, 'label', 'Sites tracked', NULL, '{"level": 2, "value_query": "SELECT COUNT(DISTINCT domain)\\nFROM hub.ds_plausible\\nWHERE domain <> ''unknown''", "format": "number"}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 4, 'label', 'Data through', NULL, '{"level": 2, "value_query": "SELECT CAST(MAX(date) AS CHAR)\\nFROM hub.ds_plausible", "format": "text"}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 5, 'chart', 'Daily pageviews by site (90d)', (SELECT id FROM queries WHERE name = 'wa_daily_by_site'), '{"data_query": "SELECT DATE_FORMAT(date, ''%Y-%m-%d'') day,\\n       domain,\\n       pageviews\\nFROM hub.ds_plausible\\nWHERE domain <> ''unknown''\\n  AND date >= CURDATE() - INTERVAL 90 DAY\\nORDER BY day, domain", "data_map": {"x": "day", "value": "pageviews", "series": "domain"}, "option": {"tooltip": {"trigger": "axis"}, "legend": {"top": 0}, "grid": {"left": 50, "right": 20, "top": 40, "bottom": 55}, "xAxis": {"type": "category", "axisLabel": {"rotate": 45}}, "yAxis": {"type": "value", "axisLabel": {"formatter": "${value}"}}, "series": []}}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 6, 'table', 'Per-site 90-day totals', (SELECT id FROM queries WHERE name = 'wa_per_site_90d'), '{"formats": {"pageviews": "number", "unique_visitors": "number", "custom_events": "number"}, "page_size": 25}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 7, 'table', 'Top paths (all sites)', (SELECT id FROM queries WHERE name = 'wa_top_paths'), '{"formats": {"pageviews": "number", "visitors": "number"}, "page_size": 25}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 8, 'table', 'Top files (/files/...)', (SELECT id FROM queries WHERE name = 'wa_top_files'), '{"formats": {"pageviews": "number", "visitors": "number"}, "page_size": 25}'),
  ((SELECT id FROM dashboards WHERE slug = 'web-analytics'), 9, 'table', 'Top posts/articles', (SELECT id FROM queries WHERE name = 'wa_top_posts'), '{"formats": {"pageviews": "number", "visitors": "number"}, "page_size": 25}');