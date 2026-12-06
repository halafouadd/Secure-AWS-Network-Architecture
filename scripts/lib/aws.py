"""Shared helpers for the project scripts (Region, stack outputs and remote commands)."""
import base64
import os
import time
from concurrent.futures import ThreadPoolExecutor

import boto3

PREFIX = "depi-p2"

# Regions on by default in every account. Accounts made with "Sign up for AWS (new)" may use
# regional services only in their project's Region (us-east-1 allows global services only),
# so the scripts look for the Region that works instead of assuming us-east-1.
CANDIDATE_REGIONS = [
    "us-east-2", "eu-north-1", "eu-central-1", "eu-west-1", "eu-west-2", "eu-west-3",
    "ap-southeast-2", "ap-southeast-1", "ap-northeast-1", "ap-northeast-2", "ap-northeast-3",
    "ap-south-1", "ca-central-1", "sa-east-1", "us-west-1", "us-east-1", "us-west-2",
]
_REGION = None


def region_works(name):
    """True when EC2 and CloudFormation answer in this Region (not blocked by a policy)."""
    try:
        boto3.client("ec2", region_name=name).describe_availability_zones()
        boto3.client("cloudformation", region_name=name).list_stacks()
        return True
    except Exception:
        return False


def pick_region(preferred, candidates, works):
    """Return the Region to use: the preferred one if it works, else the first candidate that works."""
    if preferred and works(preferred):
        return preferred
    with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        results = dict(zip(candidates, pool.map(works, candidates)))
    for name in candidates:
        if results[name]:
            return name
    return None


def region():
    """The Region for every AWS call in the scripts. Set DEPI_REGION to skip the search."""
    global _REGION
    if _REGION is None:
        if os.environ.get("DEPI_REGION"):
            _REGION = os.environ["DEPI_REGION"]
        else:
            preferred = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") \
                or boto3.session.Session().region_name
            _REGION = pick_region(preferred, CANDIDATE_REGIONS, region_works)
            if not _REGION:
                raise SystemExit("No Region allows EC2 and CloudFormation for this account. "
                                 "Set DEPI_REGION to your project's Region (see AWS Settings in the console).")
    return _REGION


def client(name, region_name=None):
    return boto3.client(name, region_name=region_name or region())


def stack_outputs(stack):
    """Return the outputs of one CloudFormation stack as a dict, or {} if it does not exist."""
    try:
        stacks = client("cloudformation").describe_stacks(StackName=f"{PREFIX}-{stack}")["Stacks"]
    except Exception:
        return {}
    return {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}


def all_outputs():
    merged = {}
    for stack in ("network-core", "monitoring", "app", "privatelink", "hybrid", "edge"):
        merged.update(stack_outputs(stack))
    return merged


def ssm_run(instance_id, script, timeout=120):
    """Run a shell script on an instance through SSM. Returns (exit_code, output).

    The script is sent base64 encoded so quotes and new lines arrive unchanged.
    No SSH port is needed anywhere in the project.
    """
    ssm = client("ssm")
    encoded = base64.b64encode(script.encode()).decode()
    command = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": [f"echo {encoded} | base64 -d | sudo bash"]},
        TimeoutSeconds=timeout,
    )["Command"]["CommandId"]
    deadline = time.time() + timeout + 30
    while time.time() < deadline:
        time.sleep(2)
        try:
            result = ssm.get_command_invocation(CommandId=command, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if result["Status"] in ("Success", "Failed", "TimedOut", "Cancelled"):
            output = result.get("StandardOutputContent", "") + result.get("StandardErrorContent", "")
            return result.get("ResponseCode", 1), output.strip()
    return 1, "timed out waiting for SSM"
