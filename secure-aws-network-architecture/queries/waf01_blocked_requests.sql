-- WAF-01  What did the WAF block, and for whom? (Athena only, uses the waf_logs table.)
SELECT terminatingruleid       AS rule,
       httprequest.clientip    AS client_ip,
       httprequest.httpmethod  AS method,
       httprequest.uri         AS uri,
       COUNT(*)                AS blocked_requests,
       from_unixtime(MAX("timestamp") / 1000) AS last_seen_utc
FROM waf_logs
WHERE action = 'BLOCK'
GROUP BY terminatingruleid, httprequest.clientip, httprequest.httpmethod, httprequest.uri
ORDER BY blocked_requests DESC
LIMIT 50;
