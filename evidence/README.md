# Evidence

Screenshots, command output and test reports from the lab sessions go here, one folder per week:

```
evidence/
  week1/   VPC, subnets, security groups, ALB targets healthy, connectivity results
  week2/   tunnel status, TGW route tables, endpoint tests, hybrid test report
  week3/   CloudFront, WAF block page, waf_tests.sh output, dig failover output
  week4/   alarm email, Athena query results, incident record, snapshots
  inventory/               written by scripts/net_inventory.py
  connectivity_results.md  written by scripts/connectivity_tests.py
```

Rules: hide account IDs and public IPs you do not want to share, never store keys or `.ovpn` files here, and use UTC times in file names (for example `2026-11-24T1015Z_alarm_email.png`).
