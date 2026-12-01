import ipaddress
import json

import ntopng_collector
import unifi_protocol


def test_counts_only_increments_from_hosts_on_lan():
    network = ipaddress.IPv4Network("192.0.2.0/24")
    mac = "02:00:00:00:00:23"
    host = {"ip": "192.0.2.23", "mac": mac, "seen.first": 10, "seen.last": 100}
    host["ndpi"] = {"YouTube": dict(zip(ntopng_collector.COUNTERS, (100, 40, 4, 2)))}
    outside = dict(host, ip="198.51.100.2", mac="02:00:00:00:00:24")

    state, first = ntopng_collector.update(
        {}, {"a": host, "b": outside}, 100, network, set()
    )
    assert first["clients"] == 1
    assert first["new_bytes"] == 0

    host["ndpi"]["YouTube"] = dict(zip(ntopng_collector.COUNTERS, (150, 50, 8, 3)))
    state, second = ntopng_collector.update(state, {"a": host}, 120, network, set())
    assert second["new_bytes"] == 60
    assert state["report"] == [
        {
            "mac": mac,
            "ip": "192.0.2.23",
            "stats": [
                {
                    "cat": 4,
                    "app": 112,
                    "rxBytes": 50,
                    "txBytes": 10,
                    "rxPackets": 4,
                    "txPackets": 1,
                }
            ],
        }
    ]

    host["seen.first"] = 121
    _, restarted = ntopng_collector.update(state, {"a": host}, 130, network, set())
    assert restarted["new_bytes"] == 0


def test_inform_uses_only_a_recent_valid_opt_in_report(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    report = [{"mac": "02:00:00:00:00:23", "ip": "192.0.2.23", "stats": []}]
    monkeypatch.setattr(unifi_protocol.time, "time", lambda: 200)
    monkeypatch.delenv("UNIFI_GW_DPI_STATE", raising=False)
    assert unifi_protocol.dpi_inform() == {}

    monkeypatch.setenv("UNIFI_GW_DPI_STATE", str(path))
    assert unifi_protocol.dpi_inform() == {}

    path.write_text(
        json.dumps({"v": 1, "updated": 100, "report": report}), encoding="utf-8"
    )
    assert unifi_protocol.dpi_inform() == {"has_dpi": True, "dpi_stats": report}

    path.write_text(
        json.dumps({"v": 1, "updated": 79, "report": report}), encoding="utf-8"
    )
    assert unifi_protocol.dpi_inform() == {}

    path.write_text("broken", encoding="utf-8")
    assert unifi_protocol.dpi_inform() == {}
