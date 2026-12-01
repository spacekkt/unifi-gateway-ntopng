import base64
import collections
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
import time
from urllib.parse import urlencode

STATE_NAME = "state.json"
COUNTERS = ("bytes.rcvd", "bytes.sent", "packets.rcvd", "packets.sent")
REPORT_FIELDS = ("rxBytes", "txBytes", "rxPackets", "txPackets")
ZERO = (0, 0, 0, 0)

# Category and application IDs come from the UniFi DPI catalog.
# Aliases for the same provider use the provider application.
APPS = {
    "alibaba": (13, 24),
    "avast": (14, 21),
    "appleicloud": (3, 150),
    "icloud": (3, 150),
    "icloudprivaterelay": (3, 150),
    "dns": (9, 61),
    "mdns": (9, 64),
    "dtls": (20, 187),
    "facebook": (24, 3),
    "fbookreelstory": (24, 3),
    "facebookmessenger": (0, 127),
    "google": (13, 15),
    "googlecall": (13, 15),
    "googlecloud": (13, 15),
    "googlemaps": (13, 15),
    "googleservices": (13, 15),
    "googledrive": (3, 15),
    "googlemeet": (17, 290),
    "googlechat": (0, 70),
    "http": (13, 222),
    "http3": (13, 755),
    "icmp": (9, 118),
    "imaps": (20, 160),
    "msonedrive": (3, 21),
    "onedrive": (3, 21),
    "microsoft": (13, 69),
    "microsoft365": (17, 254),
    "microsoftoffice365": (17, 254),
    "ntp": (9, 2),
    "netflix": (4, 132),
    "pops": (20, 162),
    "quic": (13, 190),
    "snmp": (9, 5),
    "stun": (20, 172),
    "spotify": (4, 130),
    "tls": (20, 185),
    "teams": (6, 37),
    "microsoftteams": (6, 37),
    "playstore": (13, 134),
    "googleplay": (13, 134),
    "windowsupdate": (14, 9),
    "whatsapp": (0, 41),
    "youtube": (4, 112),
    "youtubekids": (4, 303),
    "doh": (20, 199),
    "dot": (20, 197),
    "amazoncloudfront": (13, 66),
    "amazonvideo": (4, 193),
    "amazonprimemusic": (4, 75),
    "amazon": (13, 234),
    "instagram": (24, 158),
    "appleitunes": (4, 10),
    "itunes": (4, 10),
    "applemusic": (4, 42),
    "appletvplus": (4, 274),
    "appleimessage": (0, 27),
    "openvpn": (11, 55),
    "dropbox": (3, 84),
    "github": (3, 41),
    "discord": (6, 33),
    "slack": (0, 39),
    "telegram": (0, 40),
    "zoom": (17, 62),
    "steam": (8, 111),
    "smb": (9, 110),
    "smb2": (9, 112),
    "akamai": (13, 126),
}


def fetch(host, port, username, password, ca_file, interface_id):
    path = "/lua/rest/v2/get/host/custom_data.lua?" + urlencode(
        {
            "ifid": interface_id,
            "field_alias": "ip,mac,ndpi,seen.first,seen.last",
        }
    )
    credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
    context = ssl.create_default_context(cafile=ca_file)
    connection = http.client.HTTPSConnection(host, port, timeout=7, context=context)
    try:
        connection.request(
            "GET",
            path,
            headers={
                "Authorization": "Basic " + credentials,
                "Accept": "application/json",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"ntopng HTTP {response.status}")
        max_bytes = 4 * 1024 * 1024
        content = response.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise RuntimeError("ntopng response too large")
        body = json.loads(content)
    finally:
        connection.close()

    if not isinstance(body, dict):
        raise RuntimeError("ntopng returned an invalid response")
    if body.get("rc") != 0:
        raise RuntimeError(f"ntopng API rc {body.get('rc')}")
    rows = body.get("rsp")
    if isinstance(rows, list):
        return dict(enumerate(rows))
    if not isinstance(rows, dict):
        raise RuntimeError("unexpected host response: " + type(rows).__name__)
    return rows


def update(state, hosts, now, network, excluded):
    if state.get("v", 1) != 1:
        raise ValueError("unsupported bridge state")
    saved = state.get("raw", {})
    raw = {key: value for key, value in saved.items() if now - value[2] <= 86400}
    totals = state.get("totals", {})
    clients = {}
    mapped = set()
    unknown = collections.Counter()
    count = 0
    for host in hosts.values():
        if not isinstance(host, dict):
            continue
        ip = host.get("ip", "")
        try:
            address = ipaddress.IPv4Address(ip)
        except (ValueError, TypeError):
            continue
        if (
            address not in network
            or address in excluded
            or address in (network.network_address, network.broadcast_address)
        ):
            continue
        mac = str(host.get("mac", "")).lower()
        if (
            not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac)
            or int(mac[:2], 16) & 1
            or mac == "00:00:00:00:00:00"
        ):
            continue
        ndpi = host.get("ndpi")
        first = host.get("seen.first")
        if not isinstance(ndpi, dict) or type(first) is not int:
            continue
        last = host.get("seen.last", first)
        if type(last) is not int:
            last = first
        if mac not in clients or last > clients[mac][0]:
            clients[mac] = (last, ip)
        client_totals = totals.setdefault(mac, {})
        for label, item in ndpi.items():
            if not isinstance(item, dict):
                continue
            values = [item.get(field) for field in COUNTERS]
            if any(type(value) is not int or value < 0 for value in values):
                continue
            mapping = APPS.get(re.sub(r"[^a-z0-9]", "", label.lower()))
            key = mac + "|" + ip + "|" + label
            previous = saved.get(key)
            raw[key] = [first, values, now]
            delta = ZERO
            if (
                previous
                and previous[0] == first
                and all(a >= b for a, b in zip(values, previous[1]))
            ):
                delta = tuple(a - b for a, b in zip(values, previous[1]))
            if mapping is None:
                unknown[label] += delta[0] + delta[1]
                mapping = (255, 65535)
            else:
                mapped.add("%d:%d" % mapping)
            ident = "%d:%d" % mapping
            if ident not in client_totals:
                client_totals[ident] = [0, 0, 0, 0]
            client_totals[ident] = [a + b for a, b in zip(client_totals[ident], delta)]
            count += delta[0] + delta[1]
    report = []
    for mac, (_, ip) in sorted(clients.items()):
        stats = []
        for ident, values in sorted(totals[mac].items()):
            cat, app = map(int, ident.split(":"))
            stats.append(dict(cat=cat, app=app, **dict(zip(REPORT_FIELDS, values))))
        if stats:
            report.append(dict(mac=mac, ip=ip, stats=stats))
    return dict(v=1, updated=now, raw=raw, totals=totals, report=report), dict(
        clients=len(report),
        mapped=len(mapped),
        new_bytes=count,
        named_bytes=count - sum(unknown.values()),
        unmapped_bytes=sum(unknown.values()),
        unmapped_top=[name for name, _ in unknown.most_common(6)],
    )


def save(path, state):
    fd, temporary = tempfile.mkstemp(prefix=".dpi-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(state, stream, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        dirfd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def main():
    host = os.environ["UNIFI_NTOPNG_HOST"].strip()
    username = os.environ["UNIFI_NTOPNG_USER"].strip()
    port = int(os.environ.get("UNIFI_NTOPNG_PORT", "3001"))
    interface_id = int(os.environ.get("UNIFI_NTOPNG_INTERFACE_ID", "0"))
    network = ipaddress.IPv4Network(os.environ["UNIFI_NTOPNG_NETWORK"])
    excluded = {
        ipaddress.IPv4Address(ip.strip())
        for ip in os.environ.get("UNIFI_NTOPNG_EXCLUDE", "").split(",")
        if ip.strip()
    }
    try:
        excluded.add(ipaddress.IPv4Address(host))
    except ipaddress.AddressValueError:
        pass
    if (
        not host
        or not username
        or ":" in username
        or not 1 <= port <= 65535
        or interface_id < 0
    ):
        raise ValueError("invalid ntopng host, username, port or interface ID")
    ca_file = os.environ.get("UNIFI_NTOPNG_CA") or None
    credential = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "ntopng"
    password = credential.read_text(encoding="utf-8").rstrip("\r\n")
    if not password:
        raise RuntimeError("missing ntopng service credential")

    state_path = Path(os.environ["STATE_DIRECTORY"]) / STATE_NAME
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        state = {}
    hosts = fetch(host, port, username, password, ca_file, interface_id)
    state, metrics = update(state, hosts, int(time.time()), network, excluded)
    save(state_path, state)
    print("DPI_POLL " + json.dumps(metrics, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
