"""Local-only mode (local_only.py): nothing leaves the Household's network but the sign-ins to its
Sources, whichever part of the program asks; the model is on that network; the Brief is a file."""
from __future__ import annotations

import json
import os
import shutil
import smtplib
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Iterator

import pytest
import requests
import yaml

from family_brief import __main__ as cli, gateway, local_delivery, local_only, own_node, setup_steps
from family_brief.actions import email as email_action, imessage
from family_brief.config import Config, LLMConfig
from family_brief.llm import for_llm
from family_brief.llm.local import LocalError, window

SRC = Path(local_only.__file__).parents[1]
KID = {"kids": [{"name": "Mia Virtanen"}]}


@pytest.mark.parametrize("host", ["api.anthropic.com", "chatgpt.com", "gateway.parentrecap.com",
                                  "smtp.gmail.com", "github.com", "www.googleapis.com", "ollama.com",
                                  "evilmyclub.fi", "myclub.fi.evil.com", "imap.gmail.com.evil.com"])
def test_a_host_that_is_no_source_is_refused_before_its_name_is_looked_up(host: str) -> None:
    with pytest.raises(local_only.Blocked):
        socket.getaddrinfo(host, 443)


def test_a_connection_by_name_is_refused() -> None:
    with pytest.raises(local_only.Blocked), socket.socket() as s:
        s.connect(("github.com", 443))


@pytest.mark.parametrize("address", ["1.1.1.1", "2606:4700:4700::1111", "::ffff:1.1.1.1"])
def test_a_public_address_is_refused(address: str) -> None:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    with pytest.raises(local_only.Blocked), socket.socket(family) as s:
        s.settimeout(1)
        s.connect((address, 443))
    with pytest.raises(local_only.Blocked), socket.socket(family, socket.SOCK_DGRAM) as s:
        s.sendto(b"x", (address, 53))


@pytest.mark.parametrize(("address", "own"), [
    ("127.0.0.1", True), ("192.168.1.20", True), ("10.0.0.2", True), ("100.64.0.7", True),
    ("fd7a:115c:a1e0::1", True), ("8.8.8.8", False), ("100.128.0.1", False), ("0.0.0.0", False)])
def test_what_counts_as_the_household_s_own_network(address: str, own: bool) -> None:
    assert local_only.own_address(address) is own


def test_the_libraries_that_send_are_refused() -> None:
    with pytest.raises(requests.ConnectionError):
        requests.post("https://api.anthropic.com/v1/messages", json={}, timeout=2)
    with pytest.raises(local_only.Blocked):
        smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=2)
    with pytest.raises(gateway.GatewayError):
        gateway.post_report(LLMConfig().gateway_url, {}, b"{}", 2)
    with pytest.raises(local_only.Blocked):
        imessage.send(["+358401234567"], "hello")


@pytest.mark.parametrize("argv", [["claude", "-p", "x"], ["codex", "exec"], ["curl", "https://x.fi"],
                                  ["/bin/sh", "-c", "true"], ["node", "x.js"], ["open", "https://x.fi"],
                                  ["node", "--require", "/tmp/other.cjs", "x.js"]])
def test_other_programs_are_refused(argv: list[str]) -> None:
    with pytest.raises(PermissionError):
        subprocess.run(argv)
    with pytest.raises(PermissionError):
        os.posix_spawn(argv[0], argv, {})


def test_shell_commands_are_refused() -> None:
    with pytest.raises(local_only.Blocked):
        os.system("true")


@pytest.mark.parametrize("module", ["family_brief", "family_brief.gateway", "family_brief.update",
                                    "family_brief.agent_relay", "family_brief.llm.claude"])
def test_every_way_into_the_package_has_the_guard(module: str) -> None:
    code = (f"import {module}, socket\n"
            "try: socket.getaddrinfo('api.anthropic.com', 443)\n"
            "except PermissionError: print('refused')")
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONPATH": str(SRC)})
    assert ran.stdout.strip() == "refused", ran.stderr


@pytest.mark.parametrize("argv", [["agent-connector"], ["demo", "--to", "a@b.fi", "--language", "en"],
                                  ["update"], ["switch-back"], ["setup", "page"], ["setup", "claude"],
                                  ["setup", "gateway"], ["setup", "confirm"], ["setup", "sending", "gmail"]])
def test_the_commands_that_send_are_not_there(argv: list[str], monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["parent-recap", *argv])
    assert cli.main() == 2
    assert "Not in local-only mode" in capsys.readouterr().err


def test_adding_a_source_does_not_update_the_program_first() -> None:
    def step(_args: Any) -> int:
        return 0
    assert setup_steps._newest_first(None, step) is step  # type: ignore[arg-type]


@pytest.mark.parametrize("wrong", [
    {"llm": {"backend": "claude"}}, {"llm": {"backend": "gateway"}},
    {"llm": {"local_url": "https://api.example.com"}}, {"llm": {"local_url": "http://8.8.8.8:11434"}},
    {"imessage": {"enabled": True}}, {"google_calendar": {"mode": "google"}}])
def test_a_config_that_would_send_is_refused(wrong: dict[str, Any], tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({**KID, **wrong}), encoding="utf-8")
    with pytest.raises(ValueError, match="local-only mode"):
        Config.load(path)


def test_reports_stay_off_whatever_the_config_says(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({**KID, "run_report": {"enabled": True}}), encoding="utf-8")
    assert not Config.load(path).sends_run_report()


def test_the_brief_is_saved_and_not_mailed(tmp_path: Path) -> None:
    cfg = Config.model_validate({**KID, "archive": {"dir": str(tmp_path)}})
    assert cfg.brief_recipients_by_language() == {"en": ["household"]}
    email_action.send(cfg, "Parent Recap · 2026-12-21", "text", ["household"], "<p>Mia</p>",
                      [("events.ics", b"BEGIN:VCALENDAR", "text/calendar")])
    folder = local_delivery.folder(cfg)
    assert (folder / "latest.html").read_text(encoding="utf-8") == "<p>Mia</p>"
    assert len(list(folder.glob("*.ics"))) == 1
    assert {p.stat().st_mode & 0o777 for p in folder.iterdir()} == {0o600}


# ── The model

class _Ollama(BaseHTTPRequestHandler):
    about: dict[str, Any] = {}
    reply: dict[str, Any] = {}
    asked: list[dict[str, Any]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.asked.append(body)
        out = json.dumps(self.about if self.path == "/api/show" else self.reply).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *_a: Any) -> None:
        pass


@pytest.fixture
def ollama() -> Iterator[type[_Ollama]]:
    _Ollama.about, _Ollama.asked = {}, []
    _Ollama.reply = {"message": {"content": '{"per_kid": []}'}, "prompt_eval_count": 9, "eval_count": 5,
                     "done_reason": "stop"}
    server = HTTPServer(("127.0.0.1", 0), _Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Ollama.url = f"http://127.0.0.1:{server.server_port}"  # type: ignore[attr-defined]
    yield _Ollama
    server.shutdown()
    server.server_close()


def _ask(ollama: Any, prompt: str = "x") -> Any:
    return for_llm(LLMConfig(local_url=ollama.url)).run(prompt, "system", 10, 0)


def test_the_local_model_writes_the_reply(ollama: Any) -> None:
    assert _ask(ollama).data == {"per_kid": []}
    assert ollama.asked[-1]["options"]["num_ctx"] == window(7, 32768)


def test_a_cloud_model_behind_the_local_address_gets_nothing(ollama: Any) -> None:
    ollama.about = {"remote_host": "https://ollama.com", "remote_model": "x"}
    with pytest.raises(LocalError, match="cloud model"):
        _ask(ollama)
    assert len(ollama.asked) == 1  # only /api/show, which holds no message


def test_a_night_cut_to_fit_the_window_fails_rather_than_leaving_things_out(ollama: Any) -> None:
    ollama.reply = {**ollama.reply, "prompt_eval_count": 32000, "eval_count": 768}
    with pytest.raises(LocalError, match="didn't fit"):
        _ask(ollama, "x" * 200_000)


# ── The Node programs

NODE = shutil.which("node")


def _node(tmp_path: Path, script: str, name: str = "cli.mjs", *args: str) -> str:
    path = tmp_path / name
    path.write_text(script, encoding="utf-8")
    config = tmp_path / "wilma.json"
    config.write_text(json.dumps({"profiles": [{"tenantUrl": "https://espoo.inschool.fi"}]}), encoding="utf-8")
    ran = subprocess.run([str(NODE), *local_only.node_flags(), str(path), *args], capture_output=True, text=True,
                         encoding="utf-8", timeout=20, env={**os.environ, "WILMAI_CONFIG_PATH": str(config)})
    return ran.stdout.strip() + ran.stderr.strip()


@pytest.mark.skipif(NODE is None, reason="no Node here")
def test_a_node_program_reaches_only_its_source(tmp_path: Path) -> None:
    script = """
import net from "node:net"; import tls from "node:tls"; import { spawn } from "node:child_process";
import dgram from "node:dgram";
const why = (e) => (e.cause ?? e).message;
for (const url of ["https://registry.npmjs.org", "https://vantaa.inschool.fi", "https://1.1.1.1"])
  await fetch(url).then(() => console.log("OUT"), (e) => console.log(why(e)));
for (const m of [net, tls])
  await new Promise((r) => m.connect({ host: "evil.com", port: 443 }).on("error", (e) => r(console.log(why(e)))));
for (const f of [() => spawn("curl", ["x"]), () => dgram.createSocket("udp4")])
  try { f(); console.log("OUT"); } catch (e) { console.log(why(e)); }
"""
    said = _node(tmp_path, script, "cli.mjs", "students", "list").splitlines()
    assert len(said) == 7 and all(line.startswith("local-only mode doesn't connect to") for line in said), said


@pytest.mark.skipif(NODE is None, reason="no Node here")
def test_the_node_guard_allows_the_program_s_own_source(tmp_path: Path) -> None:
    # Seen at the lookup, which follows the guard, so the test itself reaches nothing.
    script = """
import net from "node:net";
const lookup = (h, o, cb) => { console.log("asked " + h); cb(new Error("stop")); };
const go = (host) => new Promise((r) => net.connect({ host, port: 443, lookup }).on("error", r));
await go(process.argv.at(-1)); """
    assert "asked espoo.inschool.fi" in _node(tmp_path, script, "cli.mjs", "students", "espoo.inschool.fi")
    assert "asked web.whatsapp.com" in _node(tmp_path, script, "linked_device.mjs", "web.whatsapp.com")
    assert "asked" not in _node(tmp_path, script, "linked_device.mjs", "espoo.inschool.fi")
    assert "asked" not in _node(tmp_path, script, "cli.mjs", "students", "web.whatsapp.com")


def test_the_program_starts_node_with_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(own_node, "node", lambda: Path("/r/node"))
    monkeypatch.setattr(own_node, "wilma_cli", lambda: Path("/r/index.js"))
    assert own_node.wilma() == ["/r/node", "--require", str(local_only.GUARD), "/r/index.js"]


# ── A whole evening

def test_an_evening_connects_to_nothing_but_the_model(ollama: Any, tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """`parent-recap run` as the scheduled job runs it, on a message from Local Files: the only
    connections are to the model on loopback, no program is started, and the Brief is a file."""
    monkeypatch.setenv("HOME", str(tmp_path))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "3B.txt").write_text("Mia's class trip is on Friday. Bring a packed lunch.", encoding="utf-8")

    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        **KID, "llm": {"local_url": ollama.url}, "local_files": {"enabled": True, "folder": str(inbox)},
        "archive": {"dir": str(tmp_path / "ParentRecap")}, "state_path": str(tmp_path / "state.json")}),
        encoding="utf-8")
    seen: list[tuple[str, Any]] = []
    recording = [True]
    sys.addaudithook(lambda event, args: seen.append((event, args[1])) if recording[0] and event in (
        "socket.connect", "socket.sendto", "subprocess.Popen", "os.posix_spawn") else None)
    monkeypatch.setattr(sys, "argv", ["parent-recap", "-c", str(path), "run"])
    ollama.reply = {**ollama.reply, "message": {"content": json.dumps({
        "per_kid": [{"kid": "Kid A", "notices": [{"text": "Class trip on Friday", "refs": []}],
                     "action_items": [{"what": "Bring a packed lunch", "refs": []}]}],
        "calendar_events": [], "message_digest": "**Kid A**\n- Class trip on Friday"})}}
    try:
        assert cli.main() == 0
    finally:
        recording[0] = False
    port = int(ollama.url.rpartition(":")[2])
    assert seen and all(e == "socket.connect" and a == ("127.0.0.1", port) for e, a in seen), seen
    page = (tmp_path / "ParentRecap" / "briefs" / "latest.html").read_text(encoding="utf-8")
    assert "Bring a packed lunch" in page and "Mia" in page
    assert "src=" not in page and "url(" not in page  # opening it loads nothing from elsewhere
