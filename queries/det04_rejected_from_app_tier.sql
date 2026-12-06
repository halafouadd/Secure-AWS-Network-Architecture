-- DET-04  Rejected traffic that STARTS in the app tier (10.0.10.0/24 and 10.0.11.0/24).
-- The app hosts may only talk to the database, to 80/443 and to the office. Anything else
-- is rejected by their security group and is a strong sign of a compromised host.
-- This is the same signal as the CloudWatch alarm depi-p2-RejectedFromAppTier.
SELECT srcaddr,
       interface_id,
       COUNT(*)                AS rejected_flows,
       COUNT(DISTINCT dstaddr) AS targets,
       COUNT(DISTINCT dstport) AS ports
FROM flow_logs
WHERE dt = '2026/11/24'
  AND action = 'REJECT'
  AND (srcaddr LIKE '10.0.10.%' OR srcaddr LIKE '10.0.11.%')
GROUP BY srcaddr, interface_id
ORDER BY rejected_flows DESC;
