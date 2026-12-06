#!/usr/bin/env python3
"""Remote-access VPN, free path: OpenVPN (open source) on the NAT instance.

    ENABLE_OPENVPN=true ./scripts/deploy.sh network     # opens UDP 1194 first
    python3 scripts/setup_openvpn.py                    # writes client1.ovpn

Authentication uses certificates from our own small CA (easy-rsa). Connected
users get an address from 10.8.0.0/24 and can reach only port 8080 on the app
subnets (10.0.10.0/23). Import client1.ovpn into the OpenVPN Connect client.
The file contains a private key: it is in .gitignore, never commit it.
"""
import os
import sys

SERVER_SETUP = r"""set -e
export DEBIAN_FRONTEND=noninteractive
command -v openvpn >/dev/null || (apt-get update -y >/dev/null && apt-get install -y openvpn easy-rsa >/dev/null)
if [ ! -d /etc/openvpn/pki ]; then
  rm -rf /etc/openvpn/easy-rsa && make-cadir /etc/openvpn/easy-rsa && cd /etc/openvpn/easy-rsa
  export EASYRSA_BATCH=1 EASYRSA_REQ_CN="DEPI-P2 lab CA"
  ./easyrsa init-pki >/dev/null 2>&1
  ./easyrsa build-ca nopass >/dev/null 2>&1
  ./easyrsa build-server-full server nopass >/dev/null 2>&1
  ./easyrsa build-client-full client1 nopass >/dev/null 2>&1
  cp -r pki /etc/openvpn/pki
fi
cat > /etc/openvpn/server/server.conf <<'CONF'
port 1194
proto udp
dev tun
ca /etc/openvpn/pki/ca.crt
cert /etc/openvpn/pki/issued/server.crt
key /etc/openvpn/pki/private/server.key
dh none
topology subnet
server 10.8.0.0 255.255.255.0
push "route 10.0.10.0 255.255.254.0"
keepalive 10 60
data-ciphers AES-256-GCM
tls-version-min 1.2
user nobody
group nogroup
persist-key
persist-tun
verb 3
CONF
systemctl enable openvpn-server@server >/dev/null 2>&1
systemctl restart openvpn-server@server
# Least privilege: VPN users reach only the portal port on the app subnets.
iptables -C FORWARD -i tun0 -d 10.0.10.0/23 -p tcp --dport 8080 -j ACCEPT 2>/dev/null || iptables -I FORWARD 1 -i tun0 -d 10.0.10.0/23 -p tcp --dport 8080 -j ACCEPT
iptables -C FORWARD -i tun0 -j DROP 2>/dev/null || iptables -I FORWARD 2 -i tun0 -j DROP
echo "=====CA=====";   cat /etc/openvpn/pki/ca.crt
echo "=====CERT====="; sed -n '/BEGIN CERTIFICATE/,/END CERTIFICATE/p' /etc/openvpn/pki/issued/client1.crt
echo "=====KEY=====";  cat /etc/openvpn/pki/private/client1.key
echo "=====END====="
"""

CLIENT_TEMPLATE = """client
dev tun
proto udp
remote {server_ip} 1194
nobind
persist-key
persist-tun
remote-cert-tls server
data-ciphers AES-256-GCM
verb 3
<ca>
{ca}
</ca>
<cert>
{cert}
</cert>
<key>
{key}
</key>
"""


def section(text, start, end):
    return text.split(f"====={start}=====")[1].split(f"====={end}=====")[0].strip()


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lib.aws import all_outputs, ssm_run
    out = all_outputs()
    if not out.get("NatInstanceId"):
        raise SystemExit("Deploy the network stack first.")
    code, text = ssm_run(out["NatInstanceId"], SERVER_SETUP, timeout=300)
    if code != 0 or "=====END=====" not in text:
        raise SystemExit("OpenVPN setup failed:\n" + text[-800:])
    profile = CLIENT_TEMPLATE.format(server_ip=out["NatPublicIp"], ca=section(text, "CA", "CERT"),
                                     cert=section(text, "CERT", "KEY"), key=section(text, "KEY", "END"))
    with open("client1.ovpn", "w") as handle:
        handle.write(profile)
    os.chmod("client1.ovpn", 0o600)
    print("OpenVPN server is running on", out["NatPublicIp"], "UDP 1194")
    print("Client profile written to client1.ovpn (keep it private).")
    print("Test after connecting:  curl http://10.0.10.25:8080/health")


if __name__ == "__main__":
    main()
