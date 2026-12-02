-- DuckDB fallback (free, runs on a laptop). Builds a flow_logs view with the same column
-- names as the Athena table, so the det*.sql files run unchanged.
-- Expects the downloaded files under ./flow-logs/ (see queries/README.md).
CREATE OR REPLACE VIEW flow_logs AS
SELECT "version",
       "account-id"   AS account_id,
       "interface-id" AS interface_id,
       srcaddr,
       dstaddr,
       TRY_CAST(srcport AS INTEGER)  AS srcport,
       TRY_CAST(dstport AS INTEGER)  AS dstport,
       TRY_CAST(protocol AS BIGINT)  AS protocol,
       TRY_CAST(packets AS BIGINT)   AS packets,
       TRY_CAST(bytes AS BIGINT)     AS bytes,
       TRY_CAST("start" AS BIGINT)   AS "start",
       TRY_CAST("end" AS BIGINT)     AS "end",
       action,
       "log-status"   AS log_status,
       strftime(to_timestamp(TRY_CAST("start" AS BIGINT)), '%Y/%m/%d') AS dt
FROM read_csv('flow-logs/**/*.log.gz', delim = ' ', header = true, all_varchar = true);
