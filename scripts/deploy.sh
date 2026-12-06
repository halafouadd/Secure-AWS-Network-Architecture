#!/usr/bin/env bash
# Deploy one stack or all of them. Works in AWS Academy Learner Lab and in a normal AWS
# account, including accounts made with "Sign up for AWS (new)" (see scripts/lib/region.sh).
#
#   ALERT_EMAIL=you@example.com ./scripts/deploy.sh all
#   ./scripts/deploy.sh network | monitoring | app | privatelink | hybrid | edge
#
# Optional settings (environment variables):
#   DEPI_REGION=eu-north-1     Region to use (default: found automatically)
#   HUB_MODE=tgw|transit       hub type (default tgw in Learner Lab, transit elsewhere: new-sign-up
#                              accounts do not support Transit Gateway or Site-to-Site VPN)
#   ALB_MODE=open|locked       open for Week 1, locked after CloudFront exists (default open)
#   TEAM_CIDR=1.2.3.4/32       your public IP, used for direct HTTPS tests and the WAF allow list
#   CERT_ARN=arn:aws:acm:...   self-signed certificate from scripts/make_cert.sh (adds HTTPS on the ALB)
#   ENABLE_WAF=true|false      attach AWS WAF to CloudFront (default true)
#   ENABLE_ROUTE53=true|false  create the lab hosted zone and failover records (default false)
#   ENABLE_OPENVPN=true|false  open UDP 1194 for the OpenVPN fallback (default false)
#
# In Learner Lab no IAM roles are created (LabRole and LabInstanceProfile are used).
# In other accounts the stacks create two small roles of their own.
set -euo pipefail
cd "$(dirname "$0")/.."

source scripts/lib/region.sh   # finds the allowed Region (see the file for why)
PREFIX=depi-p2
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
ARTIFACTS="${PREFIX}-artifacts-${ACCOUNT}"
TAGS=(Project=DEPI-P2 "Owner=${OWNER:-team}" Environment=lab)

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

# Create a random SecureString parameter once. Secrets never live in the repo.
ensure_secret() {
  if ! aws ssm get-parameter --name "$1" >/dev/null 2>&1; then
    aws ssm put-parameter --name "$1" --type SecureString --value "$(openssl rand -hex 16)" >/dev/null
    log "created secret $1"
  fi
}
secret() { aws ssm get-parameter --name "$1" --with-decryption --query Parameter.Value --output text; }
output() { aws cloudformation describe-stacks --stack-name "${PREFIX}-$1" \
             --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text 2>/dev/null || true; }

cfn() {  # cfn <stack> <template> [Key=Value ...]
  local stack=$1 template=$2; shift 2
  log "deploying ${PREFIX}-${stack}"
  local args=(--stack-name "${PREFIX}-${stack}" --template-file "iac/${template}" --tags "${TAGS[@]}"
              --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset)
  if [ $# -gt 0 ]; then args+=(--parameter-overrides "$@"); fi
  aws cloudformation deploy "${args[@]}"
}

upload_artifacts() {
  aws s3api head-bucket --bucket "$ARTIFACTS" 2>/dev/null || aws s3 mb "s3://${ARTIFACTS}" >/dev/null
  aws s3api put-public-access-block --bucket "$ARTIFACTS" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3 sync app/portal "s3://${ARTIFACTS}/portal" --delete --exclude "__pycache__/*" --exclude "*.db" >/dev/null
  aws s3 sync app/directory_api "s3://${ARTIFACTS}/directory_api" --delete --exclude "__pycache__/*" >/dev/null
}

deploy_network() {
  local prefix_list
  prefix_list=$(aws ec2 describe-managed-prefix-lists \
    --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing \
    --query 'PrefixLists[0].PrefixListId' --output text)
  cfn network-core 01-network-core.yaml \
    "AlbMode=${ALB_MODE:-open}" "CloudFrontPrefixListId=${prefix_list}" \
    "TeamCidr=${TEAM_CIDR:-0.0.0.0/0}" "EnableOpenVpn=${ENABLE_OPENVPN:-false}" \
    "InstanceProfileName=$([ "$LEARNER_LAB" = true ] && echo LabInstanceProfile)"
}

deploy_monitoring() {
  : "${ALERT_EMAIL:?Set ALERT_EMAIL to the address that should receive alarm emails}"
  cfn monitoring 02-monitoring.yaml "AlertEmail=${ALERT_EMAIL}" \
    "EnableCloudWatchFlowLogs=${ENABLE_CW_FLOW_LOGS:-true}" \
    "FlowLogsRoleArn=$([ "$LEARNER_LAB" = true ] && echo "arn:aws:iam::${ACCOUNT}:role/LabRole")"
}

deploy_app() {
  ensure_secret /depi-p2/db/master_password
  ensure_secret /depi-p2/db/app_password
  ensure_secret /depi-p2/edge/origin_secret
  upload_artifacts
  local params=("ArtifactBucket=${ARTIFACTS}" "CertificateArn=${CERT_ARN:-}")
  # The origin secret is enforced only once the ALB is locked to CloudFront.
  if [ "${ALB_MODE:-open}" = locked ]; then
    params+=("OriginVerifySecret=$(secret /depi-p2/edge/origin_secret)")
  else
    params+=("OriginVerifySecret=")
  fi
  cfn app 03-app.yaml "${params[@]}"
  log "portal (direct): http://$(output app AlbDnsName)"
}

deploy_privatelink() {
  upload_artifacts
  cfn privatelink 03b-privatelink.yaml "ArtifactBucket=${ARTIFACTS}"
  local url
  url=$(output privatelink DirectoryUrl)
  log "directory API endpoint: ${url}"
  # Tell the running app hosts about the endpoint (new hosts read the parameter at boot).
  aws ssm put-parameter --name /depi-p2/app/directory_url --type String --overwrite --value "$url" >/dev/null
  aws ssm send-command --document-name AWS-RunShellScript \
    --targets Key=tag:Tier,Values=app Key=tag:Project,Values=DEPI-P2 \
    --parameters "commands=[\"sed -i '/^DIRECTORY_URL=/d' /etc/portal.env\",\"echo DIRECTORY_URL=${url} >> /etc/portal.env\",\"systemctl restart portal\"]" >/dev/null
  log "the portal now serves /api/directory through PrivateLink"
}

deploy_hybrid() {
  ensure_secret /depi-p2/vpn/psk
  local hub="${HUB_MODE:-$([ "$LEARNER_LAB" = true ] && echo tgw || echo transit)}"
  log "hub mode: ${hub}"
  cfn hybrid 04-hybrid.yaml "HubMode=${hub}" "VpnPsk=$(secret /depi-p2/vpn/psk)"
  log "now run: python3 scripts/configure_vpn.py"
}

deploy_edge() {
  ensure_secret /depi-p2/edge/origin_secret
  # A CloudFront web ACL must be created in us-east-1. Outside us-east-1 we create it with the API.
  local external_waf=""
  if [ "${ENABLE_WAF:-true}" = true ] && [ "$REGION" != us-east-1 ]; then
    external_waf=$(python3 scripts/cloudfront_waf.py ensure --team-cidr "${TEAM_CIDR:-127.0.0.1/32}")
    log "CloudFront web ACL: ${external_waf:-not available, ModSecurity only}"
  fi
  cfn edge 05-edge.yaml "OriginVerifySecret=$(secret /depi-p2/edge/origin_secret)" \
    "EnableWaf=${ENABLE_WAF:-true}" "EnableRoute53=${ENABLE_ROUTE53:-false}" \
    "TeamIpCidr=${TEAM_CIDR:-127.0.0.1/32}" "ExternalWebAclArn=${external_waf}"
  aws s3 sync app/portal/static "s3://$(output edge StaticBucket)/static" --delete >/dev/null
  log "portal (through CloudFront): https://$(output edge CloudFrontDomain)"
  log "to lock the ALB to CloudFront run: ALB_MODE=locked ./scripts/deploy.sh network && ALB_MODE=locked ./scripts/deploy.sh app"
}

case "${1:-}" in
  network)     deploy_network ;;
  monitoring)  deploy_monitoring ;;
  app)         deploy_app ;;
  privatelink) deploy_privatelink ;;
  hybrid)      deploy_hybrid ;;
  edge)        deploy_edge ;;
  all)
    deploy_network; deploy_monitoring; deploy_app; deploy_hybrid; deploy_edge
    # Final state: the ALB accepts only CloudFront.
    ALB_MODE=locked; deploy_network; deploy_app
    ;;
  *)           sed -n '2,22p' "$0"; exit 1 ;;
esac
log "done. Remember to run ./scripts/teardown.sh before the session ends."
