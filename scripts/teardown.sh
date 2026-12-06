#!/usr/bin/env bash
# Delete the project stacks in reverse order so nothing billable is left running.
#
#   ./scripts/teardown.sh            delete everything (evidence is downloaded first)
#   ./scripts/teardown.sh edge       delete one stack: edge | hybrid | privatelink | app | monitoring | network
#
# Run this at the end of every lab session, then run ./scripts/check_billable.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

source scripts/lib/region.sh   # finds the allowed Region (see the file for why)
PREFIX=depi-p2
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
exists() { aws cloudformation describe-stacks --stack-name "${PREFIX}-$1" >/dev/null 2>&1; }

# Remove every object and every old version, otherwise CloudFormation cannot delete the bucket.
empty_bucket() {
  aws s3api head-bucket --bucket "$1" 2>/dev/null || return 0
  log "emptying s3://$1"
  python3 - "$1" <<'PY'
import sys
import boto3
bucket = boto3.resource("s3").Bucket(sys.argv[1])
bucket.object_versions.delete()
bucket.objects.delete()
PY
}

delete_stack() {
  exists "$1" || { log "${PREFIX}-$1 not found, skipping"; return 0; }
  log "deleting ${PREFIX}-$1"
  aws cloudformation delete-stack --stack-name "${PREFIX}-$1"
  aws cloudformation wait stack-delete-complete --stack-name "${PREFIX}-$1"
}

teardown_edge() {
  empty_bucket "${PREFIX}-static-${ACCOUNT}"
  empty_bucket "aws-waf-logs-${PREFIX}-${ACCOUNT}"
  delete_stack edge
  # web ACL created by deploy.sh in us-east-1 when the project Region is elsewhere
  if [ "$REGION" != us-east-1 ]; then python3 scripts/cloudfront_waf.py delete || true; fi
}
teardown_hybrid()      { delete_stack hybrid; }
teardown_privatelink() { aws ssm delete-parameter --name /depi-p2/app/directory_url >/dev/null 2>&1 || true; delete_stack privatelink; }
teardown_app()         { delete_stack app; }
teardown_monitoring() {
  if aws s3api head-bucket --bucket "${PREFIX}-evidence-${ACCOUNT}" 2>/dev/null; then
    log "saving evidence to evidence/s3-evidence before the bucket is deleted"
    aws s3 sync "s3://${PREFIX}-evidence-${ACCOUNT}" evidence/s3-evidence >/dev/null
  fi
  empty_bucket "${PREFIX}-evidence-${ACCOUNT}"
  empty_bucket "${PREFIX}-logs-${ACCOUNT}"
  delete_stack monitoring
}
teardown_network()     { delete_stack network-core; }

case "${1:-all}" in
  edge)        teardown_edge ;;
  hybrid)      teardown_hybrid ;;
  privatelink) teardown_privatelink ;;
  app)         teardown_app ;;
  monitoring)  teardown_monitoring ;;
  network)     teardown_network ;;
  all)
    teardown_edge; teardown_hybrid; teardown_privatelink; teardown_app; teardown_monitoring; teardown_network
    empty_bucket "${PREFIX}-artifacts-${ACCOUNT}"
    aws s3 rb "s3://${PREFIX}-artifacts-${ACCOUNT}" 2>/dev/null || true
    ;;
  *) sed -n '2,7p' "$0"; exit 1 ;;
esac
log "teardown finished. Run ./scripts/check_billable.sh to confirm nothing is left."
