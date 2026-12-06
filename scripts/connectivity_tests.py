#!/usr/bin/env python3
"""Connectivity and segmentation tests (the CT matrix of the Testing & QA document).

    python3 scripts/connectivity_tests.py [--alb-locked] [--out evidence/connectivity_results.md]

Tests from "internet" run on the machine that starts the script. Tests from a
host inside AWS run on that host through SSM, so no SSH port is needed. A test
whose stack is not deployed is reported as SKIPPED.
"""
import argparse
import os
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

APP_IP, DEV_IP, OFFICE_IP, CAPTURE_IP = "10.0.10.25", "10.2.0.15", "172.16.1.10", "10.1.0.20"


def local_tcp(host, port, timeout=5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return "OPEN"
    except Exception:
        return "BLOCKED"


def local_http(url, timeout=10):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (DEPI-P2 test)"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return str(response.status)
    except urllib.error.HTTPError as err:
        return str(err.code)
    except Exception:
        return "BLOCKED"


def remote_tcp_command(host, port):
    return f"timeout 5 bash -c '</dev/tcp/{host}/{port}' 2>/dev/null && echo OPEN || echo BLOCKED"


def remote_ping_command(host):
    return f"ping -c 2 -W 2 {host} >/dev/null 2>&1 && echo OPEN || echo BLOCKED"


def build_tests(out, alb_locked, public_ips, api_ip, region=lambda: "us-east-1"):
    """Return the test list: (id, description, source, how, expected, requirement).

    'how' is ("local", function) or ("remote", output key of the source host, shell command).
    """
    tests = []

    def add(test_id, text, needs, how, expected, requirement):
        missing = [key for key in needs if not out.get(key)]
        tests.append((test_id, text, None if missing else how, expected, requirement))

    add("CT-01", "Internet -> CloudFront 443", ["CloudFrontDomain"],
        ("local", lambda: local_tcp(out["CloudFrontDomain"], 443)), "OPEN", "FR-EDGE-01")
    add("CT-02", "App hosts have no public IP", ["AppHostAId"],
        ("local", lambda: "BLOCKED" if not public_ips.get("app") else "OPEN"), "BLOCKED", "NFR-SEC-01")
    add("CT-03", "Internet -> RDS 3306", ["DbEndpoint"],
        ("local", lambda: local_tcp(out["DbEndpoint"], 3306)), "BLOCKED", "FR-APP-03")
    add("CT-04", "App host -> RDS 3306", ["AppHostAId", "DbEndpoint"],
        ("remote", "AppHostAId", remote_tcp_command(out.get("DbEndpoint"), 3306)), "OPEN", "FR-SEG-01")
    add("CT-05", "Internet -> ALB 80 directly" + (" (locked)" if alb_locked else " (Week 1, open)"), ["AlbDnsName"],
        ("local", lambda: local_tcp(out["AlbDnsName"], 80)), "BLOCKED" if alb_locked else "OPEN", "Perimeter rule")
    add("CT-06", "App host -> internet 443 through NAT", ["AppHostAId"],
        ("remote", "AppHostAId", remote_tcp_command("checkip.amazonaws.com", 443)), "OPEN", "FR-VPC-03")
    add("CT-07", "Office host -> app host 8080 (VPN)", ["OfficeHostId", "AppHostAId"],
        ("remote", "OfficeHostId", remote_tcp_command(APP_IP, 8080)), "OPEN", "FR-HYB-06")
    add("CT-08", "VPC-B host -> app host 8080", ["DevHostId", "AppHostAId"],
        ("remote", "DevHostId", remote_tcp_command(APP_IP, 8080)), "BLOCKED", "FR-HYB-05")
    add("CT-09", "Office host -> VPC-B host ping", ["OfficeHostId", "DevHostId"],
        ("remote", "OfficeHostId", remote_ping_command(DEV_IP)), "OPEN", "FR-HYB-04")
    add("CT-10", "VPC-B host -> capture host ping (peering is not transitive)", ["DevHostId", "CaptureHostId"],
        ("remote", "DevHostId", remote_ping_command(CAPTURE_IP)), "BLOCKED", "FR-HYB-01")
    add("CT-11", "App host -> directory API endpoint 80 (PrivateLink)", ["AppHostAId", "DirectoryUrl"],
        ("remote", "AppHostAId", remote_tcp_command((out.get("DirectoryUrl") or "").replace("http://", ""), 80)),
        "OPEN", "FR-HYB-03")
    add("CT-12", "App host -> provider VPC directly 8080", ["AppHostAId", "DirectoryApiHostId"],
        ("remote", "AppHostAId", remote_tcp_command(api_ip, 8080)), "BLOCKED", "FR-HYB-03")
    add("CT-13", "Internet -> S3 object URL (expects HTTP 403)", ["StaticBucket"],
        ("local", lambda: local_http(f"https://{out['StaticBucket']}.s3.{region()}.amazonaws.com/static/portal.css")),
        "403", "FR-EDGE-02")
    add("CT-14", "Internet -> every public IP, port 22", ["NatInstanceId"],
        ("local", lambda: "OPEN" if any(local_tcp(ip, 22, 3) == "OPEN" for ips in public_ips.values() for ip in ips)
         else "BLOCKED"), "BLOCKED", "NFR-SEC-02")
    add("CT-15", "App host -> capture host ping (peering works)", ["AppHostAId", "CaptureHostId"],
        ("remote", "AppHostAId", remote_ping_command(CAPTURE_IP)), "OPEN", "FR-HYB-01")
    return tests


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--alb-locked", action="store_true", help="the ALB is restricted to CloudFront (Week 3)")
    parser.add_argument("--out", default="evidence/connectivity_results.md")
    args = parser.parse_args()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import all_outputs, client, region, ssm_run
    out = all_outputs()
    ec2 = client("ec2")
    reservations = ec2.describe_instances(Filters=[
        {"Name": "tag:Project", "Values": ["DEPI-P2"]},
        {"Name": "instance-state-name", "Values": ["running"]}])["Reservations"]
    public_ips, api_ip = {}, "10.4.0.10"
    for instance in (i for r in reservations for i in r["Instances"]):
        tier = {t["Key"]: t["Value"] for t in instance.get("Tags", [])}.get("Tier", "other")
        if instance.get("PublicIpAddress"):
            public_ips.setdefault(tier, []).append(instance["PublicIpAddress"])
        if instance["InstanceId"] == out.get("DirectoryApiHostId"):
            api_ip = instance["PrivateIpAddress"]

    rows, failed = [], 0
    for test_id, text, how, expected, requirement in build_tests(out, args.alb_locked, public_ips, api_ip, region):
        if how is None:
            actual, result = "-", "SKIPPED"
        elif how[0] == "local":
            actual = how[1]()
            result = "PASS" if actual == expected else "FAIL"
        else:
            _code, text_out = ssm_run(out[how[1]], how[2], timeout=60)
            actual = text_out.splitlines()[-1] if text_out else "NO OUTPUT"
            result = "PASS" if actual == expected else "FAIL"
        failed += result == "FAIL"
        rows.append(f"| {test_id} | {text} | {expected} | {actual} | {result} | {requirement} |")
        print(rows[-1])

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report = [f"# Connectivity test results ({stamp})", "",
              "| ID | Test | Expected | Actual | Result | Proves |", "|---|---|---|---|---|---|"] + rows
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as handle:
        handle.write("\n".join(report) + "\n")
    print(f"\nSaved to {args.out}. Failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
