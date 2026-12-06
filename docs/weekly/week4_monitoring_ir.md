# Week 4: Network Monitoring, Detection and Incident Response

**Owners:** Member 5 (monitoring and IR), Member 1 (containment), Member 2 (rebuild) | **Stack:** `02-monitoring.yaml`

Booklet deliverables covered here: flow log queries, detection use cases, the compromised-instance IR runbook and evidence collection notes. The final secure network report is `docs/08_Final_Secure_Network_Report.md`.

## 1. What we collect

| Source | Where it goes | Used for |
|---|---|---|
| VPC Flow Logs, all VPCs, all traffic | S3 `depi-p2-logs-<account>/flow-logs/`, 30 day expiry | Investigation with Athena or DuckDB |
| VPC Flow Logs, VPC-A, rejected traffic only | CloudWatch Logs `/depi-p2/vpc-a/flow-logs`, 1 minute aggregation | Near real time alarm |
| AWS WAF logs | S3 `aws-waf-logs-depi-p2-<account>` | Edge investigations |
| CloudTrail event history | Built in, 90 days | Who changed what (for example the security group swap) |
| ModSecurity audit log | `docker logs waf` on each app host | Host-level WAF detail |

Alarm path: Flow Logs → CloudWatch Logs → metric filter `RejectedFromAppTier` → alarm (50 or more rejected flows in 5 minutes) → SNS email to the team. The dashboard `DEPI-P2-NetOps` shows ALB requests, 5xx, p95 latency, the rejected flow metric and the alarm states.

## 2. Flow log queries

The queries are in `queries/`. In Athena use workgroup `depi-p2` and database `depi_p2_logs`. If Athena is not available, the same files run in DuckDB (`queries/README.md`).

| Query | Question it answers |
|---|---|
| det01_top_rejected_sources.sql | Who is being rejected most? |
| det02_port_scan.sql | Is one source trying many ports on one target? |
| det03_admin_port_attempts.sql | Is anyone trying SSH, RDP or MySQL? |
| det04_rejected_from_app_tier.sql | Is an app host sending traffic it should not? |
| det05_large_outbound.sql | Is a lot of data leaving the app tier? |
| det06_database_access_outside_app.sql | Is anything except the app hosts touching the database? |
| waf01_blocked_requests.sql | What did the WAF block? |

## 3. Detection use cases

| ID | Use case | Data source | Logic | Severity | Response |
|---|---|---|---|---|---|
| DET-01 | Scanning from outside | Flow Logs | Many REJECT flows from one source | Low | Expected internet noise. Review weekly |
| DET-02 | Port scan | Flow Logs | 25 or more distinct rejected ports from one source to one target | High if the source is internal | Start the runbook for the source host |
| DET-03 | Admin port attempts | Flow Logs | Any flow to 22 or 3389, or 3306 from outside the app tier | Medium. High if ACCEPT | Find and remove the rule that allowed it |
| DET-04 | App host misbehaving | Flow Logs + CloudWatch alarm | REJECT flows with a source in 10.0.10.0/24 or 10.0.11.0/24 | High | Start the runbook |
| DET-05 | Possible data exfiltration | Flow Logs | More than 100 MB from an app host to one outside address | High | Start the runbook, check the destination |
| DET-06 | Database reached from outside the app tier | Flow Logs | Destination in the DB subnets and source not an app host | High | Check sg-db and nacl-db, start the runbook if ACCEPT |
| WAF-01 | Web attack attempts | WAF logs | BLOCK actions grouped by rule and client | Info | Tune rules, block repeat offenders |

DET-04 is the one wired to the alarm. The others are run by the analyst during an investigation.

## 4. Packet capture

| Path | When | Steps |
|---|---|---|
| tcpdump on the host | Default (free) | `aws ssm start-session --target <app host>` then `sudo tcpdump -i any -nn -c 2000 -w /tmp/app.pcap 'tcp port 8080 or tcp port 3306'`. Copy the file out with `aws s3 cp /tmp/app.pcap s3://depi-p2-evidence-<account>/<incident>/evidence/` and open it in Wireshark |
| VPC Traffic Mirroring | If Week 0 shows it is allowed, one session | Steps below. The mirror target is the capture host in VPC-S (10.1.0.20), reached over the peering |

Traffic Mirroring steps:

```bash
TARGET_ENI=$(aws ec2 describe-instances --filters Name=tag:Name,Values=depi-p2-capture-host --query 'Reservations[0].Instances[0].NetworkInterfaces[0].NetworkInterfaceId' --output text)
SOURCE_ENI=$(aws ec2 describe-instances --filters Name=tag:Name,Values=depi-p2-app-1 --query 'Reservations[0].Instances[0].NetworkInterfaces[0].NetworkInterfaceId' --output text)
TARGET=$(aws ec2 create-traffic-mirror-target --network-interface-id $TARGET_ENI --query TrafficMirrorTarget.TrafficMirrorTargetId --output text)
FILTER=$(aws ec2 create-traffic-mirror-filter --query TrafficMirrorFilter.TrafficMirrorFilterId --output text)
aws ec2 create-traffic-mirror-filter-rule --traffic-mirror-filter-id $FILTER --traffic-direction ingress --rule-number 100 --rule-action accept --protocol 6 --destination-port-range FromPort=8080,ToPort=8080 --source-cidr-block 0.0.0.0/0 --destination-cidr-block 0.0.0.0/0
aws ec2 create-traffic-mirror-session --network-interface-id $SOURCE_ENI --traffic-mirror-target-id $TARGET --traffic-mirror-filter-id $FILTER --session-number 1
# on the capture host: mirrored packets arrive inside VXLAN on UDP 4789
sudo tcpdump -i any -nn udp port 4789 -c 200 -w /tmp/mirror.pcap
# delete the session, the filter and the target before the lab session ends
```

## 5. Compromised-instance IR runbook

The runbook follows NIST SP 800-61 Rev. 3 and keeps the familiar phases. All times are written in UTC.

![Incident response activity](../diagrams/act_ir.png)

### Roles

| Role | Member | Does |
|---|---|---|
| Incident lead and analyst | Member 5 | Declares the incident, runs the queries, keeps the timeline |
| Containment | Member 1 | Confirms isolation and network state |
| Recovery | Member 2 | Starts the clean replacement host |
| Scribe | Member 4 | Records every step and time in the incident notes |
| Hybrid check | Member 3 | Confirms the office path still works after recovery |

### Step 1. Detect and confirm

1. The alarm email `depi-p2-RejectedFromAppTier` arrives. Note the time (this ends the MTTD clock).
2. Open Athena and run `det04_rejected_from_app_tier.sql` and `det02_port_scan.sql` for today. They show which private IP and network interface is the source.
3. Find the instance: `aws ec2 describe-instances --filters Name=private-ip-address,Values=<ip> --query 'Reservations[].Instances[].InstanceId'`
4. Decide: true positive or not. A deployment that was just started can also cause rejects. If it is a false positive, write that down and stop here.

### Step 2. Contain and preserve

```bash
python3 scripts/ir_respond.py isolate --instance <instance-id> --incident IR-2026-001 --handler "<your name>"
```

The script does these steps in order and prints the record:

1. Saves the current security groups of the instance.
2. Takes the instance out of the load balancer target group, so users are served by the healthy host.
3. Replaces its security groups with `depi-p2-sg-isolation` (no inbound, no outbound). This ends the MTTC clock.
4. Tags the instance `Quarantine=true` with the incident ID.
5. Creates a snapshot of every EBS volume.
6. Writes `incident_record.json` and its SHA-256 hash to the evidence bucket.

Do **not** stop or terminate the instance. Stopping loses memory contents and changes the disk.

Note on existing connections: a security group change does not always cut a connection that is already open. After the script, check the Flow Logs for ACCEPT records from the instance's IP after the isolation time. If there are any, add a NACL deny rule for that IP as well.

### Step 3. Collect evidence

```bash
# export today's flow logs for the incident window and add them with a hash
aws s3 sync s3://depi-p2-logs-<account>/flow-logs/AWSLogs/<account>/vpcflowlogs/us-east-1/2026/11/24/ ./ir-flow-logs/
tar czf flow-logs-2026-11-24.tar.gz ir-flow-logs/
aws cloudtrail lookup-events --lookup-attributes AttributeKey=ResourceName,AttributeValue=<instance-id> > cloudtrail-instance.json
python3 scripts/ir_respond.py add-evidence --incident IR-2026-001 --handler "<your name>" \
    flow-logs-2026-11-24.tar.gz cloudtrail-instance.json athena-det04.csv alarm-email.png
```

### Step 4. Analyse

1. Timeline from the Flow Logs: first rejected flow, targets, ports.
2. What was the host allowed to reach before isolation? (`det05` and `det06` for the same day.)
3. If deeper analysis is needed, create a volume from the snapshot, attach it to a clean analysis instance as a second disk and mount it read-only. Never boot from it.
4. Write the root cause and the affected data in the incident notes.

### Step 5. Eradicate and recover

```bash
python3 scripts/ir_respond.py replace --instance <isolated-instance-id>
```

This starts a clean host from the same launch template in the same subnet and registers it with the load balancer. When the target group shows two healthy targets and `det04` shows no rejects from the new host, recovery is done. Terminate the isolated instance only after the analysis is finished and the team agrees.

If the root cause was a secret on the host, rotate it: delete the `/depi-p2/db/app_password` parameter, change the database user's password and redeploy.

### Step 6. Lessons learned

Hold a short review within two days. Fill the timeline table below, list what slowed us down and update this runbook and the detection thresholds.

## 6. Evidence collection notes

| Rule | How we follow it |
|---|---|
| Collect in order of volatility | Network state and security groups first, then snapshots, then logs |
| Do not change the original | The instance is isolated, not stopped. Analysis happens on a volume made from the snapshot |
| Prove integrity | Every file gets a SHA-256 hash at collection time, stored next to it in the evidence index |
| Chain of custody | The incident record lists who collected what and when. The evidence bucket has versioning, so nothing can be silently replaced |
| One clock | All times in UTC |
| Limit access | The evidence bucket is private and encrypted. Only the team can read it |
| Keep it | Evidence is downloaded to `evidence/s3-evidence/` by `teardown.sh` before the bucket is deleted |

Each evidence item is recorded like this:

| Evidence ID | Type | Location | SHA-256 | Collected at (UTC) | Collected by |
|---|---|---|---|---|---|
| E-01 | Incident record | s3://.../IR-2026-001/incident_record.json | | | |
| E-02 | EBS snapshot | snap-... | n/a (AWS managed) | | |
| E-03 | Flow log export | s3://.../evidence/flow-logs-....tar.gz | | | |
| E-04 | CloudTrail events | s3://.../evidence/cloudtrail-instance.json | | | |
| E-05 | Athena result DET-04 | s3://.../evidence/athena-det04.csv | | | |
| E-06 | Alarm email screenshot | s3://.../evidence/alarm-email.png | | | |

## 7. The exercise

```bash
python3 scripts/simulate_compromise.py     # prints T0, then app-2 scans 400 ports on the database subnet
```

The scan only targets our own database subnet and every attempt is rejected by the security group of the app host itself.

| Moment | Time (UTC) | Minutes from T0 |
|---|---|---|
| T0 Scan started | | 0 |
| T1 Alarm email received (MTTD, target under 10 minutes) | | |
| T2 Analyst confirmed the source with DET-04 | | |
| T3 Instance isolated (MTTC = T3 - T1, target under 15 minutes) | | |
| T4 Snapshots and incident record stored | | |
| T5 Evidence files added with hashes | | |
| T6 Replacement host healthy behind the ALB | | |

Evidence to save in `evidence/week4/`: the alarm email, the Athena results, the printed incident record, the snapshot list, the target group before and after and the filled timeline.
