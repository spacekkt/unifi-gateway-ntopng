# unifi-gateway-ntopng

[Česká dokumentace](README.cs.md)

UniFi gateway emulator for Linux routers with ntopng integration for application traffic reporting in UniFi Network.

This fork adds an optional ntopng collector to [amd989/unifi-gateway v0.3.0](https://github.com/amd989/unifi-gateway/releases/tag/v0.3.0). ntopng observes the traffic and classifies it with nDPI. The collector reads per-host counters over HTTPS, maps supported applications to UniFi IDs, and writes a local report. The emulator includes that report in its regular inform messages to UniFi Network.

The integration was developed on a Linux router with a self-hosted UniFi OS Server and the emulated Gateway Lite (`UXG`). Different UniFi Network versions may display the counters differently. See [the upstream documentation](UPSTREAM.md) for ordinary gateway configuration and troubleshooting.

## Requirements

- Debian or Ubuntu with Python 3 and systemd. The example uses a Python virtual environment for the emulator.
- A UniFi Network instance reachable from the emulator on the controller's inform port, typically TCP `8080`.
- An existing ntopng instance monitoring the LAN interface or a mirror of that traffic. Its [REST API v2](https://www.ntop.org/guides/ntopng/api/rest/api_v2.html) must expose `ip`, `mac`, `ndpi`, `seen.first` and `seen.last` for the monitored hosts.
- An ntopng account that can read the monitored interface and a trusted HTTPS certificate for the ntopng hostname. The collector reports one IPv4 network.

## Install the gateway

Install the source and dependencies on the Linux router. The example uses `/opt/unifi-gateway-ntopng` throughout.

```sh
sudo apt update
sudo apt install git python3 python3-venv iproute2 iputils-ping
sudo git clone --branch ntopng-v0.3.0.1 https://github.com/spacekkt/unifi-gateway-ntopng.git /opt/unifi-gateway-ntopng
cd /opt/unifi-gateway-ntopng
sudo python3 -m venv .venv
sudo .venv/bin/python -m pip install -r requirements.txt
```

For a fresh installation, create the service user, install the upstream configuration template, then edit it.

```sh
id unifi-gateway >/dev/null 2>&1 || sudo useradd --system --user-group \
  --home-dir /var/lib/unifi-gateway --no-create-home --shell /usr/sbin/nologin unifi-gateway
sudo install -d -o unifi-gateway -g unifi-gateway -m 0750 /etc/unifi-gateway
sudo test -e /etc/unifi-gateway/unifi-gateway.conf || sudo install \
  -o unifi-gateway -g unifi-gateway -m 0640 \
  conf/unifi-gateway.sample.conf /etc/unifi-gateway/unifi-gateway.conf
sudoedit /etc/unifi-gateway/unifi-gateway.conf
```

For Gateway Lite, set `device = UXG`, `device_display = Gateway Lite` and the firmware version your controller expects. Set `lan_ip`, `lan_mac` and the real interface names in `ports` for your router. With Gateway Lite, the emulated `eth0` is LAN and `eth1` is WAN. The production integration uses a Linux bridge for LAN and a PPP interface for WAN. Replace those interface names with your own. The full [Gateway Lite configuration](UPSTREAM.md#emulating-a-gateway-lite-uxg-instead-of-a-usg) is in the upstream guide.

Install and start the source service on a fresh machine.

```sh
sudo install -m 0644 deployment/unifi-gateway-source.service /etc/systemd/system/unifi-gateway.service
sudo systemctl daemon-reload
sudo systemctl enable --now unifi-gateway.service
```

For an existing installation, keep the current service, service user and gateway configuration. Inspect `systemctl cat unifi-gateway.service` and back up the configuration before switching its executable. Use `sudo systemctl edit unifi-gateway.service` to set the source entry point and enable the local DPI report. The collector example below uses `unifi-gateway` as its service user. Match that user to your gateway service if it uses another account.

```ini
[Service]
ExecStart=
ExecStart=/opt/unifi-gateway-ntopng/.venv/bin/python /opt/unifi-gateway-ntopng/unifi_gateway.py run
Environment=UNIFI_GW_DPI_STATE=/var/lib/unifi-gateway-ntopng/state.json
```

Run `sudo systemctl restart unifi-gateway.service` after changing the existing unit. An adopted gateway can keep its identity and controller settings when its configuration is retained. For new adoption, follow the [upstream adoption steps](UPSTREAM.md#3-adopt-to-controller). For example, with the fresh source service and a controller on the local network:

```sh
sudo -u unifi-gateway env UNIFI_GW_CONFIG=/etc/unifi-gateway/unifi-gateway.conf \
  /opt/unifi-gateway-ntopng/.venv/bin/python \
  /opt/unifi-gateway-ntopng/unifi_gateway.py set-adopt -s http://controller.example.net:8080/inform
```

Complete adoption in UniFi Network. If it asks for another inform while adoption is pending, repeat the command. Use the actual controller hostname in the URL.

## Enable the ntopng collector

Create a dedicated ntopng user that can read the desired interface. Configure its HTTPS hostname, port, user, monitored interface ID and IPv4 network in the example environment file. If ntopng uses a private CA, install the CA certificate locally and set `UNIFI_NTOPNG_CA` to its path. Keep the ntopng hostname consistent with the certificate.

```sh
cd /opt/unifi-gateway-ntopng
sudo test -e /etc/unifi-gateway/ntopng.env || sudo install -m 0644 \
  deployment/ntopng.env.example /etc/unifi-gateway/ntopng.env
sudoedit /etc/unifi-gateway/ntopng.env
sudo test -e /etc/unifi-gateway/ntopng.password || sudo install -m 0600 \
  /dev/null /etc/unifi-gateway/ntopng.password
sudoedit /etc/unifi-gateway/ntopng.password
```

Put just the ntopng password in `ntopng.password`. systemd passes it to the collector through `LoadCredential`. The collector uses the system trust store when `UNIFI_NTOPNG_CA` is unset. `UNIFI_NTOPNG_EXCLUDE` is an optional comma-separated list of IPv4 addresses to omit, such as the router itself. An ntopng host specified as an IPv4 address is omitted automatically.

```sh
sudo install -m 0644 deployment/unifi-gateway-ntopng.service deployment/unifi-gateway-ntopng.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start unifi-gateway-ntopng.service
sudo systemctl enable --now unifi-gateway-ntopng.timer
sudo journalctl -u unifi-gateway-ntopng.service -n 20 --no-pager
```

Look for `DPI_POLL` in the logs. The first successful sample establishes the counter baseline. Generate normal traffic from a client on the monitored network, wait for the next poll and look for nonzero `new_bytes`. Then check application traffic in UniFi Network. If `clients` stays at zero, check the selected interface and subnet, host MAC addresses, and whether ntopng is actually observing that client traffic.

## Counter behavior

- Counters track changes after the first sample. A change in the host's first-seen timestamp or a counter reset starts a new baseline.
- Supported nDPI application labels map to UniFi catalog IDs. Unmapped traffic is reported under the generic category.
- The emulator uses application reports up to 120 seconds old. It continues sending normal gateway updates when the report is missing, malformed or stale.
- The local report contains client addresses and application counters. Keep it on the router with its normal service permissions.

## Development

```sh
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

MIT. See [LICENSE](LICENSE) and [upstream credits](UPSTREAM.md#acknowledgments).
