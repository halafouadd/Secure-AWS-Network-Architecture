# Week 3: Edge Security, WAF, DDoS and Content Delivery

**Owners:** Member 4 (edge and tests), Member 1 (Route 53), Member 2 (ALB origin) | **Stack:** `05-edge.yaml`

Booklet deliverables covered here: CloudFront + S3 lab, WAF rule set, DDoS mitigation plan, edge architecture and the Route 53/health check design.

## 1. Edge architecture

![Web request sequence](../diagrams/seq_web.png)

Users only ever talk to CloudFront over HTTPS. CloudFront has two origins:

| Path | Origin | Protection |
|---|---|---|
| `/static/*` | Private S3 bucket | Origin Access Control. The bucket policy trusts only our distribution and Block Public Access is on |
| everything else | The ALB | The ALB security group accepts HTTP only from the CloudFront prefix list, and the listener forwards only requests that carry the secret `X-Origin-Verify` header |

We do not buy a domain, so there is no public certificate for the ALB. Users get HTTPS from the default `*.cloudfront.net` certificate and CloudFront reaches the ALB over HTTP inside AWS. In production we would use our own domain, an ACM certificate and HTTPS to the origin.

## 2. CloudFront + S3 lab

```bash
./scripts/deploy.sh edge                                   # creates bucket, OAC, distribution, WAF
ALB_MODE=locked ./scripts/deploy.sh network                # ALB accepts HTTP only from CloudFront
ALB_MODE=locked ./scripts/deploy.sh app                    # ALB requires the origin header
```

| Check | Command | Expected |
|---|---|---|
| Site through CloudFront | `curl -I https://<cloudfront-domain>/` | 200 |
| Static file is cached | Run `curl -I https://<cloudfront-domain>/static/portal.css` twice | Second answer has `x-cache: Hit from cloudfront` |
| S3 cannot be bypassed | `curl -I https://depi-p2-static-<account>.s3.amazonaws.com/static/portal.css` | 403 (CT-13) |
| ALB cannot be bypassed | `curl -m 5 http://<alb-dns>/` | Times out (CT-05) |
| HTTP is upgraded | `curl -I http://<cloudfront-domain>/` | 301 to https |

## 3. WAF rule set

| Priority | Rule | Type | Action |
|---|---|---|---|
| 10 | AWSManagedRulesCommonRuleSet | AWS managed | Block |
| 20 | AWSManagedRulesSQLiRuleSet | AWS managed | Block |
| 30 | AWSManagedRulesKnownBadInputsRuleSet | AWS managed | Block |
| 40 | depi-p2-block-external-writes | Custom: POST or PATCH on `/api/` from an address that is not in the team IP set | Block |
| 50 | depi-p2-rate-limit | Rate-based: more than 300 requests in 5 minutes from one IP | Block with 429 |

Blocked requests get our block page (`/static/blocked.html`) through a CloudFront custom error response. It shows the time and no technical details. WAF logs go to the bucket `aws-waf-logs-depi-p2-<account>` and can be queried with `queries/waf01_blocked_requests.sql`.

**Tuning.** For a first session, change the managed groups to count mode (`OverrideAction: {Count: {}}` in the template), browse the portal normally and check that no normal request is counted. Then switch back to block.

**Second layer and free fallback.** ModSecurity with the OWASP Core Rule Set runs on both app hosts all the time. When the AWS WAF is detached to save credits (`ENABLE_WAF=false ./scripts/deploy.sh edge`), the same attack tests are still blocked on the host.

**Test.** Only against our own distribution:

```bash
./scripts/waf_tests.sh https://<cloudfront-domain>          # 3 normal requests, 9 attack requests
./scripts/waf_tests.sh https://<cloudfront-domain> --rate   # adds the rate limit test
```

| Result to record | Target | Measured |
|---|---|---|
| Attack requests blocked (KPI S5) | 95 % or more | |
| Normal requests allowed | 3 of 3 | |
| Rate limit triggers | 429 seen | |

## 4. DDoS mitigation plan

| Layer | Threat | What protects us | Our action during an attack |
|---|---|---|---|
| Network and transport (L3/L4) | SYN floods, UDP reflection | AWS Shield Standard, automatic and free on CloudFront, Route 53 and ALB | None needed. Watch CloudFront and ALB metrics |
| Application (L7) | HTTP floods, slow requests | CloudFront absorbs and caches, WAF rate-based rule, managed rule groups | Lower the rate limit, add a rule for the attack pattern, block countries if the business allows it |
| Origin | Direct attack on the ALB or hosts | ALB reachable only from CloudFront, app hosts private, no public IPs | Confirm CT-05 still passes |
| Capacity | Legitimate traffic peak during an attack | Two app hosts in two AZs. Production design: Auto Scaling group | Scale out (production) |
| DNS | DNS query floods | Route 53 is a global anycast service covered by Shield Standard | None needed |

**Response steps.** (1) The on-call member confirms the attack from the dashboard: request count, 5xx and WAF blocked requests. (2) Check the top client IPs and URIs in the WAF sampled requests. (3) Tighten the rate rule or add a custom block rule. (4) If the origin is overloaded, CloudFront serves the maintenance page. (5) After the attack, export the WAF logs, write down the timeline and review the rules.

**Shield Advanced (concept).** It is a paid subscription with a long commitment, so we do not enable it. For a business-critical site it adds the Shield Response Team, automatic application layer mitigation, cost protection for scaling during an attack and detailed attack reports. Our design would attach it to the CloudFront distribution and the ALB.

We do not run any load or DDoS simulation. It is not allowed by the AWS testing policy without approval, and the rate limit test above (350 slow requests) is enough to show the control.

## 5. Firewall Manager (concept)

Firewall Manager needs AWS Organizations, which a Learner Lab account does not have. In a company with many accounts it would be used like this:

| Policy | Scope | Effect |
|---|---|---|
| WAF policy | Every CloudFront distribution and ALB in the organisation | Our three managed rule groups and the rate rule are attached automatically, even to resources created later |
| Security group audit policy | All accounts | Flags or removes rules that open 22, 3389 or database ports to 0.0.0.0/0 (the same check as our `net_inventory.py`) |
| Shield Advanced policy | Public resources | Enrols them in Shield Advanced |

The security team owns the policies in a delegated administrator account and application teams cannot remove them.

## 6. Route 53 and health check design

| Item | Design |
|---|---|
| Hosted zone | Public zone `depi-p2-lab.example`. The name is not registered, so we query the zone's own name servers with `dig` |
| Health check | HTTPS `GET /health` through the CloudFront domain every 30 seconds, failure threshold 3. It tests the whole path: edge, ALB, app and database |
| Primary record | `portal.depi-p2-lab.example` alias to the ALB, failover PRIMARY, tied to the health check |
| Secondary record | Same name, alias to CloudFront, failover SECONDARY. CloudFront shows the maintenance page from S3 when the origin is down |

```bash
ENABLE_ROUTE53=true ./scripts/deploy.sh edge
NS=$(aws cloudformation describe-stacks --stack-name depi-p2-edge --query "Stacks[0].Outputs[?OutputKey=='NameServers'].OutputValue" --output text | cut -d' ' -f1)
dig +short portal.depi-p2-lab.example @$NS        # ALB addresses
# stop the portal service on both app hosts (sudo systemctl stop portal), wait about 2 minutes
dig +short portal.depi-p2-lab.example @$NS        # now CloudFront addresses
```

| Result to record | Target | Measured |
|---|---|---|
| Time from stopping the app to the DNS answer changing (KPI N7) | Under 3 minutes | |
| Maintenance page shown through CloudFront while the app is down | Yes | |

A hosted zone is charged per month, not per hour. Delete it in the same session (`ENABLE_ROUTE53=false ./scripts/deploy.sh edge`).

## 7. CloudFront and Global Accelerator compared

| | CloudFront | Global Accelerator |
|---|---|---|
| Works at | Layer 7 (HTTP and HTTPS) | Layer 4 (TCP and UDP) |
| What it does | Caches content at edge locations and terminates TLS there | Gives two static anycast IP addresses and carries traffic over the AWS backbone to the nearest healthy endpoint |
| Caching | Yes | No |
| WAF | Attaches directly | Not on the accelerator. Only on an ALB behind it |
| Best for | Websites, APIs, static and dynamic web content | Non-HTTP workloads (gaming, VoIP, IoT), applications that need fixed IPs, fast regional failover |
| Failover | Origin groups, custom error pages | Health-based routing between regions in seconds |
| Cost for us | Covered by the free allowance at lab volumes | Fixed hourly fee per accelerator, not available on free accounts |

**Our choice:** CloudFront. The portal is a web application, we want caching and a WAF at the edge, and it costs us nothing. Global Accelerator would make sense if we later ran the portal in two regions and needed fixed IPs for firewall allow lists at partner sites.

Evidence to save in `evidence/week3/`: the output of `waf_tests.sh`, the block page in a browser, the WAF sampled requests, the `x-cache` header and the two `dig` answers.
