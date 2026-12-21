"""Local-only mode: this fork's rule that nothing of the Household's leaves its own network.

The program may talk to two kinds of places:

- the Household's own network: loopback, private and Tailscale addresses, where the model runs;
- the Sources themselves (SOURCE_HOSTS, and the calendar links the family gives), which must be
  signed in to so that they can be read. They already hold what is read from them.

Everything else is refused, whichever part of the program asks: Anthropic, OpenAI, the maintainers'
gateway, SMTP, Google Calendar, GitHub. The rule isn't a setting, and no config or environment
variable turns it off. It is an audit hook (PEP 578), added when the package is imported, so every
way in has it (`parent-recap`, the scheduled jobs, `python -m family_brief.<module>`), and Python
has no way to remove one. It sees each name looked up, each connection and each program started.
Programs not in PROGRAMS are refused too, `claude`, `codex` and `curl` among them, and the two Node
programs only start with `local_only_guard.cjs`, which holds them to the same rule.

It guards against the program's own features and mistakes, not against hostile code already running
as this user, which could start a process of its own. A socket connected straight to a name, which
nothing here does, looks the name up before the hook sees it: the connection is refused, the lookup
isn't.

A refusal is a PermissionError, so it reaches the program's own handling as a failed connection.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Only tests/conftest.py turns this off, for upstream's tests of the features refused here.
ENFORCED = True

GUARD = Path(__file__).with_name("local_only_guard.cjs")
NPM_CLI = "npm-cli.js"  # npm installs the pinned Node packages: it downloads, and gets no guard

# Where the Sources are read, by the end of the host's name. The Wilma CLI and WhatsApp run on Node
# and have theirs in local_only_guard.cjs; eVaka's cities are added from its own list (_evaka).
SOURCE_HOSTS = ("imap.gmail.com", "myclub.fi", "eepos.fi", "ouderportaal.nl",
                "login.socialschools.eu", "app.socialschools.eu", "api.socialschools.eu",
                "api.hel.fi")  # Weekend Picks: public events, nothing of the Household's is sent

# The programs the program may start, by name: macOS's own tools, and itself.
PROGRAMS = frozenset({"launchctl", "security", "osascript", "pmset", "defaults", "whoami", "sw_vers", "uname"})
# The pages it may open in the family's browser: its own, and where they get a password or a link.
PAGES = ("myaccount.google.com", "id.myclub.fi")

# The commands whose whole point is to send something out, or to replace this fork with upstream.
COMMANDS = {
    "agent-connector": "it hands the family's messages to a cloud AI agent",
    "agents": "it serves cloud AI agents",
    "agent-relay": "it lets cloud AI agents in through the maintainers' gateway",
    "demo": "it mails through the maintainers' gateway",
    "signup": "it is the hosted version's",
    "sync-attendees": "it writes to Google Calendar",
    "switch-back": "the version before may be upstream's",
    "update": "it would replace this fork with upstream's release; pull and review instead",
}
SETUP_STEPS = {
    "claude": "the Brief is written by a model on your own network",
    "gateway": "the maintainers' gateway isn't used",
    "confirm": "the maintainers' gateway isn't used",
    "sending": "the Brief is saved to a folder, not mailed",
    "relay": "it lets cloud AI agents in through the maintainers' gateway",
    "page": "it only offers cloud AIs; see LOCAL_ONLY.md for the Terminal steps",
}

_calendar_hosts: set[str] = set()
_resolved: set[str] = set()  # the addresses allowed names resolved to
_installed = False


class Blocked(PermissionError):
    """Something local-only mode doesn't let out."""


def _is(host: str, names: Any) -> bool:
    return any(host == n or host.endswith("." + n) for n in names)


def own_address(address: str) -> bool:
    """Whether `address` is on the Household's own network: loopback, private, link-local, or
    Tailscale's (100.64.0.0/10)."""
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or (
        ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"))


def own_name(host: str) -> bool:
    """Whether `host` can only be a name on the Household's own network. What it resolves to is
    checked again when it's connected to."""
    return host == "localhost" or host.endswith((".local", ".ts.net", ".home.arpa"))


def _evaka() -> set[str]:
    module = sys.modules.get("family_brief.sources.fi.evaka.collector")  # imported before it's read
    return {host for host, _ in getattr(module, "CITIES", {}).values()}


def source_host(host: str) -> bool:
    return _is(host, SOURCE_HOSTS) or host in _calendar_hosts or host in _evaka()


def allow_calendar(url: str) -> None:
    """Lets the host of a calendar link the family gave be read (ical_feed.py)."""
    if host := urlsplit(url).hostname:
        _calendar_hosts.add(host.lower())


def own_url(url: str) -> bool:
    """Whether `url`, such as the model's, is on the Household's own network, by its name alone."""
    host = (urlsplit(url).hostname or "").lower()
    return own_address(host) or own_name(host)


def _host(value: Any) -> str:
    text = value.decode("ascii", "replace") if isinstance(value, (bytes, bytearray)) else str(value or "")
    return text.rstrip(".").lower()


def _check_name(value: Any) -> None:
    host = _host(value)
    if not host or own_address(host) or own_name(host) or source_host(host):
        return
    raise Blocked(f"local-only mode doesn't connect to {host}")


def _check_address(address: Any) -> None:
    if not isinstance(address, tuple):  # a Unix socket's path
        return
    host = _host(address[0])
    if own_address(host) or host in _resolved:
        return
    try:
        ipaddress.ip_address(host.partition("%")[0])
    except ValueError:  # a name, which the socket resolves itself
        _check_name(host)
        if not own_name(host):
            return
        raise Blocked(f"local-only mode connects to {host} only by its address") from None
    raise Blocked(f"local-only mode doesn't connect to {host}")


def _check_program(args: Any) -> None:
    argv = [os.fsdecode(a) for a in ([args] if isinstance(args, (str, bytes, os.PathLike)) else args)]
    name = os.path.basename(argv[0]) if argv else ""
    if name in PROGRAMS or name.startswith("python"):
        return
    if name == "node":
        if argv[1:3] == ["--require", str(GUARD)] or os.path.basename(argv[1] if argv[1:] else "") == NPM_CLI:
            return
        raise Blocked("local-only mode starts Node programs only with their guard")
    if name == "open":
        urls = [a for a in argv[1:] if "://" in a]
        if all(own_url(u) or _is((urlsplit(u).hostname or "").lower(), PAGES) for u in urls):
            return
        raise Blocked("local-only mode doesn't open that page")
    raise Blocked(f"local-only mode doesn't start {name or 'that program'}")


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if not ENFORCED:
        return
    if event in ("socket.getaddrinfo", "socket.gethostbyname"):
        _check_name(args[0])
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        if args[1] is not None:
            _check_address(args[1])
    elif event == "subprocess.Popen":
        _check_program(args[1] or args[0])
    elif event in ("os.exec", "os.posix_spawn"):
        _check_program(args[1] or args[0])
    elif event == "os.system":
        raise Blocked("local-only mode doesn't run shell commands")


def install() -> None:
    """Adds the hook, once. Called by the package itself."""
    global _installed
    if _installed:
        return
    _installed = True
    real = socket.getaddrinfo

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        found = real(host, *args, **kwargs)  # refused by the hook unless the name is allowed
        if ENFORCED:
            name = _host(host)
            if own_name(name):  # a local name must lead to a local address
                found = [f for f in found if own_address(str(f[4][0]))]
                if not found:
                    raise Blocked(f"{name} isn't on your own network")
            else:
                _resolved.update(_host(f[4][0]) for f in found)
        return found
    socket.getaddrinfo = getaddrinfo
    if ENFORCED:  # a proxy on this computer would carry a request on to where the hook can't see
        for proxy in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ.pop(proxy, None)
            os.environ.pop(proxy.lower(), None)
    sys.addaudithook(_hook)


def refused(command: str, step: str | None = None) -> str | None:
    """Why `parent-recap command`, or its `setup` step, isn't there in local-only mode, or None."""
    if not ENFORCED:
        return None
    why = SETUP_STEPS.get(step or "") if command == "setup" else COMMANDS.get(command)
    return f"Not in local-only mode: {why}." if why else None


def node_flags() -> list[str]:
    """What a Node program is started with, before its script: the guard."""
    return ["--require", str(GUARD)] if ENFORCED else []


def problems(cfg: Any) -> list[str]:
    """What in the config asks for something that would leave the network."""
    if not ENFORCED:
        return []
    found = []
    if cfg.llm.backend != "local":
        found.append(f"llm.backend is {cfg.llm.backend}: use local")
    elif not own_url(cfg.llm.local_url):
        found.append("llm.local_url isn't on your own network")
    if cfg.imessage.enabled:
        found.append("imessage.enabled sends the Brief through Apple: turn it off")
    if cfg.google_calendar.mode == "google":
        found.append("google_calendar.mode google writes to Google: use ics or off")
    return found
