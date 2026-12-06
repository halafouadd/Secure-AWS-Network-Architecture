# Secure AWS Network Architecture & Hybrid Connectivity

DEPI Cloud Security Track, Project 2. A segmented and monitored AWS network that hosts a small internal portal, connects a simulated branch office over an IPsec VPN, protects the public entry point with CloudFront and a WAF, and can detect and contain a compromised host.

Everything runs on **free resources only**: AWS Academy Learner Lab credits and open-source tools. No paid licence is needed.

![CI](https://github.com/halafouadd/Secure-AWS-Network-Architecture/actions/workflows/ci.yml/badge.svg)

![Architecture](docs/diagrams/arch.png)

## What is in the project

| Week | Topic | Built | Details |
|---|---|---|---|
| 1 | VPC core | Three-tier VPC in two AZs, NAT instance, NACLs, security groups, ALB, two private app hosts, encrypted RDS, SSM access | [week1](docs/weekly/week1_vpc_core.md) |
| 2 | Hybrid networking | VPC peering, endpoints, PrivateLink, Transit Gateway hub (or free Linux hub), Site-to-Site VPN, remote-access VPN, Direct Connect design | [week2](docs/weekly/week2_hybrid.md) |
| 3 | Edge security | CloudFront + private S3, AWS WAF, ModSecurity, DDoS plan, Route 53 failover, Global Accelerator comparison | [week3](docs/weekly/week3_edge.md) |
| 4 | Monitoring and IR | Flow Logs, alarms, Athena queries, packet capture, incident runbook, evidence handling | [week4](docs/weekly/week4_monitoring_ir.md) |

## Repository layout

```
iac/            CloudFormation templates: five stacks and one optional add-on
app/            Branch Services Portal (Flask) and the directory API
scripts/        Deploy, teardown, tests, VPN setup, incident response
queries/        Detection queries for Athena and DuckDB
tests/          Unit tests (pytest)
docs/           Project documents 01 to 08, weekly deliverables, diagrams
evidence/       Screenshots and test output from the lab sessions
presentation/   Final presentation
```

## System requirements

| Need | Notes |
|---|---|
| AWS Academy Learner Lab or an AWS account | Learner Lab runs in us-east-1. A normal account also works (see below) and uses its free credits |
| A shell with AWS CLI v2 | AWS CloudShell needs no setup. On a laptop: Linux, macOS or WSL |
| Python 3.9 or newer | With `pip install boto3` for the scripts |
| Git and OpenSSL | Already present in CloudShell |
| For local app runs and tests | `pip install -r app/portal/requirements.txt pytest` |

No special hardware is needed. In AWS the project uses at most 9 small instances (t3.micro and one t3.small) and one db.t3.micro database.

## Installation and execution

### 1. Get the code

```bash
git clone https://github.com/halafouadd/Secure-AWS-Network-Architecture.git
cd Secure-AWS-Network-Architecture
```

### 2. Run the app and the tests locally (no AWS needed)

```bash
pip install -r app/portal/requirements.txt pytest
pytest tests -v                          # 34 tests
cd app/portal && python3 app.py          # http://127.0.0.1:8000
```

### 3. Deploy to AWS

Start your Learner Lab, open CloudShell (or paste the lab credentials into your terminal) and run:

```bash
./scripts/week0_service_check.sh                        # shows which services your lab allows
ALERT_EMAIL=you@example.com ./scripts/deploy.sh all      # about 25 minutes
python3 scripts/configure_vpn.py                         # finishes the office VPN
```

Confirm the email from AWS Notifications so alarms can reach you. The script prints the portal address.

#### Running on a new AWS account ("Sign up for AWS", 2025 and later)

New accounts sit in an organization managed by AWS. Its service control policy allows regional
services (EC2, CloudFormation, RDS ...) only in the account's **project Region**. In us-east-1 you
get errors like `not authorized to perform: cloudformation:DescribeStacks ... with an explicit deny
in a service control policy`. No code can override that, so the scripts adapt instead:

* `scripts/lib/region.sh` and `scripts/lib/aws.py` find the Region that works (or use `DEPI_REGION`).
* When LabRole and LabInstanceProfile do not exist, the stacks create two small roles of their own.
* Transit Gateway and Site-to-Site VPN are not offered on these accounts, so `HUB_MODE` becomes
  `transit` (strongSwan) automatically. For remote access use `ENABLE_OPENVPN=true` (OpenVPN on the NAT instance).
* The CloudFront web ACL must live in us-east-1, where AWS WAF is still allowed. `scripts/cloudfront_waf.py`
  creates it there with the API. If WAF is not allowed, the edge works without it and ModSecurity stays on.

Steps:

1. In the console open **Settings** (top right account menu) and note your project Region.
   Set the spend limit to at least 20 USD for the month (the limit counts usage before credits).
2. Open CloudShell **in that Region**, upload the code and run:

```bash
export DEPI_REGION=eu-central-1                          # your project Region (optional, it is found automatically)
./scripts/week0_service_check.sh
ALERT_EMAIL=you@example.com ENABLE_OPENVPN=true ./scripts/deploy.sh all
python3 scripts/configure_vpn.py
```

Always finish with `./scripts/teardown.sh` and `./scripts/check_billable.sh`.

### 4. Test

```bash
python3 scripts/connectivity_tests.py --alb-locked       # connectivity and segmentation matrix
./scripts/waf_tests.sh https://<cloudfront-domain>       # edge protection, own resources only
python3 scripts/net_inventory.py                         # inventory and open-port audit
python3 scripts/simulate_compromise.py                   # starts the incident exercise
```

### 5. Clean up (every session)

```bash
./scripts/teardown.sh
./scripts/check_billable.sh       # must end with "Nothing billable is left."
```

## Configuration

Settings are environment variables for `scripts/deploy.sh`. Secrets are generated by the script and kept in AWS Systems Manager Parameter Store. None are in this repository.

| Variable | Default | Meaning |
|---|---|---|
| ALERT_EMAIL | none (required for monitoring) | Address for alarm emails |
| HUB_MODE | tgw | `tgw` = Transit Gateway and AWS Site-to-Site VPN. `transit` = free fallback with a Linux router and strongSwan |
| ALB_MODE | open | `open` for Week 1. `locked` once CloudFront exists: the ALB then accepts only CloudFront |
| TEAM_CIDR | none | Your public IP as `x.x.x.x/32` for direct HTTPS tests and the WAF allow list |
| CERT_ARN | none | Certificate from `scripts/make_cert.sh` to add HTTPS on the ALB |
| ENABLE_WAF | true | Attach AWS WAF to CloudFront. ModSecurity on the hosts is always on |
| ENABLE_ROUTE53 | false | Create the lab hosted zone, health check and failover records |
| ENABLE_OPENVPN | false | Open UDP 1194 for the OpenVPN remote-access fallback |

Deploy a single stack by name: `network`, `monitoring`, `app`, `privatelink`, `hybrid` or `edge`.

## Deployed version

Learner Lab sessions end after four hours and we delete billable resources after every session, so there is no permanent public link. The environment is rebuilt from this repository in about 25 minutes. Screenshots and test output from our sessions are in [evidence/](evidence/) and the demo is shown live in the final presentation.

## API

| Method and path | Purpose |
|---|---|
| GET /health | Health check |
| GET /api/branches | List branches |
| GET /api/requests?status=open&page=1 | List requests |
| GET /api/requests/{id} | One request with its history |
| POST /api/requests | Create a request (office or VPN only) |
| PATCH /api/requests/{id} | Change the status (office or VPN only) |
| GET /api/directory | IT contacts through PrivateLink |

Full details with examples and error codes: [Technical Documentation, section 6](docs/07_Technical_Documentation.md).

## Documents

| # | Document |
|---|---|
| 1 | [Project Planning & Management](docs/01_Project_Planning_and_Management.docx) |
| 2 | [Literature Review](docs/02_Literature_Review.docx) |
| 3 | [Requirements Gathering](docs/03_Requirements_Gathering.docx) |
| 4 | [System Analysis & Design](docs/04_System_Analysis_and_Design.docx) |
| 5 | Implementation: this repository |
| 6 | [Testing & Quality Assurance](docs/05_Testing_and_QA.md) |
| 7 | [User Manual](docs/06_User_Manual.md), [Technical Documentation](docs/07_Technical_Documentation.md), [Final Secure Network Report](docs/08_Final_Secure_Network_Report.md), [Presentation](presentation/) |

## How we work

- **Branches:** `main` is stable, `develop` collects finished work and each task gets a `feature/<area>-<task>` branch.
- **Pull requests:** every change is reviewed by one other member before it is merged.
- **CI:** GitHub Actions runs the unit tests, cfn-lint, shellcheck and gitleaks on every push. Nothing is deployed from CI because lab credentials expire with each session.
- **Rules:** no credentials or `.ovpn` files in Git, tests only against our own resources and teardown at the end of every session.

## Team

| Member | Technical stream |
|---|---|
| Member 1 [Name] | VPC, routing, NAT, NACLs, security groups, peering, Route 53 |
| Member 2 [Name] | App hosts, ALB, RDS, SSM, endpoints, PrivateLink |
| Member 3 [Name] | Office site, hub, Site-to-Site VPN, segmentation tests |
| Member 4 [Name] | CloudFront, WAF, remote-access VPN, attack tests |
| Member 5 [Name] | Flow Logs, alarms, detection queries, incident response |

## Licence

MIT, see [LICENSE](LICENSE). All third-party software is open source. The list with licences is in the [Technical Documentation, section 8](docs/07_Technical_Documentation.md).
