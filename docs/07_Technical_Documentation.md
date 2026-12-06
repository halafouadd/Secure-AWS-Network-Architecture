# Technical Documentation

**Project 2:** Secure AWS Network Architecture & Hybrid Connectivity | **Team:** [Team Name]

This document describes the system as it is built in this repository: architecture, infrastructure code, database schema, API and the security controls. The reasoning behind the design is in `04_System_Analysis_and_Design.docx`.

## 1. System architecture

![Architecture](diagrams/arch.png)

| Part | Built with | Purpose |
|---|---|---|
| VPC-A 10.0.0.0/16 | Public, app and database subnets in two AZs, NAT instance, NACLs, chained security groups | Hosts the portal |
| Application tier | ALB, two private EC2 hosts (Nginx + ModSecurity + Flask), RDS MySQL | The workload we protect |
| VPC-S 10.1.0.0/16 | One host, VPC peering with VPC-A | Shared tools (packet capture) |
| VPC-B 10.2.0.0/16 | One test host | Dev spoke for segmentation tests |
| VPC-P 10.4.0.0/16 | API host, internal NLB, endpoint service | Service shared through PrivateLink only |
| Office 172.16.0.0/16 | strongSwan gateway, office host | Simulated on-premises site |
| Hub | Transit Gateway with three route tables and a Site-to-Site VPN, or a Linux transit router | Connects the office to the spokes and keeps the spokes apart |
| Edge | CloudFront, S3 with OAC, AWS WAF, Route 53 | HTTPS entry, caching, web filtering, failover |
| Monitoring | Flow Logs, CloudWatch, SNS, Athena, evidence bucket | Visibility, alerts, investigation, incident response |

![Deployment](diagrams/deploy.png)

## 2. Repository layout

```
iac/            CloudFormation templates (five stacks and one optional add-on)
app/portal/     Branch Services Portal (Flask): app.py, services.py, db.py, schema.sql, templates, static
app/directory_api/  Small API published through PrivateLink
scripts/        deploy, teardown, tests, VPN setup, incident response, inventory audit
queries/        Detection queries for Athena and DuckDB
tests/          Unit tests (pytest)
docs/           Project documents, weekly deliverables, diagrams
evidence/       Screenshots and test output from the lab sessions
presentation/   Final presentation
.github/workflows/ci.yml   Tests and linters on every push
```

## 3. Infrastructure as code

| Order | Stack | Template | Main resources | Owner |
|---|---|---|---|---|
| 1 | depi-p2-network-core | 01-network-core.yaml | VPC-A, VPC-B, VPC-S, subnets, route tables, NAT instance, NACLs, security groups, peering, S3 gateway endpoint | Member 1 |
| 2 | depi-p2-monitoring | 02-monitoring.yaml | Log and evidence buckets, Flow Logs, log group, metric filters, alarm, SNS topic, Athena workgroup and table | Member 5 |
| 3 | depi-p2-app | 03-app.yaml | RDS, launch template, two app hosts, ALB, listeners, latency alarm, dashboard | Member 2 |
| 3b | depi-p2-privatelink (optional) | 03b-privatelink.yaml | VPC-P, API host, NLB, endpoint service, interface endpoints for the API and SSM | Member 2 |
| 4 | depi-p2-hybrid | 04-hybrid.yaml | Office VPC, strongSwan gateway, office host, Transit Gateway with VPN or the transit router | Member 3 |
| 5 | depi-p2-edge | 05-edge.yaml | Static bucket, OAC, CloudFront, WAF web ACL and logging, Route 53 zone, health check, failover records | Member 4 |

Stacks share values through CloudFormation exports (for example `depi-p2-VpcAId`). `scripts/deploy.sh` deploys them in order and `scripts/teardown.sh` deletes them in reverse.

**Learner Lab rules the templates follow:** no IAM users or roles are created (instances use `LabInstanceProfile`, Flow Logs to CloudWatch use `LabRole`), only us-east-1, instance sizes t3.micro and t3.small, RDS single-AZ, at most 9 instances (8 in the normal path).

**Secrets.** `deploy.sh` creates random values once and stores them as SecureString parameters. Nothing secret is in the repository.

| Parameter | Used by |
|---|---|
| /depi-p2/db/master_password | RDS master user (through a CloudFormation dynamic reference) |
| /depi-p2/db/app_password | Database user `portal_app`, read by the app hosts at start-up |
| /depi-p2/edge/origin_secret | Header that CloudFront sends and the ALB checks |
| /depi-p2/vpn/psk | IPsec pre-shared key |

**Naming and tags.** Resources are named `depi-p2-<resource>-<tier>-<az>` and tagged `Project=DEPI-P2`, `Owner` and `Environment=lab`.

## 4. Application

### 4.1 Structure

| File | Role |
|---|---|
| app.py | Flask app factory, routes (controllers), error handling, security headers, public write check |
| services.py | Business rules: validation and the allowed status changes |
| db.py | Database access. One code path for MySQL in AWS and SQLite for local runs and tests. All queries are parameterized |
| templates/ | Pages (views) |
| static/ | CSS, JavaScript, block page and maintenance page. Served by CloudFront from S3 |
| wsgi.py | Entry point for gunicorn |

A request passes: CloudFront → AWS WAF → ALB → Nginx with ModSecurity (port 8080) → gunicorn (127.0.0.1:8000) → Flask → RDS.

### 4.2 Run it locally

```bash
pip install -r app/portal/requirements.txt
cd app/portal && python3 app.py        # http://127.0.0.1:8000, uses a local SQLite file
```

### 4.3 Secure coding measures

| Risk | Measure |
|---|---|
| SQL injection | Parameterized queries only. Unit test `test_sql_injection_text_is_stored_as_plain_text` |
| Cross-site scripting | Jinja auto-escaping, Content-Security-Policy `default-src 'self'`. Unit test `test_html_is_escaped_on_pages` |
| Invalid input | Type, length and value checks before any database call. Bodies over 16 KB are refused |
| Information leaks | Errors return a code, a message and a request ID. Stack traces go to the log only |
| Unauthorised changes | Writes that arrive through the public load balancer are refused (they carry `X-Amzn-Trace-Id`). The WAF blocks them earlier at the edge |
| Secrets in code | None. Passwords come from Parameter Store into a root-only environment file |
| Database privileges | The app user has only SELECT, INSERT and UPDATE |
| Clickjacking and MIME sniffing | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` |

## 5. Database schema

![ERD](diagrams/erd_app.png)

Database `depi_app` on RDS MySQL 8.0. The full DDL is `app/portal/schema.sql`.

| Table | Columns | Keys |
|---|---|---|
| branch | branch_id, name, site_type (cloud, on_prem), network_cidr, created_at | PK branch_id, unique name |
| app_user | user_id, branch_id, full_name, email, role (staff, it_admin), is_active, created_at | PK user_id, FK branch_id, unique email |
| service_request | request_id, branch_id, created_by, assigned_to, title, description, priority, status, created_at, updated_at | PK request_id, FKs to branch and app_user, index on (status, updated_at) |
| request_event | event_id, request_id, actor_id, from_status, to_status, note, event_at | PK event_id, FK request_id with cascade |

The design is in third normal form. Status history is never overwritten: every change adds a row to `request_event`. All data is test data.

Security data is not in MySQL. Flow Logs are in S3 and queried through the Athena table `depi_p2_logs.flow_logs` (partitioned by date). Incident records and the evidence index are JSON files in the versioned evidence bucket.

## 6. API documentation

Base URL: the CloudFront domain for readers, `http://10.0.10.25:8080` from the office or VPN for writers. All bodies are JSON.

| Method and path | Purpose | Success | Errors |
|---|---|---|---|
| GET /health | Health check used by the ALB and Route 53 | 200 `{"status":"ok","db":true}` | 503 when the database is unreachable |
| GET /api/branches | List branches | 200 | |
| GET /api/requests?status=open&page=1 | List requests, 20 per page | 200 | 400 BAD_FILTER |
| GET /api/requests/{id} | One request with its history | 200 | 404 NOT_FOUND |
| POST /api/requests | Create a request | 201 | 400 VALIDATION, 403 EXTERNAL_WRITE |
| PATCH /api/requests/{id} | Change the status | 200 | 400, 403, 404, 409 INVALID_TRANSITION |
| GET /api/directory | IT contacts from the provider VPC through PrivateLink | 200 | 503 NOT_CONFIGURED, 502 DIRECTORY_DOWN |

```
POST /api/requests
{"branch_id": 2, "title": "Printer not reachable", "priority": "high", "description": "Second floor"}

201 Created
{"request_id": 1, "status": "open"}
```

```
PATCH /api/requests/1
{"status": "closed"}

409 Conflict
{"error": {"code": "INVALID_TRANSITION", "message": "A request cannot move from open to closed.", "request_id": "c41d2e07"}}
```

Allowed status changes: open → in_progress or rejected, in_progress → resolved, resolved → in_progress or closed.

Directory API (VPC-P, reached only through the endpoint): `GET /v1/health` and `GET /v1/directory`.

## 7. Scripts

| Script | What it does |
|---|---|
| deploy.sh, teardown.sh | Deploy and delete the stacks |
| check_billable.sh | Lists anything that still uses credits |
| week0_service_check.sh | Shows which services the lab allows, without creating anything |
| make_cert.sh | Self-signed certificate for the ALB HTTPS listener |
| configure_vpn.py | Finishes the Transit Gateway routing and writes the strongSwan configuration |
| setup_openvpn.py | Remote-access VPN on the NAT instance, writes the client profile |
| connectivity_tests.py | Runs the CT matrix through SSM and writes a report |
| waf_tests.sh | Sends attack payloads to our own CloudFront URL and counts blocks |
| net_inventory.py | Writes the network inventory as CSV files and audits open admin ports |
| simulate_compromise.py | Starts the incident exercise on app-2 |
| ir_respond.py | isolate, add-evidence and replace |

## 8. Third-party software and licences

Everything is free and open source. No licence keys or paid subscriptions are used.

| Software | Licence | Used for |
|---|---|---|
| Flask, Jinja2, Werkzeug | BSD-3-Clause | Portal and directory API |
| gunicorn | MIT | Application server |
| PyMySQL | MIT | MySQL driver |
| Nginx | BSD-2-Clause | Reverse proxy |
| ModSecurity v3 and OWASP Core Rule Set | Apache-2.0 | Host WAF |
| Docker Engine | Apache-2.0 | Runs the WAF container |
| strongSwan | GPL-2.0 | IPsec VPN |
| OpenVPN, easy-rsa | GPL-2.0 | Remote-access VPN |
| boto3, AWS CLI | Apache-2.0 | Scripts |
| pytest | MIT | Tests |
| cfn-lint | MIT-0 | Template linter |
| gitleaks | MIT | Secret scanning |
| ShellCheck | GPL-3.0 | Shell script checks |
| DuckDB | MIT | Local log queries |
| tcpdump, Wireshark | BSD-3-Clause, GPL-2.0 | Packet capture and analysis |
| Ubuntu 22.04, Amazon Linux 2023 | Open source distributions | Host operating systems |

The project's own code is under the MIT licence (see `LICENSE`).

## 9. Differences from the design document

Small changes were made while building. None changes the architecture.

| Design document | Implementation | Reason |
|---|---|---|
| All hosts on Amazon Linux 2023 | NAT instance, VPN gateways and helper hosts use Ubuntu 22.04. App hosts stay on Amazon Linux 2023 | strongSwan and OpenVPN are standard Ubuntu packages and are not packaged for Amazon Linux 2023 |
| ModSecurity installed inside Nginx on the host | The official OWASP ModSecurity CRS container image | Same software, no compiling on a t3.micro |
| Route 53 health check goes to the ALB | It goes through CloudFront to `/health` | The ALB accepts only CloudFront after Week 3 (BUG-02) |
| Flow Logs created by the network stack | Created by the monitoring stack | The log bucket lives there |
| Nginx allow list for writes | The app checks for the ALB header, and the WAF rule stays | An IP list cannot tell ALB traffic from office traffic (BUG-07) |
| Block page with a reference ID | Block page with the UTC time | A static page on S3 cannot read the request ID |
| SQLAlchemy models | A small database module with plain parameterized SQL | Fewer dependencies, easier to read |
| Five stacks | Five stacks and one optional add-on (PrivateLink and SSM endpoints) | Hourly billed endpoints are kept separate so they can be deleted alone |
| Request closes automatically after 7 days | Closed by an IT admin through the API | Kept simple |
| CSRF token on the form | Not needed yet | The lab app has no login or cookies. It is listed as future work together with user login |

## 10. Known limitations

- No user login. Write access is controlled by network location.
- CloudFront reaches the ALB over HTTP because no domain is owned.
- RDS is single-AZ and there is one NAT instance, both because of Learner Lab limits and cost.
- VPN failover from tunnel 1 to tunnel 2 is automatic, the way back is manual.
- The OpenVPN forwarding rules are applied by the setup script and must be applied again after the NAT instance restarts.
