#!/usr/bin/env python3
"""AWS WAF for CloudFront when the project Region is not us-east-1.

    python3 scripts/cloudfront_waf.py ensure --team-cidr 1.2.3.4/32   # prints the web ACL ARN
    python3 scripts/cloudfront_waf.py delete

AWS requires a web ACL for CloudFront (scope CLOUDFRONT) to be created in us-east-1.
Accounts made with "Sign up for AWS (new)" may not run CloudFormation in us-east-1, but
they may use AWS WAF there. So deploy.sh creates the same web ACL as iac/05-edge.yaml with
the API here and passes its ARN to the edge stack. In Learner Lab (us-east-1) the template
creates it itself and this script is not used.

Rules (same as the template): three AWS managed rule groups, block POST and PATCH to /api/
from outside the team IP set, rate limit of 300 requests per 5 minutes per IP.
Logs go to the CloudWatch log group aws-waf-logs-depi-p2 in us-east-1 (kept 7 days).
If AWS WAF is not allowed, 'ensure' prints nothing and exits 0: the edge stack is then
deployed without AWS WAF and ModSecurity on the app hosts is the WAF layer.
"""
import argparse
import sys

import boto3

WAF_REGION = "us-east-1"
SCOPE = "CLOUDFRONT"
ACL_NAME = "depi-p2-web-acl"
IPSET_NAME = "depi-p2-team-ips"
LOG_GROUP = "aws-waf-logs-depi-p2"


def visibility(metric):
    return {"SampledRequestsEnabled": True, "CloudWatchMetricsEnabled": True, "MetricName": metric}


def managed(name, priority, metric):
    return {"Name": name, "Priority": priority, "OverrideAction": {"None": {}},
            "Statement": {"ManagedRuleGroupStatement": {"VendorName": "AWS", "Name": name}},
            "VisibilityConfig": visibility(metric)}


def method_is(method):
    return {"ByteMatchStatement": {"FieldToMatch": {"Method": {}}, "PositionalConstraint": "EXACTLY",
                                   "SearchString": method.encode(),
                                   "TextTransformations": [{"Priority": 0, "Type": "NONE"}]}}


def build_rules(ipset_arn):
    """The rule list, identical to the WebAcl in iac/05-edge.yaml."""
    return [
        managed("AWSManagedRulesCommonRuleSet", 10, "common"),
        managed("AWSManagedRulesSQLiRuleSet", 20, "sqli"),
        managed("AWSManagedRulesKnownBadInputsRuleSet", 30, "bad-inputs"),
        {"Name": "depi-p2-block-external-writes", "Priority": 40, "Action": {"Block": {}},
         "Statement": {"AndStatement": {"Statements": [
             {"ByteMatchStatement": {"FieldToMatch": {"UriPath": {}}, "PositionalConstraint": "STARTS_WITH",
                                     "SearchString": b"/api/",
                                     "TextTransformations": [{"Priority": 0, "Type": "LOWERCASE"}]}},
             {"OrStatement": {"Statements": [method_is("POST"), method_is("PATCH")]}},
             {"NotStatement": {"Statement": {"IPSetReferenceStatement": {"ARN": ipset_arn}}}},
         ]}},
         "VisibilityConfig": visibility("external-writes")},
        {"Name": "depi-p2-rate-limit", "Priority": 50,
         "Action": {"Block": {"CustomResponse": {"ResponseCode": 429}}},
         "Statement": {"RateBasedStatement": {"Limit": 300, "AggregateKeyType": "IP"}},
         "VisibilityConfig": visibility("rate-limit")},
    ]


def find(items, name):
    return next((item for item in items if item["Name"] == name), None)


def ensure(waf, logs, team_cidr):
    """Create or update the IP set and the web ACL. Returns the web ACL ARN."""
    ipset = find(waf.list_ip_sets(Scope=SCOPE)["IPSets"], IPSET_NAME)
    if ipset:
        token = waf.get_ip_set(Name=IPSET_NAME, Scope=SCOPE, Id=ipset["Id"])["LockToken"]
        waf.update_ip_set(Name=IPSET_NAME, Scope=SCOPE, Id=ipset["Id"], Addresses=[team_cidr], LockToken=token)
        ipset_arn = ipset["ARN"]
    else:
        ipset_arn = waf.create_ip_set(Name=IPSET_NAME, Scope=SCOPE, IPAddressVersion="IPV4",
                                      Addresses=[team_cidr])["Summary"]["ARN"]

    rules = build_rules(ipset_arn)
    acl = find(waf.list_web_acls(Scope=SCOPE)["WebACLs"], ACL_NAME)
    if acl:
        token = waf.get_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=acl["Id"])["LockToken"]
        waf.update_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=acl["Id"], DefaultAction={"Allow": {}}, Rules=rules,
                           VisibilityConfig=visibility(ACL_NAME), LockToken=token)
        acl_arn = acl["ARN"]
    else:
        acl_arn = waf.create_web_acl(Name=ACL_NAME, Scope=SCOPE, DefaultAction={"Allow": {}}, Rules=rules,
                                     VisibilityConfig=visibility(ACL_NAME))["Summary"]["ARN"]

    try:  # logging is useful but not required for the web ACL to work
        try:
            logs.create_log_group(logGroupName=LOG_GROUP)
        except logs.exceptions.ResourceAlreadyExistsException:
            pass
        logs.put_retention_policy(logGroupName=LOG_GROUP, retentionInDays=7)
        account = acl_arn.split(":")[4]
        waf.put_logging_configuration(LoggingConfiguration={
            "ResourceArn": acl_arn,
            "LogDestinationConfigs": [f"arn:aws:logs:{WAF_REGION}:{account}:log-group:{LOG_GROUP}"]})
    except Exception as err:
        print(f"[waf] web ACL works, but logging could not be set up: {err}", file=sys.stderr)
    return acl_arn


def delete(waf, logs):
    """Remove the web ACL, the IP set and the log group. Run after the CloudFront distribution is gone."""
    acl = find(waf.list_web_acls(Scope=SCOPE)["WebACLs"], ACL_NAME)
    if acl:
        try:
            waf.delete_logging_configuration(ResourceArn=acl["ARN"])
        except Exception:
            pass
        token = waf.get_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=acl["Id"])["LockToken"]
        waf.delete_web_acl(Name=ACL_NAME, Scope=SCOPE, Id=acl["Id"], LockToken=token)
        print("[waf] deleted web ACL", file=sys.stderr)
    ipset = find(waf.list_ip_sets(Scope=SCOPE)["IPSets"], IPSET_NAME)
    if ipset:
        token = waf.get_ip_set(Name=IPSET_NAME, Scope=SCOPE, Id=ipset["Id"])["LockToken"]
        waf.delete_ip_set(Name=IPSET_NAME, Scope=SCOPE, Id=ipset["Id"], LockToken=token)
    try:
        logs.delete_log_group(logGroupName=LOG_GROUP)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ens = sub.add_parser("ensure")
    ens.add_argument("--team-cidr", default="127.0.0.1/32")
    sub.add_parser("delete")
    args = parser.parse_args()

    waf = boto3.client("wafv2", region_name=WAF_REGION)
    logs = boto3.client("logs", region_name=WAF_REGION)
    try:
        if args.command == "ensure":
            print(ensure(waf, logs, args.team_cidr))
        else:
            delete(waf, logs)
    except Exception as err:
        if args.command == "ensure":
            print(f"[waf] AWS WAF for CloudFront is not available here ({err}). "
                  "Continuing without it: ModSecurity on the app hosts still blocks attacks.", file=sys.stderr)
            return 0
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
