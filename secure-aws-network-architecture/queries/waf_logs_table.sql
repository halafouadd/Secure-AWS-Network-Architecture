-- Athena table for the AWS WAF logs. Run once in workgroup depi-p2 after the edge stack exists.
-- Replace <account-id> with your 12 digit account number. Only the fields we query are declared.
CREATE EXTERNAL TABLE IF NOT EXISTS depi_p2_logs.waf_logs (
    `timestamp`           bigint,
    action                string,
    terminatingruleid     string,
    terminatingruletype   string,
    httprequest           struct<clientip:string, country:string, uri:string, args:string, httpmethod:string>
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES ('ignore.malformed.json' = 'true')
LOCATION 's3://aws-waf-logs-depi-p2-<account-id>/AWSLogs/<account-id>/WAFLogs/cloudfront/depi-p2-web-acl/';
