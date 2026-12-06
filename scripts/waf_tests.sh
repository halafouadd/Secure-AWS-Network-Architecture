#!/usr/bin/env bash
# Edge protection tests (FR-EDGE-09, KPI S5). Run ONLY against your own CloudFront URL.
#
#   ./scripts/waf_tests.sh https://dxxxxxxxx.cloudfront.net          attack payload tests
#   ./scripts/waf_tests.sh https://dxxxxxxxx.cloudfront.net --rate   also test the rate limit (350 requests)
#
# Each attack request should be answered with 403. KPI S5 is met at 95 % or more.
set -uo pipefail
BASE=${1:?Usage: waf_tests.sh https://<your-cloudfront-domain> [--rate]}
UA="Mozilla/5.0 (DEPI-P2 edge test)"
PASS=0; TOTAL=0; BLOCKED=0; ATTACKS=0

check() {  # check <name> <expected code> <is attack: yes|no> <curl args...>
  local name=$1 expected=$2 attack=$3; shift 3
  local code
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "$@")
  TOTAL=$((TOTAL + 1))
  [ "$attack" = yes ] && ATTACKS=$((ATTACKS + 1))
  if [ "$code" = "$expected" ]; then
    PASS=$((PASS + 1)); [ "$attack" = yes ] && BLOCKED=$((BLOCKED + 1))
    printf '| %-34s | %s | %s | PASS |\n' "$name" "$expected" "$code"
  else
    printf '| %-34s | %s | %s | FAIL |\n' "$name" "$expected" "$code"
  fi
}

echo "Edge tests against $BASE at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "| Test | Expected | Got | Result |"
echo "|---|---|---|---|"
check "Normal home page"                 200 no  -A "$UA" "$BASE/"
check "Normal API read"                  200 no  -A "$UA" "$BASE/api/requests"
check "Static file from S3"              200 no  -A "$UA" "$BASE/static/portal.css"
check "SQL injection in query"           403 yes -A "$UA" "$BASE/api/requests?status=%27%20OR%201%3D1--"
check "SQL injection UNION SELECT"       403 yes -A "$UA" "$BASE/api/requests?status=1%20UNION%20SELECT%20password%20FROM%20users"
check "Cross-site scripting in query"    403 yes -A "$UA" "$BASE/requests?status=%3Cscript%3Ealert(1)%3C/script%3E"
check "Cross-site scripting in body"     403 yes -A "$UA" -X POST -H "Content-Type: application/json" \
                                                 -d '{"branch_id":1,"title":"<script>alert(1)</script>"}' "$BASE/api/requests"
check "Path traversal"                   403 yes -A "$UA" --path-as-is "$BASE/../../etc/passwd"
check "Log4j style input"                403 yes -A "$UA" -H 'X-Api-Version: ${jndi:ldap://127.0.0.1/a}' "$BASE/"
check "Scanner user agent (sqlmap)"      403 yes -A "sqlmap/1.7" "$BASE/"
check "Missing user agent"               403 yes -A "" "$BASE/"
check "External write to the API"        403 yes -A "$UA" -X POST -H "Content-Type: application/json" \
                                                 -d '{"branch_id":1,"title":"From outside"}' "$BASE/api/requests"

if [ "${2:-}" = "--rate" ]; then
  echo; echo "Rate limit test: 350 requests, the limit is 300 in 5 minutes..."
  LIMITED=0
  for _ in $(seq 1 350); do
    code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' -A "$UA" "$BASE/health")
    [ "$code" = 429 ] && LIMITED=$((LIMITED + 1))
  done
  # AWS WAF counts in 30 second steps, so blocking can start a little after request 300.
  for _ in $(seq 1 40); do
    code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' -A "$UA" "$BASE/health")
    [ "$code" = 429 ] && LIMITED=$((LIMITED + 1)); sleep 1
  done
  TOTAL=$((TOTAL + 1)); ATTACKS=$((ATTACKS + 1))
  if [ "$LIMITED" -gt 0 ]; then PASS=$((PASS + 1)); BLOCKED=$((BLOCKED + 1)); echo "| Rate limit | 429 seen | $LIMITED x 429 | PASS |"
  else echo "| Rate limit | 429 seen | none | FAIL |"; fi
fi

echo
echo "Tests passed: $PASS of $TOTAL"
echo "Attack requests blocked: $BLOCKED of $ATTACKS ($((BLOCKED * 100 / ATTACKS)) %)  target: 95 % or more"
