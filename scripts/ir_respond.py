#!/usr/bin/env python3
"""Incident response helper for a compromised EC2 instance.

    python3 scripts/ir_respond.py isolate --instance i-0abc --incident IR-2026-001 --handler "Member 5"
    python3 scripts/ir_respond.py add-evidence --incident IR-2026-001 --handler "Member 5" file1 [file2 ...]
    python3 scripts/ir_respond.py replace --instance i-0abc

isolate does the containment and preservation steps of the runbook
(docs/weekly/week4_monitoring_ir.md) in a fixed order:

  1. record the instance's current security groups (so nothing is lost)
  2. take it out of the load balancer
  3. swap its security groups for the isolation group (no traffic in or out)
  4. tag it Quarantine=true
  5. snapshot every EBS volume
  6. write the incident record to the evidence bucket with a SHA-256 hash

The instance is NOT stopped or terminated, so memory and disk stay as they are
for analysis. All times are UTC.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def isolate(ec2, elb, s3, instance_id, incident_id, handler, isolation_sg, target_group, bucket):
    """Contain one instance and store the incident record. Returns the record."""
    started = now()
    instance = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
    original_sgs = [g["GroupId"] for g in instance["SecurityGroups"]]
    volumes = [m["Ebs"]["VolumeId"] for m in instance.get("BlockDeviceMappings", []) if "Ebs" in m]
    if original_sgs == [isolation_sg]:
        raise SystemExit(f"{instance_id} is already isolated.")

    if target_group:
        elb.deregister_targets(TargetGroupArn=target_group, Targets=[{"Id": instance_id}])

    ec2.modify_instance_attribute(InstanceId=instance_id, Groups=[isolation_sg])
    contained = now()

    ec2.create_tags(Resources=[instance_id], Tags=[
        {"Key": "Quarantine", "Value": "true"},
        {"Key": "IncidentId", "Value": incident_id},
        {"Key": "OriginalSecurityGroups", "Value": ",".join(original_sgs)},
    ])

    snapshots = []
    for volume in volumes:
        snapshot = ec2.create_snapshot(
            VolumeId=volume,
            Description=f"{incident_id} evidence from {instance_id}",
            TagSpecifications=[{"ResourceType": "snapshot", "Tags": [
                {"Key": "IncidentId", "Value": incident_id}, {"Key": "Project", "Value": "DEPI-P2"}]}],
        )
        snapshots.append({"volume_id": volume, "snapshot_id": snapshot["SnapshotId"], "started_at": now()})

    record = {
        "incident_id": incident_id,
        "instance_id": instance_id,
        "private_ip": instance.get("PrivateIpAddress"),
        "handler": handler,
        "response_started_at": started,
        "contained_at": contained,
        "original_security_groups": original_sgs,
        "isolation_security_group": isolation_sg,
        "deregistered_from_target_group": target_group or None,
        "snapshots": snapshots,
        "custody": [{"action": "collected", "handler": handler, "at": now()}],
    }
    body = json.dumps(record, indent=2).encode()
    record_hash = sha256_bytes(body)
    s3.put_object(Bucket=bucket, Key=f"{incident_id}/incident_record.json", Body=body)
    s3.put_object(Bucket=bucket, Key=f"{incident_id}/incident_record.json.sha256", Body=record_hash.encode())
    record["record_sha256"] = record_hash
    return record


def replace_instance(ec2, elb, isolated_id, app_sg, target_group, launch_template="depi-p2-app"):
    """Recovery: start a clean host from the launch template and put it behind the ALB."""
    old = ec2.describe_instances(InstanceIds=[isolated_id])["Reservations"][0]["Instances"][0]
    new = ec2.run_instances(
        LaunchTemplate={"LaunchTemplateName": launch_template},
        SubnetId=old["SubnetId"], SecurityGroupIds=[app_sg], MinCount=1, MaxCount=1,
        TagSpecifications=[{"ResourceType": "instance", "Tags": [
            {"Key": "Name", "Value": "depi-p2-app-replacement"}, {"Key": "Project", "Value": "DEPI-P2"},
            {"Key": "Tier", "Value": "app"}, {"Key": "Replaces", "Value": isolated_id}]}],
    )["Instances"][0]["InstanceId"]
    ec2.get_waiter("instance_running").wait(InstanceIds=[new])
    if target_group:
        elb.register_targets(TargetGroupArn=target_group, Targets=[{"Id": new}])
    return new


def add_evidence(s3, incident_id, handler, paths, bucket):
    """Hash local files, upload them and append to the evidence index."""
    rows = []
    for path in paths:
        with open(path, "rb") as handle:
            data = handle.read()
        key = f"{incident_id}/evidence/{os.path.basename(path)}"
        s3.put_object(Bucket=bucket, Key=key, Body=data)
        rows.append({"file": key, "sha256": sha256_bytes(data), "size_bytes": len(data),
                     "collected_by": handler, "collected_at": now()})
    index_key = f"{incident_id}/evidence_index.json"
    try:
        existing = json.loads(s3.get_object(Bucket=bucket, Key=index_key)["Body"].read())
    except Exception:
        existing = []
    s3.put_object(Bucket=bucket, Key=index_key, Body=json.dumps(existing + rows, indent=2).encode())
    return rows


def main():
    parser = argparse.ArgumentParser(description="Incident response helper")
    sub = parser.add_subparsers(dest="command", required=True)
    iso = sub.add_parser("isolate")
    iso.add_argument("--instance", required=True)
    iso.add_argument("--incident", required=True)
    iso.add_argument("--handler", required=True)
    evi = sub.add_parser("add-evidence")
    evi.add_argument("--incident", required=True)
    evi.add_argument("--handler", required=True)
    evi.add_argument("files", nargs="+")
    rep = sub.add_parser("replace")
    rep.add_argument("--instance", required=True, help="the isolated instance to replace")
    args = parser.parse_args()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import all_outputs, client
    outputs = all_outputs()
    bucket = outputs.get("EvidenceBucket")
    if not bucket:
        raise SystemExit("Evidence bucket not found. Deploy the monitoring stack first.")

    if args.command == "isolate":
        record = isolate(client("ec2"), client("elbv2"), client("s3"), args.instance, args.incident,
                         args.handler, outputs["SgIsolationId"], outputs.get("TargetGroupArn"), bucket)
        print(json.dumps(record, indent=2))
        print(f"\nContained at {record['contained_at']}. Record: s3://{bucket}/{args.incident}/incident_record.json")
    elif args.command == "replace":
        new_id = replace_instance(client("ec2"), client("elbv2"), args.instance,
                                  outputs["SgAppId"], outputs.get("TargetGroupArn"))
        print(f"Replacement {new_id} is running and registered. It takes a few minutes to pass the health check.")
        print("Terminate the isolated instance only after the analysis is finished.")
    else:
        for row in add_evidence(client("s3"), args.incident, args.handler, args.files, bucket):
            print(f"{row['sha256']}  {row['file']}")


if __name__ == "__main__":
    main()
