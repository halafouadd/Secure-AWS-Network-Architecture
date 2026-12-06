# Log queries

Six detection queries over the VPC Flow Logs and one over the WAF logs. They are plain SQL and run in two places:

| Where | How |
|---|---|
| Amazon Athena | Workgroup `depi-p2`, database `depi_p2_logs` (both created by the monitoring stack). Paste a query and change the date. |
| DuckDB on a laptop (free fallback) | Download the log files, run `duckdb < queries/duckdb_setup.sql`, then run the same queries. |

Every query filters on `dt` (the log date as `yyyy/MM/dd`), so Athena reads only one day of files.

| File | Detection | Looks for | Severity | MITRE ATT&CK |
|---|---|---|---|---|
| det01_top_rejected_sources.sql | DET-01 | Sources with the most rejected connections | Low | T1595 Active Scanning |
| det02_port_scan.sql | DET-02 | One source trying many different ports | High | T1046 Network Service Discovery |
| det03_admin_port_attempts.sql | DET-03 | Attempts on SSH, RDP and database ports | Medium | T1110 Brute Force, T1021 Remote Services |
| det04_rejected_from_app_tier.sql | DET-04 | App hosts sending traffic the firewall rejects | High | T1046, T1570 Lateral Tool Transfer |
| det05_large_outbound.sql | DET-05 | Unusual amounts of data leaving the app tier | High | T1048 Exfiltration Over Alternative Protocol |
| det06_database_access_outside_app.sql | DET-06 | Anything other than the app hosts touching the database | High | T1213 Data from Information Repositories |
| waf01_blocked_requests.sql | WAF-01 | Which rules blocked which clients | Info | T1190 Exploit Public-Facing Application |

`waf_logs_table.sql` creates the Athena table for the WAF logs (run it once after the edge stack is deployed).

## Download the logs for DuckDB

```bash
aws s3 sync s3://depi-p2-logs-<account-id>/flow-logs/ ./flow-logs/
duckdb logs.duckdb < queries/duckdb_setup.sql
duckdb logs.duckdb < queries/det02_port_scan.sql
```
