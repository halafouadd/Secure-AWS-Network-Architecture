# Week 1: VPC Core Architecture

**Owners:** Member 1 (network) and Member 2 (application tier) | **Stacks:** `01-network-core.yaml`, `03-app.yaml`

Booklet deliverables covered here: VPC design, subnet/CIDR plan, EC2/ALB/RDS deployment, SG/NACL rules, architecture diagram and connectivity test results.

## 1. VPC design

![Architecture](../diagrams/arch.png)

VPC-A hosts the portal in three tiers across two Availability Zones. Only the load balancer accepts traffic from the internet. The app hosts and the database have no public IP addresses. Administrators reach the hosts with SSM Session Manager, so port 22 is closed everywhere.

The booklet lists a NAT Gateway. We use a NAT instance instead because a NAT Gateway is billed per hour even when idle and we work with free credits only. The NAT instance is a t3.micro with IP forwarding and one iptables MASQUERADE rule. To show the managed option, a NAT Gateway can be created by hand for one session and the default route of `depi-p2-rt-app` pointed at it.

## 2. Subnet and CIDR plan

| Network | CIDR | Purpose |
|---|---|---|
| VPC-A Production app | 10.0.0.0/16 | Portal (ALB, app hosts, database) |
| VPC-S Shared services | 10.1.0.0/16 | Capture host, peered with VPC-A only |
| VPC-B Dev spoke | 10.2.0.0/16 | Test host for segmentation tests |
| Transit VPC (fallback only) | 10.3.0.0/16 | Linux router if Transit Gateway is blocked |
| VPC-P Provider | 10.4.0.0/16 | Directory API published with PrivateLink |
| Simulated office | 172.16.0.0/16 | On-premises site |

| VPC-A subnet | CIDR | AZ | Route table | Hosts |
|---|---|---|---|---|
| depi-p2-subnet-public-a | 10.0.0.0/24 | us-east-1a | rt-public | ALB node, NAT instance |
| depi-p2-subnet-public-b | 10.0.1.0/24 | us-east-1b | rt-public | ALB node |
| depi-p2-subnet-app-a | 10.0.10.0/24 | us-east-1a | rt-app | app-1 (10.0.10.25) |
| depi-p2-subnet-app-b | 10.0.11.0/24 | us-east-1b | rt-app | app-2 (10.0.11.25) |
| depi-p2-subnet-db-a | 10.0.20.0/24 | us-east-1a | rt-db | RDS |
| depi-p2-subnet-db-b | 10.0.21.0/24 | us-east-1b | rt-db | Needed by the DB subnet group |

| Route table | Destination | Target |
|---|---|---|
| rt-public | 0.0.0.0/0 | Internet gateway |
| rt-app | 0.0.0.0/0 | NAT instance |
| rt-app | 10.1.0.0/16 | VPC peering to VPC-S |
| rt-app | S3 prefix list | S3 gateway endpoint |
| rt-app | 172.16.0.0/16 | Transit Gateway (added in Week 2) |
| rt-db | local only | No internet path at all |

## 3. EC2, ALB and RDS deployment

| Resource | Setting |
|---|---|
| App hosts | 2 x t3.micro, Amazon Linux 2023, private subnets, IMDSv2 required, encrypted gp3 disk, LabInstanceProfile |
| Software on each host | Nginx with ModSecurity and the OWASP Core Rule Set (container, port 8080) in front of gunicorn and the Flask portal (127.0.0.1:8000) |
| Load balancer | Internet-facing ALB in the two public subnets, health check `GET /health` every 15 seconds |
| HTTPS on the ALB | Optional self-signed certificate (`scripts/make_cert.sh`). With it, HTTP is redirected to HTTPS |
| Database | RDS MySQL 8.0, db.t3.micro, single-AZ, storage encrypted, not publicly accessible, 1 day of backups |
| Secrets | Database passwords are SecureString parameters in Parameter Store. They are not in the templates or the repo |
| Database user | The app uses `portal_app`, which only has SELECT, INSERT and UPDATE |

Multi-AZ for RDS is not supported in Learner Lab. It stays the documented production design.

## 4. Security group rules

| Security group | Direction | Port | Source or destination | Why |
|---|---|---|---|---|
| sg-alb | in | TCP 80, 443 | 0.0.0.0/0 in Week 1. From Week 3: 80 from the CloudFront prefix list, 443 from the team IP | Public entry point |
| sg-app | in | TCP 8080 | sg-alb | Only the ALB reaches Nginx |
| sg-app | in | TCP 8080 | 172.16.0.0/16, 10.100.0.0/22, 10.8.0.0/24 | Office and VPN users |
| sg-app | in | ICMP | 172.16.0.0/16 | Ping tests from the office |
| sg-app | out | TCP 3306 | sg-db | App to MySQL |
| sg-app | out | TCP 80, 443 | 0.0.0.0/0 | Package updates, AWS APIs |
| sg-app | out | ICMP | 172.16.0.0/16, 10.1.0.0/16 | Ping tests |
| sg-db | in | TCP 3306 | sg-app | Only the app hosts reach MySQL |
| sg-db | out | none | | The database starts no connections |
| sg-nat | in | all | 10.0.10.0/23 | Outbound traffic of the app subnets |
| sg-nat | in | UDP 1194 | 0.0.0.0/0 (only when OpenVPN is enabled) | Remote-access VPN fallback |
| sg-endpoint | in | TCP 443, 80 | 10.0.0.0/16 | Interface endpoints |
| sg-isolation | none | | | Used in incident response |

No rule opens port 22, 3389 or 3306 to the internet. `scripts/net_inventory.py` checks this automatically.

The outbound rules of sg-app are tight on purpose. If an app host starts connecting to anything else, the attempt is rejected and shows up in the Flow Logs. Week 4 uses exactly this signal.

## 5. NACL rules

NACLs are stateless, so every flow needs a rule in both directions.

| NACL | Inbound | Outbound |
|---|---|---|
| nacl-public | TCP 80 and 443 from anywhere, TCP and UDP 1024 to 65535 (return traffic), UDP 500 (IKE, fallback hub), everything from 10.0.0.0/16, ICMP | Everything |
| nacl-app | TCP 8080 from 10.0.0.0/23, 172.16.0.0/16, 10.100.0.0/22 and 10.8.0.0/24. TCP 1024 to 65535 (return traffic). TCP 443 and 80 from 10.0.0.0/16 (endpoints). ICMP | TCP 3306 to 10.0.20.0/23. TCP 80 and 443 to anywhere. TCP 1024 to 65535. ICMP. UDP 4789 to 10.1.0.0/16 (Traffic Mirroring) |
| nacl-db | TCP 3306 from 10.0.10.0/23 | TCP 1024 to 65535 to 10.0.10.0/23 |

The public tier allows all outbound traffic because the NAT instance has to reach any port on the internet for the app hosts. Inbound is the filter on that tier.

## 6. How to build it

```bash
./scripts/week0_service_check.sh                 # once, before the first lab
./scripts/deploy.sh network
ALERT_EMAIL=you@example.com ./scripts/deploy.sh monitoring
./scripts/deploy.sh app                          # about 12 minutes because of RDS
python3 scripts/connectivity_tests.py
python3 scripts/net_inventory.py
./scripts/teardown.sh                            # end of the session
```

Open a shell on a private host without SSH:

```bash
aws ssm start-session --target <instance-id>
```

## 7. Connectivity test results

Run `python3 scripts/connectivity_tests.py` and paste the table it writes to `evidence/connectivity_results.md`. The expected values for Week 1 are below.

| ID | Test | Expected | Actual | Result |
|---|---|---|---|---|
| CT-02 | App hosts have no public IP | BLOCKED | | |
| CT-03 | Internet to RDS 3306 | BLOCKED | | |
| CT-04 | App host to RDS 3306 | OPEN | | |
| CT-05 | Internet to ALB 80 (Week 1) | OPEN | | |
| CT-06 | App host to internet 443 through NAT | OPEN | | |
| CT-14 | Internet to port 22 on every public IP | BLOCKED | | |
| CT-15 | App host to capture host over the peering | OPEN | | |
| Audit | `net_inventory.py` finds no open admin ports and no public IPs in private tiers | PASS | | |

Evidence to save in `evidence/week1/`: VPC resource map, subnet list, the three route tables, security group rules, ALB target group showing two healthy targets, RDS settings (encrypted, not public) and the portal home page in a browser.
