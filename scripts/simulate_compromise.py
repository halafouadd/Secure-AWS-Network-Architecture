#!/usr/bin/env python3
"""Incident exercise: make one of OUR OWN app hosts behave like a compromised machine.

    python3 scripts/simulate_compromise.py            # uses app-2

The host tries to open 400 ports on the database subnet. The security group
rejects every attempt, the rejections appear in the VPC Flow Logs and the
RejectedFromAppTier alarm sends an email within a few minutes. Nothing outside
the team's own VPC is touched. Write down the start time: it is T0 for the
MTTD and MTTC measurements.
"""
import os
import sys
from datetime import datetime, timezone

SCAN = r"""
TARGET=10.0.20.5
for port in $(seq 1 400); do
  (timeout 1 bash -c "</dev/tcp/$TARGET/$port" 2>/dev/null &)
done
sleep 3
echo "scan of $TARGET ports 1-400 finished"
"""


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import all_outputs, ssm_run
    out = all_outputs()
    instance = out.get("AppHostBId")
    if not instance:
        raise SystemExit("Deploy the app stack first.")
    print("T0 (UTC):", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    print("Simulating a port scan from", instance)
    _code, text = ssm_run(instance, SCAN, timeout=120)
    print(text)
    print("Now wait for the alarm email, then follow the runbook in docs/weekly/week4_monitoring_ir.md")


if __name__ == "__main__":
    main()
