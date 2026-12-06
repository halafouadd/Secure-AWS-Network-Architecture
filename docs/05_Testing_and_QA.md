# 6. Testing & Quality Assurance

**Project 2:** Secure AWS Network Architecture & Hybrid Connectivity | **Team:** [Team Name] | **Instructor:** [Instructor Name] | **Coordinator:** Member 4

This document has the test plan, the test cases with their expected results, the automated tests and the bug reports. Tests that need a running AWS environment have an empty "Actual" column. The team fills it during the lab sessions from the output of the test scripts and saves the proof in `evidence/`.

## 6.1 Test Plan

| Level | What we test | Tool | Where it runs | Owner |
|---|---|---|---|---|
| Unit | Portal API, input validation, status rules, error format, security headers | pytest with SQLite | Laptop and GitHub Actions | Member 2 |
| Unit | Security group audit, incident response steps, VPN configuration text | pytest with small fakes instead of AWS | Laptop and GitHub Actions | Members 1, 3 and 5 |
| Static checks | CloudFormation templates, shell scripts, secrets in the repo | cfn-lint, shellcheck, gitleaks | GitHub Actions on every pull request | Member 5 |
| Integration | Connectivity and segmentation matrix (CT-01 to CT-15) | `scripts/connectivity_tests.py` through SSM | Learner Lab | Members 1 and 3 |
| Security | WAF payloads, origin bypass, open admin ports | `scripts/waf_tests.sh`, `scripts/net_inventory.py` | Learner Lab, own resources only | Member 4 |
| Exercise | Compromised instance simulation with timing | `scripts/simulate_compromise.py`, runbook | Learner Lab | Member 5 |
| User acceptance | Scenarios from the user stories | Checklist, done by a member who did not build that part | Learner Lab | Member 4 |

**Entry rule:** the stacks for the week are deployed and the unit tests pass. **Exit rule:** at least 90 % of the test cases pass (KPI Q1) and every failure has a bug report. **Safety rule:** attack tests run only against the team's own CloudFront distribution, and no load or DDoS test is run.

## 6.2 Automated Tests

Run them with `pytest tests -v`. They need no AWS account.

| Test file | Tests | What they prove | Result |
|---|---|---|---|
| tests/test_portal.py | 19 | Health check, pages, create and read, five invalid inputs rejected, JSON required, every status change checked against the state diagram, filters, SQL injection text stored as plain text, HTML escaped, writes through the public load balancer refused, errors without stack traces, security headers | 19 passed |
| tests/test_tools.py | 11 | Audit flags open admin ports and public IPs in private tiers, accepts safe rules. Isolation runs the runbook steps in order and stores a hashed record. Evidence files are hashed and indexed. Replacement host is launched and registered. VPN configuration uses IKEv2 with AES-256 and the fallback hub has no path between VPC-A and VPC-B | 11 passed |
| **Total** | **30** | Last run: 16 Nov 2026, local, Python 3 | **30 passed, 0 failed** |

The same tests run in GitHub Actions on every push together with cfn-lint, shellcheck and gitleaks (`.github/workflows/ci.yml`).

## 6.3 Test Cases: Connectivity and Segmentation

Command: `python3 scripts/connectivity_tests.py` (add `--alb-locked` from Week 3). The script writes `evidence/connectivity_results.md`.

| ID | From → to | Port | Expected | Proves | Actual | Result |
|---|---|---|---|---|---|---|
| CT-01 | Internet → CloudFront | 443 | OPEN | FR-EDGE-01 | | |
| CT-02 | App hosts have a public IP? | n/a | BLOCKED (none) | NFR-SEC-01 | | |
| CT-03 | Internet → RDS | 3306 | BLOCKED | FR-APP-03 | | |
| CT-04 | App host → RDS | 3306 | OPEN | FR-SEG-01 | | |
| CT-05 | Internet → ALB directly | 80 | OPEN in Week 1, BLOCKED from Week 3 | Perimeter rule | | |
| CT-06 | App host → internet through NAT | 443 | OPEN | FR-VPC-03 | | |
| CT-07 | Office host → app host | 8080 | OPEN | FR-HYB-06 | | |
| CT-08 | VPC-B host → app host | 8080 | BLOCKED | FR-HYB-05 | | |
| CT-09 | Office host → VPC-B host | ICMP | OPEN | FR-HYB-04 | | |
| CT-10 | VPC-B host → capture host | ICMP | BLOCKED | FR-HYB-01 | | |
| CT-11 | App host → directory API endpoint | 80 | OPEN | FR-HYB-03 | | |
| CT-12 | App host → provider VPC directly | 8080 | BLOCKED | FR-HYB-03 | | |
| CT-13 | Internet → S3 object URL | 443 | HTTP 403 | FR-EDGE-02 | | |
| CT-14 | Internet → any public IP | 22 | BLOCKED | NFR-SEC-02 | | |
| CT-15 | App host → capture host over peering | ICMP | OPEN | FR-HYB-01 | | |

## 6.4 Test Cases: Edge Security

Command: `./scripts/waf_tests.sh https://<cloudfront-domain> --rate`

| ID | Request | Expected | Actual | Result |
|---|---|---|---|---|
| ST-01 | Normal home page | 200 | | |
| ST-02 | Normal API read | 200 | | |
| ST-03 | Static file from S3 through CloudFront | 200 | | |
| ST-04 | SQL injection in the query string (`' OR 1=1--`) | 403 | | |
| ST-05 | SQL injection with UNION SELECT | 403 | | |
| ST-06 | Cross-site scripting in the query string | 403 | | |
| ST-07 | Cross-site scripting in a JSON body | 403 | | |
| ST-08 | Path traversal (`/../../etc/passwd`) | 403 | | |
| ST-09 | Log4j style header (`${jndi:ldap://...}`) | 403 | | |
| ST-10 | Scanner user agent (sqlmap) | 403 | | |
| ST-11 | Missing user agent | 403 | | |
| ST-12 | POST to `/api/requests` from outside | 403 | | |
| ST-13 | 350 requests in under 5 minutes from one IP | 429 appears | | |
| ST-14 | Security group audit (`net_inventory.py`) | PASS, no findings | | |

KPI S5 is met when at least 95 % of the attack requests (ST-04 to ST-13) are blocked.

## 6.5 Test Cases: Reliability

| ID | Action | Expected | Actual | Result |
|---|---|---|---|---|
| RT-01 | Stop app-1 (`aws ec2 stop-instances`) and keep loading the portal | Portal stays available from app-2 (NFR-REL-01) | | |
| RT-02 | `sudo ipsec down tunnel1` on the office gateway | Office → app works again within 2 minutes (NFR-REL-03) | | |
| RT-03 | Stop the portal service on both hosts | Maintenance page through CloudFront, DNS answer changes within 3 minutes (NFR-REL-04) | | |
| RT-04 | Delete and redeploy one stack from the repo | Stack comes back without manual fixes (KPI Q2) | | |
| RT-05 | ALB p95 response time during the tests | Under 500 ms (NFR-PRF-01) | | |

## 6.6 Test Cases: Incident Response Exercise

| ID | Step | Expected | Actual | Result |
|---|---|---|---|---|
| IR-01 | `simulate_compromise.py` | Alarm email arrives in under 10 minutes (KPI D2) | | |
| IR-02 | DET-04 and DET-02 in Athena | The scanning host is identified by IP and interface | | |
| IR-03 | `ir_respond.py isolate` | Instance isolated in under 15 minutes after the alarm (KPI D3) | | |
| IR-04 | Target group after isolation | Isolated host removed, portal still served | | |
| IR-05 | Evidence bucket | Incident record, hash, snapshots and evidence index present (KPI D4) | | |
| IR-06 | `ir_respond.py replace` | New host healthy behind the ALB | | |

## 6.7 User Acceptance Tests

| ID | Scenario | User story | Pass when | Tested by | Result |
|---|---|---|---|---|---|
| UAT-01 | A staff member at the office creates a request (`curl` from the office host to `http://10.0.10.25:8080/api/requests`) | US-11 | 201 and the request shows on the public page | | |
| UAT-02 | A home user tries to create a request through CloudFront | US-17 | Clear block page, nothing saved | | |
| UAT-03 | A remote employee connects to the VPN and changes a request status | US-12 | Change saved. Other ports and subnets are not reachable | | |
| UAT-04 | The app goes down | US-19 | Users see the maintenance page | | |
| UAT-05 | An analyst gets an alarm and follows the runbook without help from its author | US-26, US-27 | Host isolated and evidence hashed | | |
| UAT-06 | The instructor opens the repository | US-31 | README, documents, code and evidence are easy to find | | |

## 6.8 Bug Reports

These issues were found during design review, code review and local testing before the first lab run. Each fix is in the repository. Problems found later in the lab are added as new rows (and as GitHub issues).

| ID | Found in | Problem | Severity | Fix | Status |
|---|---|---|---|---|---|
| BUG-01 | Design review of the NACL table | The design allowed the public tier to send only return traffic to the internet. The NAT instance could not open new connections for the app hosts, so package installs would fail | High | nacl-public now allows all outbound traffic and filters inbound. Documented in Week 1 | Fixed in template |
| BUG-02 | Design review of Route 53 | After the ALB is locked to CloudFront, the Route 53 health checkers cannot reach it, so the health check would always fail | High | The health check now goes through CloudFront to `/health`, which also tests the whole path | Fixed in template |
| BUG-03 | Writing the hybrid stack | CloudFormation does not return the ID of the VPN attachment on a Transit Gateway, so the template could not associate it with rt-onprem | Medium | `configure_vpn.py` finds the attachment, associates it and adds the two routes | Fixed in script |
| BUG-04 | Writing the instance setup | strongSwan and ModSecurity are not in the Amazon Linux 2023 package repositories | Medium | Network hosts use Ubuntu 22.04, where strongSwan and OpenVPN are standard packages. The WAF runs from the official OWASP ModSecurity CRS container image | Fixed in templates |
| BUG-05 | Code review of the app stack | The directory API address was written into the instance start-up script. Changing it later would make CloudFormation replace the app hosts, which fails because the new host needs the same fixed private IP as the old one | High | The address is now a Parameter Store value that hosts read. Changing it no longer touches the instances | Fixed in template and deploy script |
| BUG-06 | Code review of the isolation group | A security group created by CloudFormation without outbound rules still gets the default "allow all outbound" rule. The isolation group would not have blocked outbound traffic | High | sg-isolation and sg-db have one placeholder outbound rule to 127.0.0.1/32, which removes the default rule | Fixed in template |
| BUG-07 | Design review of the write protection | Requests through the ALB arrive from an internal ALB address, so an IP allow list on the host could not tell public users from office users | Medium | The app refuses writes that carry the `X-Amzn-Trace-Id` header, which the ALB always adds. Covered by a unit test | Fixed in code, test passes |

## 6.9 Summary

| Area | Planned | Passed | Failed | Not run yet |
|---|---|---|---|---|
| Automated unit tests | 30 | 30 | 0 | 0 |
| Connectivity (CT) | 15 | | | 15 |
| Edge security (ST) | 14 | | | 14 |
| Reliability (RT) | 5 | | | 5 |
| Incident response (IR) | 6 | | | 6 |
| User acceptance (UAT) | 6 | | | 6 |

QA sign-off (Member 4): ____________________  Date: __________
