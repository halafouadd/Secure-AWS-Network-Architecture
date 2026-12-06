"""Unit tests for the security tooling. AWS calls are replaced by small fakes."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ir_respond  # noqa: E402
import net_inventory  # noqa: E402


def sg(group_id, protocol, low, high, cidr):
    rule = {"IpProtocol": protocol, "IpRanges": [{"CidrIp": cidr}]}
    if low is not None:
        rule.update(FromPort=low, ToPort=high)
    return {"GroupId": group_id, "GroupName": group_id, "IpPermissions": [rule]}


def test_audit_flags_open_admin_ports():
    groups = [
        sg("sg-ssh", "tcp", 22, 22, "0.0.0.0/0"),
        sg("sg-range", "tcp", 3000, 3400, "0.0.0.0/0"),   # range that covers 3306 and 3389
        sg("sg-all", "-1", None, None, "0.0.0.0/0"),
    ]
    found = {(f[0], f[2]) for f in net_inventory.open_admin_rules(groups)}
    assert found == {("sg-ssh", "SSH 22"), ("sg-range", "MySQL 3306"), ("sg-range", "RDP 3389"),
                     ("sg-all", "all ports")}


def test_audit_accepts_safe_rules():
    groups = [
        sg("sg-web", "tcp", 443, 443, "0.0.0.0/0"),       # public HTTPS is fine
        sg("sg-office", "tcp", 22, 22, "172.16.0.0/16"),  # not open to the world
    ]
    assert net_inventory.open_admin_rules(groups) == []


def test_audit_flags_public_ip_in_private_tier():
    instances = [
        {"InstanceId": "i-1", "PublicIpAddress": "3.3.3.3", "Tags": [{"Key": "Tier", "Value": "app"}]},
        {"InstanceId": "i-2", "Tags": [{"Key": "Tier", "Value": "app"}]},
        {"InstanceId": "i-3", "PublicIpAddress": "4.4.4.4", "Tags": [{"Key": "Tier", "Value": "public"}]},
    ]
    assert [f[0] for f in net_inventory.public_private_tier_instances(instances)] == ["i-1"]


class FakeEc2:
    def __init__(self, groups):
        self.calls = []
        self.groups = groups

    def describe_instances(self, InstanceIds):
        return {"Reservations": [{"Instances": [{
            "InstanceId": InstanceIds[0], "PrivateIpAddress": "10.0.11.25",
            "SecurityGroups": [{"GroupId": g} for g in self.groups],
            "BlockDeviceMappings": [{"Ebs": {"VolumeId": "vol-1"}}, {"Ebs": {"VolumeId": "vol-2"}}],
        }]}]}

    def modify_instance_attribute(self, **kwargs):
        self.calls.append(("isolate", kwargs))

    def create_tags(self, **kwargs):
        self.calls.append(("tag", kwargs))

    def create_snapshot(self, **kwargs):
        self.calls.append(("snapshot", kwargs))
        return {"SnapshotId": "snap-" + kwargs["VolumeId"]}


class FakeElb:
    def __init__(self, calls):
        self.calls = calls

    def deregister_targets(self, **kwargs):
        self.calls.append(("deregister", kwargs))


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body):
        self.objects[Key] = Body

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self.objects[Key])}


def test_isolate_runs_the_runbook_steps_in_order():
    ec2, s3 = FakeEc2(["sg-app"]), FakeS3()
    record = ir_respond.isolate(ec2, FakeElb(ec2.calls), s3, "i-app2", "IR-2026-001", "Member 5",
                                "sg-isolation", "arn:tg", "evidence")
    assert [c[0] for c in ec2.calls] == ["deregister", "isolate", "tag", "snapshot", "snapshot"]
    assert ec2.calls[1][1]["Groups"] == ["sg-isolation"]
    assert record["original_security_groups"] == ["sg-app"]
    assert [s["snapshot_id"] for s in record["snapshots"]] == ["snap-vol-1", "snap-vol-2"]
    stored = s3.objects["IR-2026-001/incident_record.json"]
    assert json.loads(stored)["instance_id"] == "i-app2"
    assert s3.objects["IR-2026-001/incident_record.json.sha256"].decode() == ir_respond.sha256_bytes(stored)


def test_isolate_refuses_an_already_isolated_instance():
    ec2 = FakeEc2(["sg-isolation"])
    with pytest.raises(SystemExit):
        ir_respond.isolate(ec2, FakeElb(ec2.calls), FakeS3(), "i-app2", "IR-1", "M5", "sg-isolation", None, "b")
    assert ec2.calls == []


def test_add_evidence_hashes_and_indexes_files(tmp_path):
    first, second = tmp_path / "flow.log", tmp_path / "notes.txt"
    first.write_bytes(b"flow log export")
    second.write_bytes(b"analyst notes")
    s3 = FakeS3()
    ir_respond.add_evidence(s3, "IR-1", "Member 5", [str(first)], "evidence")
    rows = ir_respond.add_evidence(s3, "IR-1", "Member 5", [str(second)], "evidence")
    assert rows[0]["sha256"] == ir_respond.sha256_bytes(b"analyst notes")
    index = json.loads(s3.objects["IR-1/evidence_index.json"])
    assert [row["file"] for row in index] == ["IR-1/evidence/flow.log", "IR-1/evidence/notes.txt"]


def test_replace_launches_from_template_and_registers():
    class Ec2(FakeEc2):
        def describe_instances(self, InstanceIds):
            return {"Reservations": [{"Instances": [{"InstanceId": InstanceIds[0], "SubnetId": "subnet-app-b"}]}]}

        def run_instances(self, **kwargs):
            self.calls.append(("run", kwargs))
            return {"Instances": [{"InstanceId": "i-new"}]}

        def get_waiter(self, name):
            class Waiter:
                def wait(self, **kwargs):
                    pass
            return Waiter()

    class Elb(FakeElb):
        def register_targets(self, **kwargs):
            self.calls.append(("register", kwargs))

    ec2 = Ec2([])
    new_id = ir_respond.replace_instance(ec2, Elb(ec2.calls), "i-app2", "sg-app", "arn:tg")
    assert new_id == "i-new"
    assert ec2.calls[0][1]["SubnetId"] == "subnet-app-b"
    assert ec2.calls[0][1]["SecurityGroupIds"] == ["sg-app"]
    assert ec2.calls[1] == ("register", {"TargetGroupArn": "arn:tg", "Targets": [{"Id": "i-new"}]})


# ---------- VPN configuration text ----------
import configure_vpn  # noqa: E402


def test_office_config_for_aws_vpn_has_two_tunnels_and_strong_crypto():
    conf = configure_vpn.office_conf_for_aws("203.0.113.10", ["198.51.100.1", "198.51.100.2"])
    assert "keyexchange=ikev2" in conf and "aes256-sha256-modp2048" in conf
    assert conf.count("conn tunnel") == 2
    assert "right=198.51.100.1" in conf and "right=198.51.100.2" in conf
    assert conf.count("auto=start") == 1 and conf.count("auto=add") == 1   # tunnel 2 is the standby
    assert "leftsubnet=172.16.0.0/16" in conf


def test_secrets_never_contain_an_unquoted_key():
    secrets = configure_vpn.secrets_for_aws("203.0.113.10", ["198.51.100.1"], "abc123")
    assert secrets == '203.0.113.10 198.51.100.1 : PSK "abc123"\n'


def test_fallback_hub_has_no_path_between_vpc_a_and_vpc_b():
    """Segmentation in the fallback: each spoke connection only pairs with the office network."""
    hub = configure_vpn.hub_conf()
    blocks = {b.split("\n")[0].strip(): b for b in hub.split("conn ")[2:]}
    assert set(blocks) == {"office", "vpca", "vpcb"}
    assert "leftsubnet=172.16.0.0/16" in blocks["vpca"] and "rightsubnet=10.0.0.0/16" in blocks["vpca"]
    assert "leftsubnet=172.16.0.0/16" in blocks["vpcb"] and "rightsubnet=10.2.0.0/16" in blocks["vpcb"]
    assert "10.2.0.0/16" not in blocks["vpca"] and "10.0.0.0/16" not in blocks["vpcb"]


def test_install_script_adds_failover_watchdog_only_when_asked():
    assert "vpn-failover <<" in configure_vpn.install_script("c\n", "s\n", watchdog=True)
    assert "rm -f /etc/cron.d/vpn-failover" in configure_vpn.install_script("c\n", "s\n")


# ---------- Region selection (accounts where us-east-1 is limited by an SCP) ----------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts", "lib"))
try:
    import boto3  # noqa: F401  (installed in CloudShell; stubbed so the tests also run without it)
except ImportError:
    import types
    sys.modules["boto3"] = types.ModuleType("boto3")
import aws as aws_lib  # noqa: E402
import cloudfront_waf  # noqa: E402


def test_pick_region_keeps_working_preferred_region():
    assert aws_lib.pick_region("eu-north-1", ["us-east-2"], lambda r: True) == "eu-north-1"


def test_pick_region_skips_blocked_region():
    allowed = {"eu-central-1"}
    picked = aws_lib.pick_region("us-east-1", ["us-east-2", "eu-central-1", "us-west-2"], lambda r: r in allowed)
    assert picked == "eu-central-1"


def test_pick_region_none_when_nothing_works():
    assert aws_lib.pick_region(None, ["us-east-2"], lambda r: False) is None


def test_cloudfront_waf_rules_match_template():
    rules = cloudfront_waf.build_rules("arn:ipset")
    assert [r["Priority"] for r in rules] == [10, 20, 30, 40, 50]
    assert rules[4]["Statement"]["RateBasedStatement"]["Limit"] == 300
