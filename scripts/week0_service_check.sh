#!/usr/bin/env bash
# Week 0 check: does this Learner Lab allow the services that have a free fallback in our design?
# EC2 calls use --dry-run, so nothing is created and nothing is billed.
set -uo pipefail
source "$(dirname "$0")/lib/region.sh"   # finds the allowed Region

dry_run() {  # dry_run <service name> <fallback> <aws cli command...>
  local name=$1 fallback=$2; shift 2
  local result
  result=$("$@" --dry-run 2>&1)
  if echo "$result" | grep -q DryRunOperation; then
    echo "ALLOWED   $name"
  elif echo "$result" | grep -q -E "UnauthorizedOperation|AccessDenied|not authorized"; then
    echo "BLOCKED   $name  -> use the fallback: $fallback"
  else
    echo "UNCLEAR   $name  -> $(echo "$result" | tail -1 | cut -c1-110)"
  fi
}
can_list() {  # weaker check for services without --dry-run
  local name=$1 fallback=$2; shift 2
  if "$@" >/dev/null 2>&1; then echo "READABLE  $name (list call works, creation is confirmed at first deploy)"
  else echo "BLOCKED   $name  -> use the fallback: $fallback"; fi
}

dry_run "Transit Gateway"      "HUB_MODE=transit (Linux router)"  aws ec2 create-transit-gateway
dry_run "Customer gateway (Site-to-Site VPN)" "HUB_MODE=transit (strongSwan on both ends)" \
        aws ec2 create-customer-gateway --type ipsec.1 --bgp-asn 65000 --ip-address 198.51.100.10
dry_run "Client VPN endpoint"  "OpenVPN on the NAT instance (scripts/setup_openvpn.py)" \
        aws ec2 create-client-vpn-endpoint --client-cidr-block 10.100.0.0/22 \
        --server-certificate-arn arn:aws:acm:${REGION}:111122223333:certificate/00000000-0000-0000-0000-000000000000 \
        --authentication-options Type=certificate-authentication,MutualAuthentication={ClientRootCertificateChainArn=arn:aws:acm:${REGION}:111122223333:certificate/00000000-0000-0000-0000-000000000000} \
        --connection-log-options Enabled=false
dry_run "Traffic Mirroring"    "tcpdump on the host" aws ec2 create-traffic-mirror-filter
can_list "AWS WAF (CloudFront scope)" "ENABLE_WAF=false (ModSecurity on the hosts)" aws wafv2 list-web-acls --scope CLOUDFRONT
can_list "Athena"              "DuckDB on a laptop (queries/duckdb_setup.sql)" aws athena list-work-groups
can_list "Route 53"            "skip ENABLE_ROUTE53 and keep the design document" aws route53 list-hosted-zones
can_list "CloudFront"          "use the ALB URL directly" aws cloudfront list-distributions
echo
if [ "$LEARNER_LAB" = false ]; then
  echo "Not a Learner Lab account. On accounts made with 'Sign up for AWS (new)', Transit Gateway,"
  echo "Site-to-Site VPN and Client VPN are not supported: deploy.sh then uses the free strongSwan hub"
  echo "(HUB_MODE=transit) and OpenVPN automatically. Check your spend limit in AWS Settings too."
fi
echo "Credits: check the balance shown on the Learner Lab page and note it in your session notes."
