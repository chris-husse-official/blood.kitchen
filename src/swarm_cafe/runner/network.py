"""What containers can reach: the internet, but nothing of this machine and its local network."""

from collections.abc import Iterable
from ipaddress import IPv4Network, collapse_addresses, ip_address
from pathlib import Path

PRIVATE = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",  # carrier-grade, and Tailscale's
    "169.254.0.0/16",  # link-local, and the metadata of cloud machines
    "224.0.0.0/4",  # multicast
    "240.0.0.0/4",  # reserved, and broadcast
)
PUBLIC_SERVERS = ("1.1.1.1", "9.9.9.9")
RESOLV_CONF = (Path("/etc/resolv.conf"), Path("/run/systemd/resolve/resolv.conf"))
_SYSTEMD = "127.0.0.53"
_LOCAL_ADDRESSES = Path("/proc/net/fib_trie")


def refused(addresses: Iterable[str]) -> str:
    """The rules for nftables. `addresses` are this machine's."""
    machine = [IPv4Network(address) for address in addresses if ip_address(address).version == 4]
    # Joined, because nftables refuses a set in which one range is part of another
    ranges = collapse_addresses([*map(IPv4Network, PRIVATE), *machine])
    return f"""\
table inet swarm {{
  chain out {{
    type filter hook output priority 0; policy accept;
    oif lo accept
    meta nfproto ipv6 reject
    ip daddr {{ {", ".join(map(str, ranges))} }} reject
  }}
}}
"""


def machine_addresses() -> list[str]:
    """Every IPv4 address of this machine, whatever it belongs to. All of IPv6 is refused anyway."""
    found: dict[str, None] = {}
    last = ""
    for line in _LOCAL_ADDRESSES.read_text().splitlines():
        kind, _, rest = line.strip().partition(" ")
        if kind in ("|--", "+--"):
            last = rest.split("/")[0].strip()
        elif line.split() == ["/32", "host", "LOCAL"]:
            found[last] = None
    return list(found)


def name_servers(chosen: tuple[str, ...], files: tuple[Path, ...] = RESOLV_CONF) -> tuple[str, ...]:
    """The chosen ones, or else this machine's as far as containers can reach them."""
    if chosen:
        return chosen
    for file in files:
        servers = _servers(file)
        if servers and set(servers) != {_SYSTEMD}:
            return tuple(server for server in servers if _reachable(server)) or PUBLIC_SERVERS
    return PUBLIC_SERVERS


def _servers(file: Path) -> list[str]:
    try:
        lines = [line.split() for line in file.read_text().splitlines()]
    except FileNotFoundError:
        return []
    return [words[1] for words in lines if len(words) > 1 and words[0] == "nameserver"]


def _reachable(server: str) -> bool:
    try:
        address = ip_address(server)
    except ValueError:
        return False
    return address.version == 4 and address.is_global and not address.is_multicast
