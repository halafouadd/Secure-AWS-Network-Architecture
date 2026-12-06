# User Manual

**Project 2:** Secure AWS Network Architecture & Hybrid Connectivity | **Team:** [Team Name]

This manual is for the three kinds of people who use the system: staff who use the portal, the administrator who runs the environment and the security analyst who watches it. Technical details are in the Technical Documentation.

## 1. For portal users (staff)

### 1.1 Open the portal

| You are | Use this address | What you can do |
|---|---|---|
| Anywhere on the internet | `https://<cloudfront-domain>/` (your IT team gives you the exact address) | View requests |
| In the office | `http://10.0.10.25:8080/` | View and create requests |
| Working from home | Connect the company VPN first, then `http://10.0.10.25:8080/` | View and create requests |

Changes are accepted only from the office network or the VPN. This is on purpose: it keeps people outside the company from adding or changing requests.

### 1.2 View requests

1. Open the portal. The home page shows how many requests are open, in progress, resolved and closed.
2. Choose **Requests** in the top menu.
3. Use the **Status** filter and press **Apply** to see only one kind of request.

### 1.3 Create a request

1. Go to **Requests**.
2. In **New request**, choose your branch, type a short title, choose a priority and describe the problem.
3. Press **Submit request**. The new request appears at the top of the list with the status *open*.

| Field | Rule |
|---|---|
| Title | 3 to 120 characters |
| Priority | Low, medium or high |
| Description | Optional, up to 2000 characters |

### 1.4 What the status means

| Status | Meaning |
|---|---|
| open | Waiting for IT |
| in progress | IT is working on it |
| resolved | IT fixed it and waits for your confirmation |
| closed | Finished |
| rejected | Duplicate or not a valid request |

A request moves open → in progress → resolved → closed. A resolved request can be reopened.

### 1.5 If something goes wrong

| You see | What it means | What to do |
|---|---|---|
| **Request blocked** page | The firewall stopped the request, or you tried to make a change from outside the office or VPN | Connect to the VPN and try again. If it still happens, tell IT the time shown on the page |
| **We'll be right back** page | The portal is temporarily down | Wait a few minutes. For urgent issues call the IT desk |
| "Title must be between 3 and 120 characters" or a similar message | A field is not valid | Fix the field and submit again |
| A message with a reference such as `(reference 9c1e7a42)` | An error happened on our side | Send the reference to IT. It lets them find the exact request in the logs |

### 1.6 Connect to the VPN (remote staff)

1. Install **OpenVPN Connect** (free) on your computer.
2. Import the `client1.ovpn` file that IT sent you. Keep this file private. It contains your personal key.
3. Press **Connect**. When it shows connected, open `http://10.0.10.25:8080/`.
4. Disconnect when you finish.

Through the VPN you can reach the portal only. Other company systems are not reachable, by design.

## 2. For the administrator

### 2.1 What you need

| Item | Notes |
|---|---|
| AWS Academy Learner Lab session | Start the lab and wait for the green light. Region us-east-1 |
| A shell with the AWS CLI | AWS CloudShell works without any setup. On a laptop, install AWS CLI v2 and paste the session credentials from the lab page |
| Git, Python 3.9 or newer, `pip install boto3` | CloudShell already has them |
| This repository | `git clone https://github.com/halafouadd/Secure-AWS-Network-Architecture.git` |

### 2.2 Start the environment

```bash
./scripts/week0_service_check.sh                         # once: shows which services the lab allows
ALERT_EMAIL=you@example.com ./scripts/deploy.sh all       # about 25 minutes
python3 scripts/configure_vpn.py                          # finishes the office VPN
```

Confirm the email from AWS Notifications, otherwise alarms cannot reach you. The script prints the portal addresses when it finishes.

To use the free hub instead of Transit Gateway, add `HUB_MODE=transit`. To deploy one part only, name it: `network`, `monitoring`, `app`, `privatelink`, `hybrid` or `edge`.

### 2.3 Daily tasks

| Task | Command |
|---|---|
| Open a shell on a private host (no SSH) | `aws ssm start-session --target <instance-id>` |
| Check the network tests | `python3 scripts/connectivity_tests.py` |
| Check for open admin ports | `python3 scripts/net_inventory.py` |
| Check the tunnel | On the office gateway: `sudo ipsec status` |
| See the app log on a host | `sudo journalctl -u portal -n 50` |
| See what the host WAF blocked | `sudo docker logs waf --tail 50` |
| Give a remote user VPN access | `ENABLE_OPENVPN=true ./scripts/deploy.sh network` then `python3 scripts/setup_openvpn.py` |
| Lock the ALB to CloudFront | `ALB_MODE=locked ./scripts/deploy.sh network && ALB_MODE=locked ./scripts/deploy.sh app` |

### 2.4 End of every session

```bash
./scripts/teardown.sh          # deletes all stacks, downloads the evidence first
./scripts/check_billable.sh    # must end with "Nothing billable is left."
```

Learner Lab stops EC2 instances when the session ends, but load balancers, the database, endpoints, the Transit Gateway and the VPN keep using credits. Always run the teardown.

### 2.5 Common problems

| Problem | Likely cause | Fix |
|---|---|---|
| A stack fails with "not authorized" | The lab blocks that service | Use the fallback from the Week 0 check (`HUB_MODE=transit`, `ENABLE_WAF=false`) |
| ALB targets are unhealthy | The host is still installing (first 5 minutes) or the NAT instance was not ready | `aws ssm start-session`, then `sudo cat /var/log/portal-setup.log` |
| Tunnel does not come up | Session restarted and addresses changed | Run `python3 scripts/configure_vpn.py` again |
| After a new lab session everything is stopped | Learner Lab stopped the instances | Start them from the console, wait 3 minutes and rerun `configure_vpn.py` |
| `deploy.sh` says credentials expired | The 4 hour session ended | Start the lab again and paste the new credentials |

## 3. For the security analyst

### 3.1 Watch

Open CloudWatch → Dashboards → **DEPI-P2-NetOps**. It shows requests and errors on the load balancer, response time against the 500 ms target, rejected traffic from the app hosts and the alarm states.

### 3.2 When an alarm email arrives

1. Note the time.
2. Open Athena, choose workgroup `depi-p2` and database `depi_p2_logs`.
3. Paste `queries/det04_rejected_from_app_tier.sql`, set today's date and run it. It shows which host is the source.
4. Follow the runbook in `docs/weekly/week4_monitoring_ir.md`. The three commands are:

```bash
python3 scripts/ir_respond.py isolate --instance <id> --incident IR-2026-001 --handler "<your name>"
python3 scripts/ir_respond.py add-evidence --incident IR-2026-001 --handler "<your name>" <files>
python3 scripts/ir_respond.py replace --instance <id>
```

### 3.3 Investigate without Athena

Download the logs and use DuckDB on your laptop. The steps are in `queries/README.md`. The same query files work.
