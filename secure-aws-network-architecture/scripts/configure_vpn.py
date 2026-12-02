#!/usr/bin/env python3
"""Finish the hybrid connection after the hybrid stack is deployed.

    python3 scripts/configure_vpn.py

HubMode tgw (AWS Transit Gateway + Site-to-Site VPN):
  * associates the VPN attachment with the rt-onprem route table
  * adds the route 172.16.0.0/16 -> VPN to rt-prod and rt-dev
  * writes the strongSwan configuration on the office gateway (two tunnels)

HubMode transit (free fallback, strongSwan on every end):
  * writes the strongSwan configuration on the transit router (the hub), the
    office gateway, the VPC-A NAT instance and the VPC-B test host

All tunnels use IKEv2 with AES-256, SHA-256 and DH group 14 with PFS (NFR-SEC-05).
The pre-shared key is read from Parameter Store and is never printed.
"""
import os
import sys
import time

IKE = "aes256-sha256-modp2048!"
OFFICE, VPC_A, VPC_B, CLOUD = "172.16.0.0/16", "10.0.0.0/16", "10.2.0.0/16", "10.0.0.0/8"

DEFAULTS = f"""config setup
    uniqueids=no

conn %default
    keyexchange=ikev2
    ike={IKE}
    esp={IKE}
    authby=secret
    type=tunnel
    left=%defaultroute
    dpddelay=10s
    dpdtimeout=30s
    keyingtries=%forever
"""


def conn(name, left_id, left_subnet, right, right_id, right_subnet, auto="start"):
    """One strongSwan connection block."""
    dpd = "restart" if auto == "start" else "clear"
    lines = [f"conn {name}", f"    leftid={left_id}", f"    leftsubnet={left_subnet}", f"    right={right}"]
    if right_id:
        lines.append(f"    rightid={right_id}")
    lines += [f"    rightsubnet={right_subnet}", f"    dpdaction={dpd}", f"    auto={auto}"]
    return "\n".join(lines) + "\n"


def office_conf_for_aws(office_ip, tunnel_ips):
    """Office gateway talking to the two AWS VPN tunnels. Tunnel 2 is a standby."""
    text = DEFAULTS
    for index, tunnel_ip in enumerate(tunnel_ips, start=1):
        text += "\n" + conn(f"tunnel{index}", office_ip, OFFICE, tunnel_ip, None, CLOUD,
                            auto="start" if index == 1 else "add")
    return text


def secrets_for_aws(office_ip, tunnel_ips, psk):
    return "".join(f'{office_ip} {ip} : PSK "{psk}"\n' for ip in tunnel_ips)


def spoke_conf(spoke_id, own_subnet, hub_ip, remote_subnet):
    """A spoke (office, VPC-A or VPC-B) that dials the transit router."""
    return DEFAULTS + "\n" + conn("hub", f"@{spoke_id}", own_subnet, hub_ip, "@hub", remote_subnet)


def hub_conf():
    """Transit router. There is no connection between VPC-A and VPC-B, so that traffic has no
    IPsec policy and is dropped. This gives the same segmentation as the TGW route tables."""
    return (DEFAULTS
            + "\n" + conn("office", "@hub", f"{VPC_A},{VPC_B}", "%any", "@office", OFFICE, auto="add")
            + "\n" + conn("vpca", "@hub", OFFICE, "%any", "@vpca", VPC_A, auto="add")
            + "\n" + conn("vpcb", "@hub", OFFICE, "%any", "@vpcb", VPC_B, auto="add"))


WATCHDOG = ("* * * * * root ipsec status tunnel1 | grep -q ESTABLISHED || "
            "ipsec status tunnel2 | grep -q ESTABLISHED || ipsec up tunnel2 >/dev/null 2>&1\n")


def install_script(conf, secrets, watchdog=False):
    """Shell script that installs strongSwan (if needed) and applies one configuration."""
    cron = f"cat > /etc/cron.d/vpn-failover <<'CRON'\n{WATCHDOG}CRON\n" if watchdog else "rm -f /etc/cron.d/vpn-failover\n"
    return f"""set -e
export DEBIAN_FRONTEND=noninteractive
command -v ipsec >/dev/null || (apt-get update -y >/dev/null && apt-get install -y strongswan >/dev/null)
sysctl -w net.ipv4.ip_forward=1 >/dev/null
cat > /etc/ipsec.conf <<'CONF'
{conf}CONF
umask 077
cat > /etc/ipsec.secrets <<'SECRETS'
{secrets}SECRETS
{cron}ipsec restart >/dev/null 2>&1
sleep 12
ipsec status
"""


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import all_outputs, client, ssm_run
    out = all_outputs()
    if "OfficeGatewayId" not in out:
        raise SystemExit("Deploy the hybrid stack first: ./scripts/deploy.sh hybrid")
    psk = client("ssm").get_parameter(Name="/depi-p2/vpn/psk", WithDecryption=True)["Parameter"]["Value"]
    office_ip = out["OfficeGatewayPublicIp"]

    def apply(label, instance_id, conf, secrets, watchdog=False):
        print(f"\n--- {label} ({instance_id}) ---")
        code, text = ssm_run(instance_id, install_script(conf, secrets, watchdog), timeout=300)
        print(text)
        if code != 0:
            raise SystemExit(f"Configuration of {label} failed.")

    if out["HubMode"] == "tgw":
        ec2 = client("ec2")
        vpn_id = out["VpnConnectionId"]
        vpn = ec2.describe_vpn_connections(VpnConnectionIds=[vpn_id])["VpnConnections"][0]
        tunnel_ips = [t["OutsideIpAddress"] for t in vpn["Options"]["TunnelOptions"]]
        print("AWS tunnel addresses:", ", ".join(tunnel_ips))

        attachment = None
        for _ in range(30):  # the VPN attachment appears a short while after the VPN is created
            found = ec2.describe_transit_gateway_attachments(Filters=[
                {"Name": "resource-id", "Values": [vpn_id]}])["TransitGatewayAttachments"]
            if found and found[0]["State"] == "available":
                attachment = found[0]["TransitGatewayAttachmentId"]
                break
            time.sleep(10)
        if not attachment:
            raise SystemExit("The VPN attachment is not available yet. Try again in a minute.")

        def ignore_existing(call, **kwargs):
            try:
                call(**kwargs)
            except Exception as err:  # running the script twice is fine
                if "already" not in str(err).lower() and "Duplicate" not in str(err):
                    raise

        ignore_existing(ec2.associate_transit_gateway_route_table,
                        TransitGatewayRouteTableId=out["TgwRtOnpremId"], TransitGatewayAttachmentId=attachment)
        for table in (out["TgwRtProdId"], out["TgwRtDevId"]):
            ignore_existing(ec2.create_transit_gateway_route, DestinationCidrBlock=OFFICE,
                            TransitGatewayRouteTableId=table, TransitGatewayAttachmentId=attachment)
        print("Transit Gateway: VPN attachment associated with rt-onprem, routes added to rt-prod and rt-dev.")

        apply("office gateway", out["OfficeGatewayId"], office_conf_for_aws(office_ip, tunnel_ips),
              secrets_for_aws(office_ip, tunnel_ips, psk), watchdog=True)
    else:
        hub_ip = out["TransitRouterPublicIp"]
        shared = f'%any %any : PSK "{psk}"\n'
        apply("transit router (hub)", out["TransitRouterId"], hub_conf(), shared)
        apply("office gateway", out["OfficeGatewayId"], spoke_conf("office", OFFICE, hub_ip, f"{VPC_A},{VPC_B}"), shared)
        apply("VPC-A NAT instance", out["NatInstanceId"], spoke_conf("vpca", VPC_A, hub_ip, OFFICE), shared)
        apply("VPC-B test host", out["DevHostId"], spoke_conf("vpcb", VPC_B, hub_ip, OFFICE), shared)

    print("\nDone. Check the tunnels with: python3 scripts/connectivity_tests.py")


if __name__ == "__main__":
    main()
