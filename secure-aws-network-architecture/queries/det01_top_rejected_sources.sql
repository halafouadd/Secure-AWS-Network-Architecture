-- DET-01  Top rejected sources.
-- Who is knocking on closed doors? Internet noise is normal. A private address here is not.
SELECT srcaddr,
       COUNT(*)                AS rejected_flows,
       COUNT(DISTINCT dstport) AS distinct_ports,
       SUM(packets)            AS packets
FROM flow_logs
WHERE dt = '2026/11/24'            -- change to the day you are investigating
  AND action = 'REJECT'
GROUP BY srcaddr
ORDER BY rejected_flows DESC
LIMIT 20;
