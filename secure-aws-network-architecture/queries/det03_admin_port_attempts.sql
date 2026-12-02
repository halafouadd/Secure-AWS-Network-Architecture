-- DET-03  Attempts on admin and database ports (SSH 22, RDP 3389, MySQL 3306).
-- We use SSM instead of SSH, so every accepted flow on 22 or 3389 is a finding.
SELECT dstport,
       action,
       srcaddr,
       dstaddr,
       COUNT(*) AS flows
FROM flow_logs
WHERE dt = '2026/11/24'
  AND protocol = 6
  AND dstport IN (22, 3389, 3306)
  AND NOT (dstport = 3306 AND srcaddr LIKE '10.0.1_.%' AND action = 'ACCEPT')   -- normal app to database traffic
GROUP BY dstport, action, srcaddr, dstaddr
ORDER BY flows DESC
LIMIT 50;
