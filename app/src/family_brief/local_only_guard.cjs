// Local-only mode for the two Node programs (local_only.py): the Wilma CLI and the Linked Device.
// Loaded with --require before either, it refuses every connection but to that program's own
// Source, any UDP socket, and every child process but macOS's Keychain tool.
"use strict";
const net = require("node:net");
const dgram = require("node:dgram");
const http2 = require("node:http2");
const childProcess = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { syncBuiltinESMExports } = require("node:module");

const script = process.argv[1] ?? "";
const whatsapp = path.basename(script) === "linked_device.mjs";

function blocked(what) {
  const error = new Error(`local-only mode doesn't connect to ${what}`);
  error.code = "EACCES";
  return error;
}

function hostOf(url) {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return null;
  }
}

// The Wilmas signed in to, from the CLI's own config; while signing in, any the CLI lists.
function wilmas() {
  const config =
    process.env.WILMAI_CONFIG_PATH ??
    path.join(
      process.env.XDG_CONFIG_HOME ?? path.join(os.homedir(), ".config"),
      "wilmai",
      "config.json",
    );
  const hosts = new Set();
  try {
    for (const p of JSON.parse(fs.readFileSync(config, "utf8")).profiles ?? [])
      hosts.add(hostOf(p.tenantUrl));
  } catch {
    // no sign-in yet
  }
  const command = process.argv.slice(2).find((a) => !a.startsWith("-"));
  if (command === undefined || command === "login") {
    try {
      const list = require.resolve("@wilm-ai/wilma-client", {
        paths: [fs.realpathSync(script)],
      });
      let folder = path.dirname(list);
      while (!fs.existsSync(path.join(folder, "tenant_list.json"))) {
        if (folder === path.dirname(folder)) throw new Error("no list");
        folder = path.dirname(folder);
      }
      const text = fs.readFileSync(
        path.join(folder, "tenant_list.json"),
        "utf8",
      );
      for (const [url] of text.matchAll(/https?:\/\/[^"\s]+/g))
        hosts.add(hostOf(url));
    } catch {
      // without the list, only the sign-ins there are
    }
  }
  hosts.delete(null);
  return hosts;
}

function allowed(host) {
  if (host === "localhost" || host === "127.0.0.1" || host === "::1")
    return !whatsapp; // the CLI's own sign-in page
  if (whatsapp)
    return ["whatsapp.com", "whatsapp.net"].some(
      (d) => host === d || host.endsWith("." + d),
    );
  return wilmas().has(host);
}

const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  // net.connect passes on its arguments already put in one array
  const given = Array.isArray(args[0]) ? args[0] : args;
  let host = "localhost";
  if (given[0] !== null && typeof given[0] === "object") {
    if (given[0].path) throw blocked("a local socket");
    host = given[0].host ?? host;
  } else if (typeof given[0] === "string" && !/^\d+$/.test(given[0])) {
    throw blocked("a local socket");
  } else if (typeof given[1] === "string") host = given[1];
  host = String(host).replace(/\.$/, "").toLowerCase();
  if (!allowed(host)) {
    process.nextTick(() => this.destroy(blocked(host)));
    return this;
  }
  return connect.apply(this, args);
};

dgram.createSocket = () => {
  throw blocked("UDP");
};
http2.connect = () => {
  throw blocked("HTTP/2");
};
for (const name of Object.keys(childProcess)) {
  if (typeof childProcess[name] !== "function" || name === "ChildProcess")
    continue;
  const real = childProcess[name];
  childProcess[name] = function (file, ...rest) {
    if (name === "spawn" && file === "/usr/bin/security" && !whatsapp)
      return real.call(this, file, ...rest);
    throw blocked(`a program (${String(file).slice(0, 40)})`);
  };
}
syncBuiltinESMExports();
