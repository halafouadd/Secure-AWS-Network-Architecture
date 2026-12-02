# Final Secure Network Report

**Project 2:** Secure AWS Network Architecture & Hybrid Connectivity | **Program:** DEPI, Cloud Security Track | **Team:** [Team Name] | **Instructor:** [Instructor Name] | **Date:** [date]

## 1. Summary

We designed and built a segmented AWS network for a small organisation with a cloud head office and a branch office. It hosts an internal service portal, connects the branch over an IPsec VPN through a hub, protects the public entry point with CloudFront and two WAF layers, records all network traffic and can detect and contain a compromised host with a rehearsed runbook.

Everything was built with free resources: the credits of our AWS Academy Learner Lab accounts and open-source software. Where a managed AWS service was blocked in the lab or billed per hour, we built a free equivalent and documented the managed design.

## 2. What we built

| Week | Built | Where to look |
|---|---|---|
| 1 | Three-tier VPC in two AZs, NAT instance, NACLs, chained security groups, ALB, two private app hosts, encrypted private RDS, SSM access | `docs/weekly/week1_vpc_core.md` |
| 2 | VPC peering, S3 gateway endpoint, SSM interface endpoints, PrivateLink service, hub with segmented route tables, IPsec Site-to-Site VPN, remote-access VPN, Direct Connect design | `docs/weekly/week2_hybrid.md` |
| 3 | CloudFront with a private S3 origin, AWS WAF rule set with logging, ModSecurity on the hosts, DDoS plan, Route 53 failover, CloudFront and Global Accelerator comparison, Firewall Manager concept | `docs/weekly/week3_edge.md` |
| 4 | Flow Logs for every VPC, alarm on rejected traffic, six detection queries, packet capture, incident runbook, evidence handling, timed exercise | `docs/weekly/week4_monitoring_ir.md` |

![Architecture](diagrams/arch.png)

## 3. Security controls

| Layer | Control | Verified by |
|---|---|---|
| Edge | HTTPS only, AWS WAF managed and custom rules, rate limit, Shield Standard | ST-04 to ST-13 |
| Perimeter | ALB reachable only from CloudFront with a secret header, S3 only through OAC | CT-05, CT-13 |
| Network | Private subnets, tier NACLs, hub route tables, non-transitive peering | CT-02, CT-03, CT-08, CT-10, CT-12 |
| Host | Least-privilege security groups, no SSH anywhere, ModSecurity with OWASP CRS | CT-14, ST-14 |
| Data | RDS and disks encrypted, TLS to the database, secrets in Parameter Store, least-privilege database user | Configuration review |
| Hybrid | IKEv2, AES-256, SHA-256, DH group 14 with PFS, certificate-based remote access | VPN-01, UAT-03 |
| Detection and response | Flow Logs, alarm, Athena queries, isolation group, hashed evidence | IR-01 to IR-06 |

Mapping to the CIS AWS Foundations Benchmark (network section): no security group allows 0.0.0.0/0 to remote administration ports, VPC Flow Logs are enabled in every VPC and routing tables for VPC peering are least access.

## 4. Results

The values below are filled in from the lab sessions. The proof for each is in `evidence/`.

### 4.1 Tests

| Area | Planned | Passed | Failed |
|---|---|---|---|
| Automated unit tests | 30 | 30 | 0 |
| Connectivity and segmentation (CT) | 15 | | |
| Edge security (ST) | 14 | | |
| Reliability (RT) | 5 | | |
| Incident response (IR) | 6 | | |
| User acceptance (UAT) | 6 | | |

### 4.2 KPIs

| KPI | Target | Measured | Evidence |
|---|---|---|---|
| S1 Resources in private subnets with no internet exposure | 100 % | | |
| S2 Security groups with 0.0.0.0/0 on admin ports | 0 | | |
| S4 Flow Logs coverage | 100 % of VPCs | | |
| S5 Simulated attacks blocked | 95 % or more | | |
| S6 Direct access to the S3 origin | Blocked | | |
| S7 Segmentation tests passed | 100 % | | |
| N2 ALB response time p95 | Under 500 ms | | |
| N3 CloudFront cache hit ratio for static content | 80 % or more | | |
| N4 VPN recovery after tunnel loss | Under 2 minutes | | |
| N7 Route 53 failover time | Under 3 minutes | | |
| D1 Detection use cases | 5 or more | 7 defined (DET-01 to DET-06, WAF-01) | `queries/` |
| D2 Mean time to detect | Under 10 minutes | | |
| D3 Mean time to contain | Under 15 minutes | | |
| D4 Evidence steps completed | 100 % | | |
| P6 Personal spending | 0 EGP | | |
| Q2 Stacks redeploy from code | Yes | | |

### 4.3 Incident exercise

| Moment | Time (UTC) |
|---|---|
| T0 Scan started | |
| T1 Alarm email received | |
| T3 Instance isolated | |
| T6 Replacement host healthy | |
| **MTTD (T1 - T0)** | |
| **MTTC (T3 - T1)** | |

## 5. Challenges and how we solved them

| Challenge | Solution |
|---|---|
| Free resources only, while NAT Gateway, Transit Gateway, VPN and endpoints are billed per hour | NAT instance, a free-path design for every paid service, deploy and delete inside one session, a script that lists anything left running |
| Learner Lab does not allow new IAM roles | All templates use the existing LabRole and LabInstanceProfile |
| No owned domain, so no public certificate | HTTPS from the default CloudFront certificate. The ALB accepts only CloudFront plus a secret header. DNS failover tested with `dig` against the zone's name servers |
| Services that may be blocked in the lab | A Week 0 check with dry-run calls and a fallback hub built with strongSwan that gives the same segmentation |
| CloudFormation does not return the VPN attachment ID | A small script finishes the Transit Gateway routing |
| strongSwan and ModSecurity are not packaged for Amazon Linux 2023 | Ubuntu for the network hosts and the official ModSecurity container for the WAF |
| Sessions end after four hours | Everything is code, so a member can rebuild their stack in minutes |
| Five people working in parallel | One stack and one technical stream per member, shared values through stack exports, pull requests with review |

## 6. Residual risks

| Risk | Why it remains | Recommended treatment in production |
|---|---|---|
| HTTP between CloudFront and the ALB | No domain in the lab | Own domain, ACM certificate, HTTPS to the origin |
| Single NAT instance and single-AZ database | Lab limits and cost | NAT Gateway per AZ, RDS Multi-AZ |
| No user login in the portal | Out of scope for a network project | Identity provider login, per-user permissions, CSRF protection |
| Pre-shared key for the VPN | Simple for a lab | Certificate authentication and scheduled key rotation |
| Manual analyst queries for most detections | Only DET-04 is wired to an alarm | Scheduled queries or GuardDuty, alerts for every detection |
| Isolation is started by a person | Kept manual to practise the runbook | EventBridge and Lambda to isolate automatically on a confirmed alarm |

## 7. Lessons learned

[To be completed by the team after the exercise. Suggested points: what took longest, which test failed first and why, what we would automate next time.]

## 8. Future work

- Central inspection VPC with AWS Network Firewall or Suricata on the hub path.
- Auto Scaling group for the app tier and RDS Multi-AZ.
- Multi-account landing zone with a shared networking account.
- Direct Connect with the VPN as backup.
- Automated isolation and scheduled detection queries.

## 9. Team

| Member | Technical stream | Documents |
|---|---|---|
| Member 1 [Name] | VPC, routing, NAT, NACLs, security groups, peering, Route 53, containment | Planning and management |
| Member 2 [Name] | App hosts, ALB, RDS, SSM, endpoints, PrivateLink | README, deployment guide |
| Member 3 [Name] | Office site, hub, Site-to-Site VPN, segmentation tests, Direct Connect design | System analysis and design |
| Member 4 [Name] | CloudFront, WAF, remote-access VPN, attack tests, DDoS plan | Requirements, testing and QA |
| Member 5 [Name] | Flow Logs, alarms, detection queries, incident response | Final reports, GitHub |
