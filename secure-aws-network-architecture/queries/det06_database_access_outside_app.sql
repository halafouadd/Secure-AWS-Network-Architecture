-- DET-06  Database tier contacted by anything other than the app hosts.
-- Only 10.0.10.x and 10.0.11.x may reach 10.0.20.x and 10.0.21.x, and only on 3306.
SELECT srcaddr,
       dstaddr,
       dstport,
       action,
       COUNT(*) AS flows
FROM flow_logs
WHERE dt = '2026/11/24'
  AND (dstaddr LIKE '10.0.20.%' OR dstaddr LIKE '10.0.21.%')
  AND NOT ((srcaddr LIKE '10.0.10.%' OR srcaddr LIKE '10.0.11.%') AND dstport = 3306)
  AND srcport <> 3306                                   -- ignore the database's own replies
GROUP BY srcaddr, dstaddr, dstport, action
ORDER BY flows DESC;
