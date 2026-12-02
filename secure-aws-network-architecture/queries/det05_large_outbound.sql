-- DET-05  Large outbound transfers from the app tier to addresses outside our networks.
-- Normal traffic is small package updates. More than 100 MB to one address deserves a look.
SELECT srcaddr,
       dstaddr,
       dstport,
       SUM(bytes) / 1048576.0 AS megabytes,
       COUNT(*)               AS flows
FROM flow_logs
WHERE dt = '2026/11/24'
  AND action = 'ACCEPT'
  AND (srcaddr LIKE '10.0.10.%' OR srcaddr LIKE '10.0.11.%')
  AND dstaddr NOT LIKE '10.%'
  AND dstaddr NOT LIKE '172.16.%'
GROUP BY srcaddr, dstaddr, dstport
HAVING SUM(bytes) > 104857600
ORDER BY megabytes DESC;
