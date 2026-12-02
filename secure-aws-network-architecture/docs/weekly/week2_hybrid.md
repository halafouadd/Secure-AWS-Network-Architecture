# Week 2: Advanced Connectivity and Hybrid Networking

**Owners:** Member 3 (hub and VPN), Member 1 (peering), Member 2 (endpoints and PrivateLink), Member 4 (remote-access VPN) | **Stacks:** `04-hybrid.yaml`, `03b-privatelink.yaml`

Booklet deliverables covered here: hub-and-spoke/TGW diagram, peering and endpoint setup, VPN configuration, route table documentation and the hybrid connectivity test report.

## 1. Hub-and-spoke design

![Hub and spoke](../diagrams/hub.png)

The hub is an AWS Transit Gateway with default association and default propagation switched off. Nothing can talk through it until we add a route on purpose.

| TGW route table | Associated attachment | Routes | Result |
|---|---|---|---|
| rt-prod | VPC-A | 172.16.0.0/16 → VPN | Production reaches the office only |
| rt-dev | VPC-B | 172.16.0.0/16 → VPN | Dev reaches the office only |
| rt-onprem | VPN | 10.0.0.0/16 → VPC-A, 10.2.0.0/16 → VPC-B | The office reaches both spokes |

VPC-A and VPC-B cannot reach each other because neither of their route tables has a route to the other.

**Free fallback (`HUB_MODE=transit`).** If Learner Lab blocks Transit Gateway or Site-to-Site VPN, the hub is a Linux router in a transit VPC (10.3.0.0/16) running strongSwan. The office gateway, the VPC-A NAT instance and the VPC-B test host each open one IPsec tunnel to it. The router has a connection for office↔VPC-A and one for office↔VPC-B and none for VPC-A↔VPC-B, so that traffic has no IPsec policy and is dropped. The result is the same segmentation.

## 2. VPC peering and endpoints

| Item | Setup | Check |
|---|---|---|
| VPC peering A↔S | `depi-p2-pcx-a-s`, route 10.1.0.0/16 in rt-app and 10.0.0.0/16 in the VPC-S route table | App host pings 10.1.0.20 (CT-15). VPC-B cannot, because peering is not transitive (CT-10) |
| S3 gateway endpoint | Attached to rt-app, no hourly charge | `aws s3 ls` works from an app host. The route table shows the S3 prefix list |
| SSM interface endpoints | ssm, ssmmessages and ec2messages with private DNS, in the PrivateLink add-on stack | `nslookup ssm.us-east-1.amazonaws.com` on an app host returns a 10.0.10.x address |
| PrivateLink | VPC-P runs the directory API behind an internal NLB and an endpoint service. VPC-A has an interface endpoint for it | `curl http://<endpoint DNS>/v1/directory` works from an app host (CT-11). The provider VPC is not routable (CT-12) |

Interface endpoints and the NLB are billed per hour. Deploy the add-on for one session and delete it:

```bash
./scripts/deploy.sh privatelink
./scripts/teardown.sh privatelink
```

## 3. Site-to-Site VPN configuration

| Setting | Value |
|---|---|
| AWS side | VPN attachment on the Transit Gateway, static routing, two tunnels |
| Office side | strongSwan on Ubuntu 22.04 with an Elastic IP (the customer gateway) |
| IKE version | IKEv2 |
| Encryption and integrity | AES-256, SHA-256 |
| Key exchange | DH group 14 (modp2048) with PFS |
| Authentication | Pre-shared key, stored as a SecureString in Parameter Store |
| Dead peer detection | 10 second delay, 30 second timeout, restart |
| Traffic selectors | 172.16.0.0/16 ↔ 10.0.0.0/8 |

`scripts/configure_vpn.py` reads the tunnel addresses from AWS and writes this configuration on the office gateway:

```
conn %default
    keyexchange=ikev2
    ike=aes256-sha256-modp2048!
    esp=aes256-sha256-modp2048!
    authby=secret
    type=tunnel
    left=%defaultroute
    dpddelay=10s
    dpdtimeout=30s
    keyingtries=%forever

conn tunnel1
    leftid=<office gateway Elastic IP>
    leftsubnet=172.16.0.0/16
    right=<AWS tunnel 1 IP>
    rightsubnet=10.0.0.0/8
    dpdaction=restart
    auto=start

conn tunnel2
    leftid=<office gateway Elastic IP>
    leftsubnet=172.16.0.0/16
    right=<AWS tunnel 2 IP>
    rightsubnet=10.0.0.0/8
    dpdaction=clear
    auto=add
```

Tunnel 1 is active and tunnel 2 is a standby. A one-line cron job on the gateway brings tunnel 2 up if tunnel 1 is down for a minute. Going back to tunnel 1 is manual (`sudo ipsec restart`).

The script also does two things CloudFormation cannot do, because CloudFormation does not return the ID of the VPN attachment: it associates that attachment with rt-onprem and adds the 172.16.0.0/16 route to rt-prod and rt-dev.

```bash
./scripts/deploy.sh hybrid            # or HUB_MODE=transit ./scripts/deploy.sh hybrid
python3 scripts/configure_vpn.py
python3 scripts/connectivity_tests.py
```

Useful checks on the office gateway (`aws ssm start-session --target <id>`): `sudo ipsec status` and `sudo ipsec statusall`.

## 4. Remote-access (client) VPN

| Path | When | How |
|---|---|---|
| OpenVPN on the NAT instance | Default for us (free) | `ENABLE_OPENVPN=true ./scripts/deploy.sh network` then `python3 scripts/setup_openvpn.py`. Import `client1.ovpn` into OpenVPN Connect |
| AWS Client VPN | Only if Week 0 shows it is allowed, for one session | Steps below |

Both paths use certificate authentication and give users access to port 8080 on the app subnets only.

AWS Client VPN in short (it is billed per association hour, so delete it in the same session):

1. Create a CA, a server certificate and a client certificate with easy-rsa and import the server and client certificates into ACM.
2. `aws ec2 create-client-vpn-endpoint --client-cidr-block 10.100.0.0/22 --server-certificate-arn <server> --authentication-options Type=certificate-authentication,MutualAuthentication={ClientRootCertificateChainArn=<client>} --connection-log-options Enabled=false --split-tunnel`
3. `aws ec2 associate-client-vpn-target-network --client-vpn-endpoint-id <id> --subnet-id <app-a subnet>`
4. `aws ec2 authorize-client-vpn-ingress --client-vpn-endpoint-id <id> --target-network-cidr 10.0.10.0/23 --authorize-all-groups`
5. Download the client configuration, add the client certificate and key and connect with the AWS VPN Client.
6. Delete the association and the endpoint at the end of the session.

## 5. Direct Connect (concept only)

Direct Connect needs a physical port or a partner circuit, so we document the design and do not build it.

| Design point | Choice for our organisation |
|---|---|
| Connection | One 1 Gbps hosted connection from a partner at a Direct Connect location |
| Virtual interface | A transit VIF to a Direct Connect gateway, which is associated with our Transit Gateway |
| Routing | BGP. The office advertises 172.16.0.0/16 and AWS advertises 10.0.0.0/8. The DX path gets a higher BGP local preference than the VPN |
| Resilience | A second connection at a different location for production. For a small office, the existing Site-to-Site VPN stays as the backup path |
| Encryption | Direct Connect is not encrypted by default. We would run the IPsec VPN over the transit VIF or use MACsec on a dedicated port |
| Segmentation | Unchanged. The DX gateway attachment is associated with rt-onprem like the VPN attachment today |

## 6. Hybrid connectivity test report

Run `python3 scripts/connectivity_tests.py` after `configure_vpn.py` and record the result here.

| ID | Test | Expected | Actual | Result |
|---|---|---|---|---|
| CT-07 | Office host → app host 8080 through the VPN | OPEN | | |
| CT-08 | VPC-B host → app host 8080 | BLOCKED | | |
| CT-09 | Office host → VPC-B host ping | OPEN | | |
| CT-10 | VPC-B host → capture host ping | BLOCKED | | |
| CT-11 | App host → directory API endpoint 80 | OPEN | | |
| CT-12 | App host → provider VPC directly | BLOCKED | | |
| CT-15 | App host → capture host ping over peering | OPEN | | |
| VPN-01 | `ipsec status` shows tunnel1 ESTABLISHED | Yes | | |
| VPN-02 | Stop tunnel 1 (`sudo ipsec down tunnel1`), office → app works again within 2 minutes | Yes | | |
| VPN-03 | Round-trip time office → app (`ping -c 20 10.0.10.25`) | Recorded | | |

Evidence to save in `evidence/week2/`: `ipsec statusall` output, the VPN connection page with tunnel state, the three TGW route tables, the endpoint list and the test table.
