#!/usr/bin/env python3
"""Network inventory and security group audit.

Writes one CSV file per entity (VPCs, subnets, routes, security group rules)
and checks two rules from our requirements:

* NFR-SEC-02: no security group allows 0.0.0.0/0 on an admin or database port.
* NFR-SEC-01: no instance in the app or database tier has a public IP.

Usage:  python3 scripts/net_inventory.py [--out evidence/inventory]
Exit code 1 means at least one finding, so the script can be used in a pipeline.
"""
import argparse
import csv
import os
import sys

ADMIN_PORTS = {22: "SSH", 3389: "RDP", 3306: "MySQL"}
OPEN_CIDRS = ("0.0.0.0/0", "::/0")


def open_admin_rules(security_groups):
    """Return findings for inbound rules that open an admin port to the world."""
    findings = []
    for group in security_groups:
        for rule in group.get("IpPermissions", []):
            cidrs = [r["CidrIp"] for r in rule.get("IpRanges", [])]
            cidrs += [r["CidrIpv6"] for r in rule.get("Ipv6Ranges", [])]
            if not any(c in OPEN_CIDRS for c in cidrs):
                continue
            if rule.get("IpProtocol") == "-1":
                findings.append((group["GroupId"], group.get("GroupName", ""), "all ports"))
                continue
            low, high = rule.get("FromPort"), rule.get("ToPort")
            if low is None or high is None:
                continue
            for port, name in ADMIN_PORTS.items():
                if low <= port <= high:
                    findings.append((group["GroupId"], group.get("GroupName", ""), f"{name} {port}"))
    return findings


def public_private_tier_instances(instances):
    """Return app or database tier instances that have a public IP."""
    findings = []
    for instance in instances:
        tags = {t["Key"]: t["Value"] for t in instance.get("Tags", [])}
        if tags.get("Tier") in ("app", "db") and instance.get("PublicIpAddress"):
            findings.append((instance["InstanceId"], tags.get("Name", ""), instance["PublicIpAddress"]))
    return findings


def sg_rule_rows(security_groups):
    rows = []
    for group in security_groups:
        for direction, key in (("inbound", "IpPermissions"), ("outbound", "IpPermissionsEgress")):
            for rule in group.get(key, []):
                ports = "all" if rule.get("IpProtocol") == "-1" else f"{rule.get('FromPort')}-{rule.get('ToPort')}"
                peers = [r["CidrIp"] for r in rule.get("IpRanges", [])]
                peers += [r["GroupId"] for r in rule.get("UserIdGroupPairs", [])]
                peers += [r["PrefixListId"] for r in rule.get("PrefixListIds", [])]
                for peer in peers:
                    rows.append([group["GroupId"], group.get("GroupName", ""), direction,
                                 rule.get("IpProtocol"), ports, peer])
    return rows


def write_csv(folder, name, header, rows):
    with open(os.path.join(folder, name), "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="evidence/inventory")
    args = parser.parse_args()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import client
    ec2 = client("ec2")
    project = [{"Name": "tag:Project", "Values": ["DEPI-P2"]}]
    vpcs = ec2.describe_vpcs(Filters=project)["Vpcs"]
    vpc_filter = [{"Name": "vpc-id", "Values": [v["VpcId"] for v in vpcs]}]
    subnets = ec2.describe_subnets(Filters=vpc_filter)["Subnets"]
    tables = ec2.describe_route_tables(Filters=vpc_filter)["RouteTables"]
    groups = ec2.describe_security_groups(Filters=vpc_filter)["SecurityGroups"]
    reservations = ec2.describe_instances(Filters=vpc_filter)["Reservations"]
    instances = [i for r in reservations for i in r["Instances"] if i["State"]["Name"] != "terminated"]

    os.makedirs(args.out, exist_ok=True)
    write_csv(args.out, "vpcs.csv", ["vpc_id", "cidr"], [[v["VpcId"], v["CidrBlock"]] for v in vpcs])
    write_csv(args.out, "subnets.csv", ["subnet_id", "vpc_id", "cidr", "az"],
              [[s["SubnetId"], s["VpcId"], s["CidrBlock"], s["AvailabilityZone"]] for s in subnets])
    write_csv(args.out, "routes.csv", ["route_table_id", "vpc_id", "destination", "target"],
              [[t["RouteTableId"], t["VpcId"],
                r.get("DestinationCidrBlock") or r.get("DestinationPrefixListId"),
                r.get("GatewayId") or r.get("TransitGatewayId") or r.get("VpcPeeringConnectionId")
                or r.get("InstanceId") or r.get("NetworkInterfaceId")]
               for t in tables for r in t["Routes"]])
    write_csv(args.out, "sg_rules.csv", ["sg_id", "name", "direction", "protocol", "ports", "peer"],
              sg_rule_rows(groups))

    findings = [("open admin port",) + f for f in open_admin_rules(groups)]
    findings += [("public IP in private tier",) + f for f in public_private_tier_instances(instances)]
    write_csv(args.out, "audit_findings.csv", ["finding", "id", "name", "detail"], findings)
    print(f"Inventory written to {args.out}: {len(vpcs)} VPCs, {len(subnets)} subnets, "
          f"{len(groups)} security groups, {len(instances)} instances")
    for finding in findings:
        print("FINDING:", " | ".join(finding))
    print("Audit result:", "FAIL" if findings else "PASS (no open admin ports, no public IPs in private tiers)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
