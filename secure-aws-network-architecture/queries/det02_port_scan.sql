-- DET-02  Port scan pattern.
-- One source that tried 25 or more different ports on one target within the day.
SELECT srcaddr,
       dstaddr,
       COUNT(DISTINCT dstport) AS ports_tried,
       MIN(dstport)            AS lowest_port,
       MAX(dstport)            AS highest_port,
       MIN("start")            AS first_seen_epoch,
       MAX("end")              AS last_seen_epoch
FROM flow_logs
WHERE dt = '2026/11/24'
  AND action = 'REJECT'
GROUP BY srcaddr, dstaddr
HAVING COUNT(DISTINCT dstport) >= 25
ORDER BY ports_tried DESC;
