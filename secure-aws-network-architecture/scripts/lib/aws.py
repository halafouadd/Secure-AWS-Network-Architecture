"""Shared helpers for the project scripts (stack outputs and remote commands)."""
import base64
import time

import boto3

REGION = "us-east-1"
PREFIX = "depi-p2"


def client(name):
    return boto3.client(name, region_name=REGION)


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
