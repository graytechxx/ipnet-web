"""
ipnet web — subnet calculator wrapped as Flask service.
Mirrors the CLI commands: calc, vlsm, split, summary, check, convert.
"""
import ipaddress
import re
from typing import List, Optional

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)


# ─── Core logic (ported from /root/bin/ipnet) ─────────────────────────────

def mask_to_binary(mask: str) -> str:
    return ".".join(f"{int(o):08b}" for o in mask.split("."))


def wildcard_mask(net: ipaddress.IPv4Network) -> str:
    return str(ipaddress.IPv4Address(int(net.hostmask)))


def ip_class(ip: ipaddress.IPv4Address) -> str:
    first = int(str(ip).split(".")[0])
    if first < 128:
        return "A"
    if first < 192:
        return "B"
    if first < 224:
        return "C"
    if first < 240:
        return "D (multicast)"
    return "E (experimental)"


def ip_type(ip: ipaddress.IPv4Address) -> str:
    if ip.is_loopback:
        return "loopback"
    if ip.is_private:
        return "private (RFC1918)"
    if ip.is_link_local:
        return "link-local (APIPA)"
    if ip.is_multicast:
        return "multicast"
    if ip.is_reserved:
        return "reserved"
    return "public"


def required_prefix(hosts: int) -> int:
    needed = hosts + 2
    bits = 0
    while (1 << bits) < needed:
        bits += 1
    return 32 - bits


def do_calc(target: str) -> dict:
    net = ipaddress.IPv4Network(target, strict=False)
    original_ip = ipaddress.IPv4Interface(target).ip
    prefix = net.prefixlen
    mask = str(net.netmask)

    if prefix == 32:
        usable = 1
        first_host = last_host = str(original_ip)
        broadcast = "n/a (host route)"
    elif prefix == 31:
        usable = 2
        hosts = list(net.hosts())
        first_host = str(hosts[0]) if hosts else str(net.network_address)
        last_host = str(hosts[-1]) if hosts else str(net.broadcast_address)
        broadcast = "n/a (RFC 3021 P2P)"
    else:
        usable = net.num_addresses - 2
        first_host = str(net.network_address + 1)
        last_host = str(net.broadcast_address - 1)
        broadcast = str(net.broadcast_address)

    return {
        "input": f"{original_ip}/{prefix}",
        "network": str(net.network_address),
        "broadcast": broadcast,
        "mask": mask,
        "prefix": prefix,
        "wildcard": wildcard_mask(net),
        "binary": mask_to_binary(mask),
        "first_host": first_host,
        "last_host": last_host,
        "total": net.num_addresses,
        "usable": usable,
        "class": ip_class(net.network_address),
        "type": ip_type(net.network_address),
    }


def do_vlsm(base: str, hosts_csv: str) -> dict:
    base_net = ipaddress.IPv4Network(base, strict=False)
    requirements = sorted(
        [int(x.strip()) for x in hosts_csv.split(",") if x.strip()],
        reverse=True
    )
    if not requirements:
        raise ValueError("hosts list empty")

    cursor = int(base_net.network_address)
    base_end = int(base_net.broadcast_address)
    rows = []

    for hosts in requirements:
        prefix = required_prefix(hosts)
        block_size = 1 << (32 - prefix)
        if cursor % block_size != 0:
            cursor = (cursor // block_size + 1) * block_size
        if cursor + block_size - 1 > base_end:
            rows.append({
                "hosts": hosts, "prefix": prefix, "network": None,
                "mask": None, "first": None, "last": None, "broadcast": None,
                "error": "OVERFLOW — base network too small"
            })
            continue
        sub = ipaddress.IPv4Network((cursor, prefix))
        first = str(sub.network_address + 1) if prefix < 31 else str(sub.network_address)
        last = str(sub.broadcast_address - 1) if prefix < 31 else str(sub.broadcast_address)
        rows.append({
            "hosts": hosts, "prefix": prefix,
            "network": str(sub.network_address),
            "mask": str(sub.netmask),
            "first": first, "last": last,
            "broadcast": str(sub.broadcast_address),
            "error": None,
        })
        cursor += block_size

    used = cursor - int(base_net.network_address)
    total = base_net.num_addresses
    return {
        "base": str(base_net),
        "rows": rows,
        "used": used,
        "total": total,
        "remaining": total - used,
        "percent": used * 100 // total if total else 0,
    }


def do_split(network: str, new_prefix: str) -> dict:
    net = ipaddress.IPv4Network(network, strict=False)
    new_p = int(str(new_prefix).lstrip("/"))
    if new_p <= net.prefixlen:
        raise ValueError(f"new prefix /{new_p} must be longer than /{net.prefixlen}")
    if new_p > 32:
        raise ValueError("prefix max /32")

    subnets = list(net.subnets(new_prefix=new_p))
    truncated = False
    if len(subnets) > 256:
        subnets_view = subnets[:256]
        truncated = True
    else:
        subnets_view = subnets

    rows = []
    for i, sub in enumerate(subnets_view, 1):
        usable = sub.num_addresses - 2 if new_p < 31 else sub.num_addresses
        rows.append({
            "n": i,
            "network": f"{sub.network_address}/{new_p}",
            "broadcast": str(sub.broadcast_address),
            "hosts": usable,
        })

    return {
        "network": str(net),
        "new_prefix": new_p,
        "total_subnets": len(subnets),
        "rows": rows,
        "truncated": truncated,
    }


def do_summary(networks: List[str]) -> dict:
    nets = [ipaddress.IPv4Network(n.strip(), strict=False) for n in networks if n.strip()]
    if not nets:
        raise ValueError("no networks given")
    collapsed = list(ipaddress.collapse_addresses(nets))
    return {
        "input": [str(n) for n in nets],
        "result": [
            {"network": str(c), "mask": str(c.netmask), "hosts": c.num_addresses}
            for c in collapsed
        ],
        "contiguous": len(collapsed) == 1,
    }


def do_check(ip: str, network: str) -> dict:
    addr = ipaddress.IPv4Address(ip.strip())
    net = ipaddress.IPv4Network(network.strip(), strict=False)
    return {
        "ip": str(addr),
        "network": str(net),
        "inside": addr in net,
        "range_start": str(net.network_address),
        "range_end": str(net.broadcast_address),
    }


def do_convert(value: str) -> dict:
    val = value.strip()
    if val.startswith("/") or val.isdigit():
        prefix = int(val.lstrip("/"))
        if not 0 <= prefix <= 32:
            raise ValueError("prefix out of range (0-32)")
        net = ipaddress.IPv4Network(f"0.0.0.0/{prefix}")
        mask = str(net.netmask)
    else:
        net = ipaddress.IPv4Network(f"0.0.0.0/{val}")
        mask = val
        prefix = net.prefixlen

    total = net.num_addresses
    if prefix == 32:
        usable = 1
    elif prefix == 31:
        usable = 2
    else:
        usable = max(total - 2, 0)

    return {
        "prefix": prefix,
        "mask": mask,
        "wildcard": wildcard_mask(net),
        "binary": mask_to_binary(mask),
        "total": total,
        "usable": usable,
    }


# ─── Routes ──────────────────────────────────────────────────────────────

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/healthz")
def healthz():
    return "ok", 200


def _err(msg, code=400):
    return jsonify({"ok": False, "error": str(msg)}), code


@app.route("/api/calc", methods=["POST"])
def api_calc():
    try:
        data = request.get_json(force=True, silent=True) or {}
        target = (data.get("target") or "").strip()
        if not target:
            return _err("target required (e.g. 192.168.1.10/24)")
        return jsonify({"ok": True, "data": do_calc(target)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


@app.route("/api/vlsm", methods=["POST"])
def api_vlsm():
    try:
        data = request.get_json(force=True, silent=True) or {}
        base = (data.get("base") or "").strip()
        hosts = (data.get("hosts") or "").strip()
        if not base or not hosts:
            return _err("base and hosts required (e.g. base=10.0.0.0/16 hosts=100,50,25)")
        return jsonify({"ok": True, "data": do_vlsm(base, hosts)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


@app.route("/api/split", methods=["POST"])
def api_split():
    try:
        data = request.get_json(force=True, silent=True) or {}
        net = (data.get("network") or "").strip()
        new_prefix = (data.get("new_prefix") or "").strip()
        if not net or not new_prefix:
            return _err("network and new_prefix required")
        return jsonify({"ok": True, "data": do_split(net, new_prefix)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


@app.route("/api/summary", methods=["POST"])
def api_summary():
    try:
        data = request.get_json(force=True, silent=True) or {}
        nets = data.get("networks") or []
        if isinstance(nets, str):
            # tolerate comma-separated string
            nets = [x.strip() for x in re.split(r"[,\s]+", nets) if x.strip()]
        if not nets:
            return _err("networks list required")
        return jsonify({"ok": True, "data": do_summary(nets)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


@app.route("/api/check", methods=["POST"])
def api_check():
    try:
        data = request.get_json(force=True, silent=True) or {}
        ip = (data.get("ip") or "").strip()
        net = (data.get("network") or "").strip()
        if not ip or not net:
            return _err("ip and network required")
        return jsonify({"ok": True, "data": do_check(ip, net)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


@app.route("/api/convert", methods=["POST"])
def api_convert():
    try:
        data = request.get_json(force=True, silent=True) or {}
        value = (data.get("value") or "").strip()
        if not value:
            return _err("value required (e.g. /27 or 255.255.255.224)")
        return jsonify({"ok": True, "data": do_convert(value)})
    except (ValueError, ipaddress.AddressValueError, ipaddress.NetmaskValueError) as e:
        return _err(e)


if __name__ == "__main__":
    # Dev only — production uses gunicorn via systemd.
    app.run(host="127.0.0.1", port=8090, debug=False)
