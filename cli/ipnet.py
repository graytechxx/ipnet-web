#!/usr/bin/env python3
"""
ipnet — Subnet calculator & networking helper for CCNA/CCNP study + daily ops.

Commands:
  calc      Show full info for an IP/CIDR
  vlsm      Allocate VLSM subnets for host requirements
  split     Split network into N equal sub-subnets
  summary   Aggregate multiple networks into supernet
  check     Test if IP is inside a network
  convert   Convert between mask formats (dotted/CIDR/binary/wildcard)
  quiz      CCNA-style practice questions
"""
import argparse
import ipaddress
import random
import sys
from typing import List, Optional

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    HAS_RICH = True
    console = Console()
except ImportError:
    HAS_RICH = False
    console = None


def out(msg=""):
    if HAS_RICH:
        console.print(msg)
    else:
        print(msg)


# ─── Helpers ──────────────────────────────────────────────────────────────

def mask_to_binary(mask: str) -> str:
    """Convert dotted mask 255.255.255.0 -> binary 11111111.11111111.11111111.00000000"""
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


# ─── calc ────────────────────────────────────────────────────────────────

def cmd_calc(args):
    try:
        net = ipaddress.IPv4Network(args.target, strict=False)
        original_ip = ipaddress.IPv4Interface(args.target).ip
    except ValueError as e:
        out(f"[red]Error: {e}[/red]" if HAS_RICH else f"Error: {e}")
        sys.exit(1)

    prefix = net.prefixlen
    mask = str(net.netmask)
    wildcard = wildcard_mask(net)
    total = net.num_addresses
    if prefix == 32:
        usable = 1
        first_host = last_host = original_ip
        broadcast = "n/a (host route)"
    elif prefix == 31:
        usable = 2  # RFC 3021 point-to-point
        first_host = list(net.hosts())[0] if list(net.hosts()) else net.network_address
        last_host = list(net.hosts())[-1] if list(net.hosts()) else net.broadcast_address
        broadcast = "n/a (RFC 3021 P2P)"
    else:
        usable = total - 2
        first_host = net.network_address + 1
        last_host = net.broadcast_address - 1
        broadcast = str(net.broadcast_address)

    if HAS_RICH:
        t = Table(box=box.ROUNDED, show_header=False, title=f"📡  {original_ip}/{prefix}", title_style="bold cyan")
        t.add_column("Field", style="cyan", no_wrap=True)
        t.add_column("Value", style="white")
        t.add_row("Network address", f"[bold]{net.network_address}[/bold]")
        t.add_row("Broadcast address", f"[bold]{broadcast}[/bold]")
        t.add_row("Subnet mask", f"{mask}  [dim](/{prefix})[/dim]")
        t.add_row("Wildcard mask", f"{wildcard}  [dim](Cisco ACL)[/dim]")
        t.add_row("Mask binary", mask_to_binary(mask))
        t.add_row("First usable host", f"[green]{first_host}[/green]")
        t.add_row("Last usable host", f"[green]{last_host}[/green]")
        t.add_row("Total addresses", f"{total:,}")
        t.add_row("Usable hosts", f"[bold green]{usable:,}[/bold green]")
        t.add_row("Class", ip_class(net.network_address))
        t.add_row("Type", ip_type(net.network_address))
        console.print(t)
    else:
        print(f"Network        : {net.network_address}/{prefix}")
        print(f"Broadcast      : {broadcast}")
        print(f"Mask           : {mask}  (/{prefix})")
        print(f"Wildcard       : {wildcard}")
        print(f"Mask binary    : {mask_to_binary(mask)}")
        print(f"First host     : {first_host}")
        print(f"Last host      : {last_host}")
        print(f"Total / usable : {total:,} / {usable:,}")
        print(f"Class / type   : {ip_class(net.network_address)} / {ip_type(net.network_address)}")


# ─── vlsm ────────────────────────────────────────────────────────────────

def required_prefix(hosts: int) -> int:
    """Minimum prefix length to fit `hosts` usable hosts (network+broadcast reserved)."""
    needed = hosts + 2
    bits = 0
    while (1 << bits) < needed:
        bits += 1
    return 32 - bits


def cmd_vlsm(args):
    try:
        base = ipaddress.IPv4Network(args.base, strict=False)
    except ValueError as e:
        out(f"Error: {e}")
        sys.exit(1)

    try:
        requirements = sorted(
            [int(x.strip()) for x in args.hosts.split(",")],
            reverse=True
        )
    except ValueError:
        out("Error: hosts must be comma-separated integers, e.g. 100,50,25,10")
        sys.exit(1)

    cursor = int(base.network_address)
    base_end = int(base.broadcast_address)
    allocations = []

    for hosts in requirements:
        prefix = required_prefix(hosts)
        block_size = 1 << (32 - prefix)
        # Align cursor to block boundary
        if cursor % block_size != 0:
            cursor = (cursor // block_size + 1) * block_size
        if cursor + block_size - 1 > base_end:
            allocations.append((hosts, prefix, None, "OVERFLOW — base network too small"))
            continue
        sub = ipaddress.IPv4Network((cursor, prefix))
        allocations.append((hosts, prefix, sub, None))
        cursor += block_size

    if HAS_RICH:
        t = Table(box=box.ROUNDED, title=f"📐  VLSM: {base} → {requirements}", title_style="bold cyan")
        t.add_column("# Hosts", justify="right", style="yellow")
        t.add_column("Prefix", style="cyan")
        t.add_column("Network", style="bold white")
        t.add_column("Mask", style="dim")
        t.add_column("First → Last host", style="green")
        t.add_column("Broadcast", style="dim")
        for hosts, prefix, sub, err in allocations:
            if err:
                t.add_row(str(hosts), f"/{prefix}", "[red]—[/red]", "—", "—", f"[red]{err}[/red]")
            else:
                first = sub.network_address + 1 if prefix < 31 else sub.network_address
                last = sub.broadcast_address - 1 if prefix < 31 else sub.broadcast_address
                t.add_row(
                    str(hosts), f"/{prefix}", str(sub.network_address),
                    str(sub.netmask), f"{first} → {last}", str(sub.broadcast_address)
                )
        console.print(t)
        used = cursor - int(base.network_address)
        total = base.num_addresses
        console.print(f"\n[dim]Used {used:,} / {total:,} addresses ({used*100//total}%) · "
                      f"Remaining: {total - used:,}[/dim]")
    else:
        for hosts, prefix, sub, err in allocations:
            if err:
                print(f"  {hosts:>5} hosts /{prefix}  ERROR: {err}")
            else:
                print(f"  {hosts:>5} hosts /{prefix}  {sub}  mask={sub.netmask}")


# ─── split ───────────────────────────────────────────────────────────────

def cmd_split(args):
    try:
        net = ipaddress.IPv4Network(args.network, strict=False)
        new_prefix = int(args.new_prefix.lstrip("/"))
    except ValueError as e:
        out(f"Error: {e}")
        sys.exit(1)

    if new_prefix <= net.prefixlen:
        out(f"Error: new prefix /{new_prefix} must be longer than /{net.prefixlen}")
        sys.exit(1)
    if new_prefix > 32:
        out("Error: prefix max /32")
        sys.exit(1)

    subnets = list(net.subnets(new_prefix=new_prefix))

    if HAS_RICH:
        t = Table(box=box.ROUNDED, title=f"✂️  Split {net} → /{new_prefix} ({len(subnets)} subnets)",
                  title_style="bold cyan")
        t.add_column("#", justify="right", style="dim")
        t.add_column("Network", style="bold white")
        t.add_column("Broadcast", style="dim")
        t.add_column("Hosts", justify="right", style="green")
        for i, sub in enumerate(subnets, 1):
            usable = sub.num_addresses - 2 if new_prefix < 31 else sub.num_addresses
            t.add_row(str(i), f"{sub.network_address}/{new_prefix}",
                      str(sub.broadcast_address), f"{usable:,}")
            if i >= 256 and len(subnets) > 256:
                t.add_row("...", f"({len(subnets) - 256} more)", "", "")
                break
        console.print(t)
    else:
        for i, sub in enumerate(subnets, 1):
            print(f"  {i:>4}  {sub}  bcast={sub.broadcast_address}")


# ─── summary ─────────────────────────────────────────────────────────────

def cmd_summary(args):
    try:
        nets = [ipaddress.IPv4Network(n, strict=False) for n in args.networks]
    except ValueError as e:
        out(f"Error: {e}")
        sys.exit(1)

    collapsed = list(ipaddress.collapse_addresses(nets))

    if HAS_RICH:
        out(f"\n[bold cyan]📦 Aggregating {len(nets)} network(s):[/bold cyan]")
        for n in nets:
            out(f"  · {n}")
        out(f"\n[bold green]→ Summary:[/bold green]")
        for c in collapsed:
            out(f"  [bold white]{c}[/bold white]  mask={c.netmask}  hosts={c.num_addresses:,}")
        if len(collapsed) > 1:
            out(f"\n[yellow]Note: not contiguous — {len(collapsed)} blocks needed[/yellow]")
    else:
        for c in collapsed:
            print(f"  {c}  mask={c.netmask}")


# ─── check ───────────────────────────────────────────────────────────────

def cmd_check(args):
    try:
        ip = ipaddress.IPv4Address(args.ip)
        net = ipaddress.IPv4Network(args.network, strict=False)
    except ValueError as e:
        out(f"Error: {e}")
        sys.exit(1)

    inside = ip in net
    if HAS_RICH:
        if inside:
            console.print(Panel.fit(
                f"[bold green]✓ YES[/bold green]\n[white]{ip}[/white] is inside [bold]{net}[/bold]",
                border_style="green"
            ))
        else:
            console.print(Panel.fit(
                f"[bold red]✗ NO[/bold red]\n[white]{ip}[/white] is [bold]NOT[/bold] inside [bold]{net}[/bold]\n"
                f"[dim]Network range: {net.network_address} → {net.broadcast_address}[/dim]",
                border_style="red"
            ))
    else:
        print("YES" if inside else "NO")


# ─── convert ─────────────────────────────────────────────────────────────

def cmd_convert(args):
    val = args.value.strip()
    try:
        # Try CIDR /24
        if val.startswith("/") or val.isdigit():
            prefix = int(val.lstrip("/"))
            if not 0 <= prefix <= 32:
                raise ValueError("prefix out of range")
            net = ipaddress.IPv4Network(f"0.0.0.0/{prefix}")
            mask = str(net.netmask)
        else:
            # Dotted mask
            net = ipaddress.IPv4Network(f"0.0.0.0/{val}")
            mask = val
            prefix = net.prefixlen
    except ValueError as e:
        out(f"Error: {e}")
        sys.exit(1)

    wildcard = wildcard_mask(net)
    binary = mask_to_binary(mask)
    total = net.num_addresses
    usable = max(total - 2, 0) if prefix < 31 else (total if prefix == 31 else 1)

    if HAS_RICH:
        t = Table(box=box.ROUNDED, show_header=False, title=f"🔄  Mask conversion", title_style="bold cyan")
        t.add_column("Format", style="cyan")
        t.add_column("Value", style="bold white")
        t.add_row("CIDR prefix", f"/{prefix}")
        t.add_row("Dotted decimal", mask)
        t.add_row("Wildcard (Cisco)", wildcard)
        t.add_row("Binary", binary)
        t.add_row("Total addresses", f"{total:,}")
        t.add_row("Usable hosts", f"{usable:,}")
        console.print(t)
    else:
        print(f"/{prefix}  →  {mask}  wildcard={wildcard}  hosts={usable}")


# ─── quiz ────────────────────────────────────────────────────────────────

def cmd_quiz(args):
    rounds = args.rounds
    correct = 0
    qtypes = ["network", "broadcast", "hosts", "first_host", "last_host"]

    for r in range(1, rounds + 1):
        # Generate random private network
        first_octet = random.choice([10, 172, 192])
        if first_octet == 10:
            ip = f"10.{random.randint(0,255)}.{random.randint(0,255)}.{random.randint(1,254)}"
        elif first_octet == 172:
            ip = f"172.{random.randint(16,31)}.{random.randint(0,255)}.{random.randint(1,254)}"
        else:
            ip = f"192.168.{random.randint(0,255)}.{random.randint(1,254)}"
        prefix = random.randint(20, 30)
        net = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
        qtype = random.choice(qtypes)

        if qtype == "network":
            q = f"What is the NETWORK address of {ip}/{prefix}?"
            a = str(net.network_address)
        elif qtype == "broadcast":
            q = f"What is the BROADCAST address of {ip}/{prefix}?"
            a = str(net.broadcast_address)
        elif qtype == "hosts":
            q = f"How many USABLE HOSTS in {ip}/{prefix}?"
            a = str(net.num_addresses - 2)
        elif qtype == "first_host":
            q = f"What is the FIRST USABLE HOST in {ip}/{prefix}?"
            a = str(net.network_address + 1)
        else:
            q = f"What is the LAST USABLE HOST in {ip}/{prefix}?"
            a = str(net.broadcast_address - 1)

        if HAS_RICH:
            console.print(f"\n[bold cyan]Q{r}/{rounds}[/bold cyan]  {q}")
            user_in = console.input("  [yellow]Your answer:[/yellow] ").strip()
        else:
            print(f"\nQ{r}/{rounds}  {q}")
            user_in = input("  Your answer: ").strip()

        if user_in.lower() == a.lower():
            out(f"  [bold green]✓ Correct![/bold green]" if HAS_RICH else "  ✓ Correct!")
            correct += 1
        else:
            out(f"  [bold red]✗ Wrong.[/bold red] Answer: [bold]{a}[/bold]" if HAS_RICH else f"  ✗ Wrong. Answer: {a}")

    pct = correct * 100 // rounds
    if HAS_RICH:
        color = "green" if pct >= 80 else "yellow" if pct >= 50 else "red"
        console.print(Panel.fit(
            f"[bold {color}]Score: {correct}/{rounds} ({pct}%)[/bold {color}]",
            title="Quiz complete",
            border_style=color
        ))
    else:
        print(f"\nScore: {correct}/{rounds} ({pct}%)")


# ─── main ────────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(
        prog="ipnet",
        description="Subnet calculator & networking helper for CCNA/CCNP study.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  ipnet calc 192.168.1.10/24
  ipnet vlsm 10.0.0.0/16 100,50,25,10
  ipnet split 192.168.1.0/24 /26
  ipnet summary 192.168.0.0/24 192.168.1.0/24 192.168.2.0/24 192.168.3.0/24
  ipnet check 10.0.5.10 10.0.0.0/16
  ipnet convert 255.255.255.224
  ipnet convert /27
  ipnet quiz 10
"""
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("calc", help="Show full subnet info")
    s.add_argument("target", help="IP or CIDR e.g. 192.168.1.10/24")
    s.set_defaults(func=cmd_calc)

    s = sub.add_parser("vlsm", help="VLSM allocation for host requirements")
    s.add_argument("base", help="Base network e.g. 10.0.0.0/16")
    s.add_argument("hosts", help="Comma-separated host counts e.g. 100,50,25,10")
    s.set_defaults(func=cmd_vlsm)

    s = sub.add_parser("split", help="Split network into equal subnets")
    s.add_argument("network", help="Network e.g. 192.168.1.0/24")
    s.add_argument("new_prefix", help="New prefix e.g. /26 or 26")
    s.set_defaults(func=cmd_split)

    s = sub.add_parser("summary", help="Aggregate networks into supernet")
    s.add_argument("networks", nargs="+", help="Networks to aggregate")
    s.set_defaults(func=cmd_summary)

    s = sub.add_parser("check", help="Test if IP is inside network")
    s.add_argument("ip", help="IP address")
    s.add_argument("network", help="Network in CIDR")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("convert", help="Convert mask: CIDR ↔ dotted ↔ wildcard ↔ binary")
    s.add_argument("value", help="Mask: 255.255.255.0  or  /24  or  24")
    s.set_defaults(func=cmd_convert)

    s = sub.add_parser("quiz", help="CCNA-style subnet quiz")
    s.add_argument("rounds", type=int, nargs="?", default=5, help="Number of questions (default 5)")
    s.set_defaults(func=cmd_quiz)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
