#!/usr/bin/env bash
# End-of-session checklist: lists resources that keep using credits after the session ends.
# An empty list under every heading means the account is clean.
set -uo pipefail
source "$(dirname "$0")/lib/region.sh"   # finds the allowed Region

show() {  # show <title> <aws cli command...>
  local title=$1; shift
  local result
  result=$("$@" --output text 2>/dev/null)
  if [ -n "$result" ] && [ "$result" != "None" ]; then
    echo "LEFT RUNNING - $title:"; echo "$result" | sed 's/^/    /'; FOUND=1
  else
    echo "clean        - $title"
  fi
}
FOUND=0
show "NAT Gateways"            aws ec2 describe-nat-gateways --filter Name=state,Values=available,pending --query 'NatGateways[].NatGatewayId'
show "Load balancers"          aws elbv2 describe-load-balancers --query 'LoadBalancers[].LoadBalancerName'
show "RDS instances"           aws rds describe-db-instances --query 'DBInstances[].DBInstanceIdentifier'
show "Interface endpoints"     aws ec2 describe-vpc-endpoints --filters Name=vpc-endpoint-type,Values=Interface --query 'VpcEndpoints[].VpcEndpointId'
show "Transit Gateways"        aws ec2 describe-transit-gateways --filters Name=state,Values=available,pending --query 'TransitGateways[].TransitGatewayId'
show "VPN connections"         aws ec2 describe-vpn-connections --filters Name=state,Values=available,pending --query 'VpnConnections[].VpnConnectionId'
show "Client VPN endpoints"    aws ec2 describe-client-vpn-endpoints --query 'ClientVpnEndpoints[].ClientVpnEndpointId'
show "Traffic Mirror sessions" aws ec2 describe-traffic-mirror-sessions --query 'TrafficMirrorSessions[].TrafficMirrorSessionId'
show "Elastic IPs"             aws ec2 describe-addresses --query 'Addresses[].PublicIp'
show "Running instances"       aws ec2 describe-instances --filters Name=instance-state-name,Values=running,pending --query 'Reservations[].Instances[].InstanceId'
show "WAF web ACLs"            aws wafv2 list-web-acls --scope CLOUDFRONT --region us-east-1 --query 'WebACLs[].Name'
show "CloudFront distributions" aws cloudfront list-distributions --query 'DistributionList.Items[].Id'
show "Route 53 hosted zones"   aws route53 list-hosted-zones --query 'HostedZones[].Name'
show "EBS snapshots (evidence)" aws ec2 describe-snapshots --owner-ids self --query 'Snapshots[].SnapshotId'
echo
if [ "$FOUND" = 1 ]; then
  echo "Something is still running. Delete it or run ./scripts/teardown.sh."
  exit 1
fi
echo "Nothing billable is left."
