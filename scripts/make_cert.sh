#!/usr/bin/env bash
# Create a self-signed certificate and import it into ACM for the ALB HTTPS listener.
# We do not buy a domain, so a public certificate is not possible (see the design document).
# The certificate is imported in the same Region as the ALB. Prints the certificate ARN. Use it like this:  CERT_ARN=<arn> ./scripts/deploy.sh app
set -euo pipefail
source "$(dirname "$0")/lib/region.sh"   # finds the allowed Region
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
  -keyout "$WORK/key.pem" -out "$WORK/cert.pem" -subj "/CN=depi-p2-lab.example" 2>/dev/null
aws acm import-certificate --certificate "fileb://$WORK/cert.pem" --private-key "fileb://$WORK/key.pem" \
  --tags Key=Project,Value=DEPI-P2 --query CertificateArn --output text
