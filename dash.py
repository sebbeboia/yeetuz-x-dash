#!/usr/bin/env python3
"""
YEETUZ-X Dash -- a living status board that reads from this machine.

Stdlib only. Serves a dark-amber dashboard at http://localhost:<port>/ and a
live JSON status at /api/status. Every load re-scans: dir mtime, git state,
build artifacts, listening ports, and (optional) deploy-URL reachability.

Usage:  python3 dash.py [port]   (default 8899)
"""
import os
import re
import sys
import json
import time
import socket
import subprocess
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
MOMENTUM_CFG = os.path.join(HOME, ".config", "momentum-watch")
MANIFEST = os.path.join(HERE, "manifest.json")
if not os.path.exists(MANIFEST):  # local manifest is private; fall back to the example
    MANIFEST = os.path.join(HERE, "manifest.example.json")
INDEX = os.path.join(HERE, "index.html")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8899

KNOWN_PORTS = {
    11434: "Ollama", 11435: "Ollama", 8000: "FastAPI / Python",
    8787: "Cloudflare Worker (wrangler)", 3000: "Dev-server", 8899: "YEETUZ-X Dash",
    8080: "Web / Hub", 5173: "Vite", 5000: "Flask", 4000: "Dev-server",
    6379: "Redis", 5432: "Postgres", 3306: "MySQL", 27017: "MongoDB",
    22: "SSH", 80: "HTTP", 443: "HTTPS", 9090: "Prometheus", 3001: "Grafana",
}


def load_manifest():
    try:
        with open(MANIFEST, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        return {"settings": {}, "projects": {}, "_error": str(e)}


def listening_ports():
    """Set of TCP ports currently in LISTEN state (via `ss`, fallback empty)."""
    ports = set()
    try:
        out = subprocess.run(["ss", "-tlnH"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        try:
            out = subprocess.run(["netstat", "-tln"], capture_output=True, text=True, timeout=3).stdout
        except Exception:
            return ports
    for m in re.finditer(r"[:\]](\d+)\s", out):
        try:
            ports.add(int(m.group(1)))
        except ValueError:
            pass
    return ports


def scan_services():
    """Parse `ss -tlnp` into a list of listening TCP services with proc/scope."""
    out = ""
    for cmd in (["ss", "-tlnpH"], ["ss", "-tlnH"], ["ss", "-tln"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
            if out:
                break
        except Exception:
            continue
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[3]
        if local.lower().startswith("local"):  # stray header
            continue
        addr, sep, port = local.rpartition(":")
        if not sep or not port.isdigit():
            continue
        m = re.search(r'\("([^"]+)",pid=(\d+)', line)
        rows.append({
            "port": int(port),
            "addr": addr.strip("[]"),
            "proc": m.group(1) if m else None,
            "pid": int(m.group(2)) if m else None,
        })
    # dedupe by port, prefer the row that carries a process name
    best = {}
    for s in rows:
        p = s["port"]
        if p not in best or (s["proc"] and not best[p]["proc"]):
            best[p] = s
    services = []
    for p in sorted(best):
        s = best[p]
        a = s["addr"]
        if a in ("127.0.0.1", "::1"):
            scope = "lokal"
        elif a.startswith("100.") or a.startswith("fd7a"):
            scope = "tailscale"
        elif a in ("0.0.0.0", "*", "::"):
            scope = "alle nett"
        else:
            scope = a
        s["scope"] = scope
        s["label"] = KNOWN_PORTS.get(p)
        services.append(s)
    return services


def git_info(path):
    gitdir = os.path.join(path, ".git")
    if not os.path.isdir(gitdir):
        return None
    def g(args):
        try:
            return subprocess.run(["git", "-C", path] + args,
                                  capture_output=True, text=True, timeout=4).stdout.strip()
        except Exception:
            return ""
    branch = g(["rev-parse", "--abbrev-ref", "HEAD"]) or "?"
    last_ts = g(["log", "-1", "--format=%ct"])
    last_msg = g(["log", "-1", "--format=%s"])
    dirty = bool(g(["status", "--porcelain"]))
    info = {"branch": branch, "dirty": dirty, "last_msg": last_msg[:80]}
    if last_ts.isdigit():
        info["last_ts"] = int(last_ts)
    return info


def build_info(path, glob_pat):
    """Detect build artifacts matching glob_pat (relative to path)."""
    import glob as _glob
    matches = _glob.glob(os.path.join(path, glob_pat))
    matches = [m for m in matches if os.path.isfile(m)]
    if not matches:
        return {"glob": glob_pat, "count": 0, "newest_ts": None}
    newest = max(os.path.getmtime(m) for m in matches)
    return {"glob": glob_pat, "count": len(matches), "newest_ts": int(newest)}


def ping(url, timeout):
    try:
        req = urllib.request.Request(url, method="HEAD",
                                     headers={"User-Agent": "yeetuz-x-dash/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"url": url, "ok": True, "code": r.status}
    except urllib.error.HTTPError as e:
        return {"url": url, "ok": True, "code": e.code}  # responded, just not 2xx
    except Exception:
        return {"url": url, "ok": False, "code": None}


def dir_mtime(path):
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return None


def momentum_watch():
    """Read the Momentum dev-build watcher's state + recent log (local files, no net)."""
    state_path = os.path.join(MOMENTUM_CFG, "state.json")
    log_path = os.path.join(MOMENTUM_CFG, "watch.log")
    if not os.path.isfile(state_path) and not os.path.isfile(log_path):
        return None
    state = {}
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    log_lines = []
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            log_lines = f.read().splitlines()[-14:]
    except OSError:
        pass
    installed = state.get("installed")
    latest = state.get("latest_seen")
    up_to_date = (installed == latest) if (installed and latest) else None
    return {
        "installed": installed,
        "latest_seen": latest,
        "last_notified": state.get("last_notified"),
        "last_checked": state.get("last_checked"),
        "up_to_date": up_to_date,
        "log": log_lines,
    }


def assess(meta, path, ports, recent_days):
    now = time.time()
    exists = os.path.isdir(path)
    entry = {
        "label": meta.get("label", os.path.basename(path)),
        "dir": os.path.basename(path),
        "path": path,
        "category": meta.get("category", "Ukategorisert"),
        "tags": meta.get("tags", []),
        "note": meta.get("note", ""),
        "exists": exists,
        "mtime": dir_mtime(path) if exists else None,
        "git": None, "build": None, "port": None, "deploy": None,
    }
    if not exists:
        entry["state"] = "missing"
        return entry

    entry["git"] = git_info(path)
    if meta.get("build"):
        entry["build"] = build_info(path, meta["build"])
    if meta.get("port"):
        p = int(meta["port"])
        entry["port"] = {"num": p, "listening": p in ports}
    # deploy ping is filled in later (threaded); mark intent here
    if meta.get("deploy"):
        entry["deploy"] = {"url": meta["deploy"], "ok": None, "code": None}

    # roll up a single state
    recent = entry["mtime"] and (now - entry["mtime"] < recent_days * 86400)
    if entry["port"] and entry["port"]["listening"]:
        entry["state"] = "live"
    elif entry["build"] and entry["build"]["count"] > 0:
        entry["state"] = "built"
    elif recent:
        entry["state"] = "active"
    else:
        entry["state"] = "idle"
    return entry


def build_status():
    man = load_manifest()
    settings = man.get("settings", {})
    projects = man.get("projects", {})
    recent_days = settings.get("recent_days", 7)
    services = scan_services()
    ports = {s["port"] for s in services}

    # cross-reference listening ports to manifest projects
    port_to_proj = {}
    for key, meta in projects.items():
        if meta.get("port"):
            port_to_proj[int(meta["port"])] = meta.get("label", key)
    for s in services:
        s["project"] = port_to_proj.get(s["port"])
        s["known"] = bool(s["label"] or s["project"] or s["proc"])

    entries = []
    for key, meta in projects.items():
        path = os.path.join(HOME, key)
        entries.append(assess(meta, path, ports, recent_days))

    # threaded deploy pings
    timeout = settings.get("deploy_timeout", 2.5)
    todo = [e for e in entries if e.get("deploy")]
    if todo:
        with ThreadPoolExecutor(max_workers=min(8, len(todo))) as ex:
            futs = {ex.submit(ping, e["deploy"]["url"], timeout): e for e in todo}
            for fut in as_completed(futs):
                e = futs[fut]
                res = fut.result()
                e["deploy"].update(ok=res["ok"], code=res["code"])
                if res["ok"] and e["state"] not in ("live",):
                    e["state"] = "live"

    # unlisted dirs under ~
    unlisted = []
    if settings.get("home_scan", True):
        ignore = set(settings.get("ignore_dirs", []))
        known = set(projects.keys())
        try:
            for name in sorted(os.listdir(HOME)):
                if name.startswith("."):
                    continue
                full = os.path.join(HOME, name)
                if not os.path.isdir(full):
                    continue
                if name in known or name in ignore:
                    continue
                g = git_info(full)
                has_fap = False
                dist = os.path.join(full, "dist")
                if os.path.isdir(dist):
                    has_fap = any(f.endswith(".fap") for f in os.listdir(dist))
                unlisted.append({
                    "label": name, "dir": name, "path": full,
                    "category": "Ukategorisert", "tags": [], "note": "",
                    "exists": True, "mtime": dir_mtime(full),
                    "git": g, "build": {"count": 1, "glob": "dist/*.fap", "newest_ts": None} if has_fap else None,
                    "port": None, "deploy": None,
                    "state": "built" if has_fap else (
                        "active" if dir_mtime(full) and time.time() - dir_mtime(full) < recent_days * 86400 else "idle"),
                })
        except OSError:
            pass

    all_entries = entries + unlisted
    counts = {}
    for e in all_entries:
        counts[e["state"]] = counts.get(e["state"], 0) + 1

    return {
        "generated": int(time.time()),
        "host": socket.gethostname(),
        "home": HOME,
        "recent_days": recent_days,
        "counts": counts,
        "total": len(all_entries),
        "services": services,
        "projects": entries,
        "unlisted": unlisted,
        "momentum": momentum_watch(),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # quiet

    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/status"):
            try:
                payload = json.dumps(build_status())
                self._send(200, payload, "application/json")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}), "application/json")
            return
        if self.path in ("/", "/index.html"):
            try:
                with open(INDEX, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(404, "index.html not found next to dash.py", "text/plain")
            return
        self._send(404, "not found", "text/plain")


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}/"
    print(f"\n  YEETUZ-X Dash  ->  {url}")
    print(f"  manifest: {MANIFEST}")
    print("  Ctrl-C to stop.\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopped.")
        srv.shutdown()


if __name__ == "__main__":
    main()
