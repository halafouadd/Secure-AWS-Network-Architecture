# Sourced by the project scripts. Finds the AWS Region this account may use and exports it.
#
# Why: accounts made with "Sign up for AWS (new)" (Builder ID, projects, spend limit) sit in an
# AWS-managed organization. Its service control policy allows regional services (EC2,
# CloudFormation, RDS ...) only in the project's Region. us-east-1 allows global services only,
# so running there fails with "explicit deny in a service control policy".
# AWS Academy Learner Lab allows us-east-1, so it keeps working as before.
#
# Order: DEPI_REGION if you set it, then the shell's Region, then a quick probe of the
# standard Regions. The result is exported as AWS_REGION and AWS_DEFAULT_REGION.
#
# After this file is sourced:
#   REGION        the Region to deploy into
#   LEARNER_LAB   true when the Learner Lab roles (LabRole, LabInstanceProfile) exist

_region_works() {  # EC2 and CloudFormation are the two services every stack needs
  aws ec2 describe-availability-zones --region "$1" --query 'AvailabilityZones[0].ZoneName' --output text >/dev/null 2>&1 &&
  aws cloudformation list-stacks --region "$1" --max-items 1 >/dev/null 2>&1
}

_find_region() {
  if [ -n "${DEPI_REGION:-}" ]; then echo "$DEPI_REGION"; return 0; fi
  local current="${AWS_REGION:-${AWS_DEFAULT_REGION:-$(aws configure get region 2>/dev/null)}}"
  if [ -n "$current" ] && _region_works "$current"; then echo "$current"; return 0; fi
  local tmp candidates
  tmp=$(mktemp -d)
  # Regions that are on by default in every account (opt-in Regions are not available to new-sign-up accounts).
  candidates="us-east-2 eu-north-1 eu-central-1 eu-west-1 eu-west-2 eu-west-3 ap-southeast-2 ap-southeast-1
              ap-northeast-1 ap-northeast-2 ap-northeast-3 ap-south-1 ca-central-1 sa-east-1 us-west-1 us-east-1 us-west-2"
  for r in $candidates; do
    ( _region_works "$r" && touch "$tmp/$r" ) &
  done
  wait
  for r in $candidates; do
    if [ -e "$tmp/$r" ]; then rm -rf "$tmp"; echo "$r"; return 0; fi
  done
  rm -rf "$tmp"
  return 1
}

if ! REGION=$(_find_region); then
  echo "Could not find a Region where this account may use EC2 and CloudFormation." >&2
  echo "Find your project's Region in the console (AWS Settings) and run: export DEPI_REGION=<region>" >&2
  exit 1
fi
export REGION AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"

if aws iam get-instance-profile --instance-profile-name LabInstanceProfile >/dev/null 2>&1; then
  LEARNER_LAB=true
else
  LEARNER_LAB=false
fi
export LEARNER_LAB
echo "[region] using ${REGION} (Learner Lab roles found: ${LEARNER_LAB})" >&2
