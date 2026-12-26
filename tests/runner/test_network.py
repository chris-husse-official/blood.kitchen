import re
from ipaddress import ip_address, ip_network
from pathlib import Path

import pytest

from swarm_cafe.runner.network import machine_addresses, name_servers, refused

DEFAULTS = ("1.1.1.1", "9.9.9.9")


def is_refused(address: str, rules: str) -> bool:
    ranges = re.search(r"ip daddr \{ (.*) \} reject", rules)
    assert ranges
    return any(ip_address(address) in ip_network(one) for one in ranges[1].split(", "))


def test_every_address_of_the_machine_is_refused():
    rules = refused(["127.0.0.1", "203.0.113.7", "172.17.0.1", "fe80::1", "2001:db8::7"])
    for address in ("203.0.113.7", "10.1.2.3", "172.17.0.1", "172.31.0.9", "192.168.1.1", "100.114.71.67"):
        assert is_refused(address, rules), address
    for address in ("169.254.169.254", "224.0.0.251", "239.1.1.1", "255.255.255.255"):
        assert is_refused(address, rules), address
    for address in ("203.0.113.8", "1.1.1.1", "172.32.0.1", "100.128.0.1"):
        assert not is_refused(address, rules), address
    assert "meta nfproto ipv6 reject" in rules and "fe80" not in rules
    # Only the container's own local address comes before
    assert rules.index("oif lo accept") < rules.index("ipv6 reject")


def test_no_range_is_part_of_another():
    """nftables refuses such a set."""
    ranges = re.search(r"\{ (.*) \}", refused(["172.17.0.1", "10.0.0.1", "10.0.0.1"]))
    assert ranges
    found = [ip_network(one) for one in ranges[1].split(", ")]
    assert not [(a, b) for a in found for b in found if a is not b and a.overlaps(b)]


def test_the_addresses_of_this_machine():
    found = machine_addresses()
    assert "127.0.0.1" in found and len(found) == len(set(found))
    assert all(ip_address(address).version == 4 for address in found)
    assert not [address for address in found if address.endswith(".255")]


@pytest.mark.parametrize(
    "first, second, expected",
    [
        ("nameserver 185.12.64.1\nnameserver 185.12.64.2\n", None, ("185.12.64.1", "185.12.64.2")),
        ("# made by systemd\nnameserver 127.0.0.53\nsearch lan\n", "nameserver 185.12.64.1\n", ("185.12.64.1",)),
        ("nameserver 127.0.0.53\n", None, DEFAULTS),
        ("nameserver 127.0.0.53\n", "nameserver 192.168.1.1\n", DEFAULTS),
        ("nameserver 192.168.1.1\n", "nameserver 185.12.64.1\n", DEFAULTS),
        ("nameserver 192.168.1.1\nnameserver 185.12.64.1\n", None, ("185.12.64.1",)),
        ("nameserver 2606:4700:4700::1111\nnameserver fe80::1%eth0\n", None, DEFAULTS),
        (None, None, DEFAULTS),
    ],
)
def test_name_servers(tmp_path: Path, first: str | None, second: str | None, expected: tuple[str, ...]):
    files = (tmp_path / "first", tmp_path / "second")
    for file, text in zip(files, (first, second), strict=True):
        if text is not None:
            file.write_text(text)
    assert name_servers((), files) == expected
    assert name_servers(("8.8.8.8",), files) == ("8.8.8.8",)
