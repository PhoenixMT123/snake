#!/usr/bin/env python3
"""
VM Manager Web Interface
Flask web UI for creating and managing QEMU VMs with browser-based VNC access.

Requirements:
    pip install flask websockify

Usage:
    python3 vm_web.py          # starts on http://localhost:5000
    python3 vm_web.py --port 8080
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile
import io
from pathlib import Path
from flask import Flask, render_template, request, jsonify, abort, send_from_directory

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR   = Path(__file__).parent
VM_DIR     = Path.home() / ".vm_manager"
CONFIG_FILE = VM_DIR / "vms.json"
NOVNC_DIR  = BASE_DIR / "static" / "novnc"

# ── OS defaults ───────────────────────────────────────────────────────────────
OS_DEFAULTS = {
    "windows": {
        "label":   "Windows",
        "ram_mb":  4096,
        "cpus":    2,
        "disk_gb": 60,
        "machine": "q35",
        "extra_args": [
            "-device", "usb-ehci,id=usb",
            "-device", "usb-tablet",
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
    },
    "linuxmint": {
        "label":   "Linux Mint",
        "ram_mb":  2048,
        "cpus":    2,
        "disk_gb": 30,
        "machine": "q35",
        "extra_args": [
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
    },
    "arch": {
        "label":   "Arch Linux",
        "ram_mb":  2048,
        "cpus":    2,
        "disk_gb": 20,
        "machine": "q35",
        "extra_args": [
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
    },
}

# ── State: running VMs ────────────────────────────────────────────────────────
# {vm_name: {"qemu": Popen, "ws": Popen, "vnc_port": int, "ws_port": int}}
_running: dict = {}
_lock = threading.Lock()
_display_counter = 0


# ── Helpers ───────────────────────────────────────────────────────────────────

def load_vms() -> dict:
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {}


def save_vms(vms: dict):
    VM_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(vms, f, indent=2)


def kvm_available() -> bool:
    return os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK)


def next_ports() -> tuple[int, int]:
    """Return (vnc_port, ws_port) for a new VM session."""
    global _display_counter
    with _lock:
        n = _display_counter
        _display_counter += 1
    return 5900 + n, 6080 + n


def vm_status(name: str) -> str:
    with _lock:
        if name in _running:
            proc = _running[name]["qemu"]
            if proc.poll() is None:
                return "running"
            _running.pop(name)
    return "stopped"


def ensure_novnc():
    """Download noVNC release if not already present."""
    marker = NOVNC_DIR / ".downloaded"
    if marker.exists():
        return
    print("Downloading noVNC…")
    url = "https://github.com/novnc/noVNC/archive/refs/tags/v1.5.0.zip"
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = resp.read()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            NOVNC_DIR.mkdir(parents=True, exist_ok=True)
            for member in zf.namelist():
                # Strip top-level directory (noVNC-1.5.0/...)
                parts = Path(member).parts
                if len(parts) < 2:
                    continue
                rel = Path(*parts[1:])
                dest = NOVNC_DIR / rel
                if member.endswith("/"):
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(member))
        marker.touch()
        print("noVNC downloaded successfully.")
    except Exception as e:
        print(f"Warning: could not download noVNC ({e}). VNC connect feature will be unavailable.")


# ── Flask app ─────────────────────────────────────────────────────────────────
app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html", os_defaults=OS_DEFAULTS)


@app.route("/connect/<name>")
def connect_page(name):
    vms = load_vms()
    if name not in vms:
        abort(404)
    with _lock:
        info = _running.get(name)
    if not info or info["qemu"].poll() is not None:
        return render_template("connect.html", vm=vms[name], ws_port=None, error="VM is not running.")
    ws_port = info["ws_port"]
    novnc_ok = (NOVNC_DIR / ".downloaded").exists()
    return render_template("connect.html", vm=vms[name], ws_port=ws_port, error=None, novnc_ok=novnc_ok)


# ── API ───────────────────────────────────────────────────────────────────────

@app.route("/api/vms", methods=["GET"])
def api_list():
    vms = load_vms()
    result = []
    for vm in vms.values():
        v = dict(vm)
        v["status"] = vm_status(vm["name"])
        v["os_label"] = OS_DEFAULTS.get(vm["os"], {}).get("label", vm["os"])
        result.append(v)
    return jsonify(result)


@app.route("/api/vms", methods=["POST"])
def api_create():
    data = request.get_json(force=True)
    name = data.get("name", "").strip()
    os_key = data.get("os", "").lower().replace("-", "").replace(" ", "")

    if not name:
        return jsonify(error="Name is required"), 400
    if os_key not in OS_DEFAULTS:
        return jsonify(error=f"Unknown OS. Choose: {', '.join(OS_DEFAULTS)}"), 400

    vms = load_vms()
    if name in vms:
        return jsonify(error=f"VM '{name}' already exists"), 409

    if not shutil.which("qemu-system-x86_64") or not shutil.which("qemu-img"):
        return jsonify(error="QEMU not found. Install: sudo apt install qemu-kvm qemu-utils"), 500

    defaults = OS_DEFAULTS[os_key]
    ram_mb  = int(data.get("ram_mb",  defaults["ram_mb"]))
    cpus    = int(data.get("cpus",    defaults["cpus"]))
    disk_gb = int(data.get("disk_gb", defaults["disk_gb"]))
    iso_path = data.get("iso_path", "").strip() or None

    if iso_path and not os.path.isfile(iso_path):
        return jsonify(error=f"ISO not found: {iso_path}"), 400

    vm_dir = VM_DIR / name
    vm_dir.mkdir(parents=True, exist_ok=True)
    disk_path = str(vm_dir / "disk.qcow2")

    try:
        subprocess.run(
            ["qemu-img", "create", "-f", "qcow2", disk_path, f"{disk_gb}G"],
            check=True, capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        return jsonify(error=f"qemu-img failed: {e.stderr.decode()}"), 500

    vm = {
        "name":     name,
        "os":       os_key,
        "os_label": defaults["label"],
        "ram_mb":   ram_mb,
        "cpus":     cpus,
        "disk_gb":  disk_gb,
        "disk_path": disk_path,
        "iso_path": iso_path,
        "machine":  defaults["machine"],
        "extra_args": defaults["extra_args"],
    }
    vms[name] = vm
    save_vms(vms)
    return jsonify(vm), 201


@app.route("/api/vms/<name>", methods=["DELETE"])
def api_delete(name):
    vms = load_vms()
    if name not in vms:
        return jsonify(error="VM not found"), 404
    if vm_status(name) == "running":
        return jsonify(error="Stop the VM before deleting it"), 409

    vm_dir = VM_DIR / name
    shutil.rmtree(vm_dir, ignore_errors=True)
    del vms[name]
    save_vms(vms)
    return jsonify(ok=True)


@app.route("/api/vms/<name>/start", methods=["POST"])
def api_start(name):
    vms = load_vms()
    if name not in vms:
        return jsonify(error="VM not found"), 404
    if vm_status(name) == "running":
        return jsonify(error="VM is already running"), 409

    vm = vms[name]
    data = request.get_json(force=True) or {}
    iso_override = data.get("iso_path", "").strip() or None
    iso = iso_override or vm.get("iso_path")

    if iso and not os.path.isfile(iso):
        return jsonify(error=f"ISO not found: {iso}"), 400

    vnc_port, ws_port = next_ports()
    display_num = vnc_port - 5900

    cmd = [
        "qemu-system-x86_64",
        "-name", name,
        "-machine", vm["machine"],
        "-m", str(vm["ram_mb"]),
        "-smp", str(vm["cpus"]),
        "-drive", f"file={vm['disk_path']},format=qcow2,if=virtio",
        "-vnc", f":{display_num}",
        "-display", "none",
    ]

    if kvm_available():
        cmd += ["-enable-kvm", "-cpu", "host"]
    else:
        cmd += ["-cpu", "max"]

    if iso:
        cmd += ["-cdrom", iso, "-boot", "order=dc"]
    else:
        cmd += ["-boot", "order=c"]

    cmd += vm.get("extra_args", [])

    try:
        qemu_proc = subprocess.Popen(cmd)
    except FileNotFoundError:
        return jsonify(error="qemu-system-x86_64 not found"), 500

    # Start websockify to bridge VNC → WebSocket
    ws_cmd = [
        sys.executable, "-m", "websockify",
        "--web", str(NOVNC_DIR) if NOVNC_DIR.exists() else "/tmp",
        str(ws_port),
        f"localhost:{vnc_port}",
    ]
    try:
        ws_proc = subprocess.Popen(ws_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        qemu_proc.kill()
        return jsonify(error="Failed to start websockify"), 500

    with _lock:
        _running[name] = {
            "qemu": qemu_proc,
            "ws":   ws_proc,
            "vnc_port": vnc_port,
            "ws_port":  ws_port,
        }

    return jsonify(ok=True, vnc_port=vnc_port, ws_port=ws_port)


@app.route("/api/vms/<name>/stop", methods=["POST"])
def api_stop(name):
    with _lock:
        info = _running.get(name)
    if not info:
        return jsonify(error="VM is not running"), 409

    info["qemu"].terminate()
    info["ws"].terminate()
    try:
        info["qemu"].wait(timeout=5)
    except subprocess.TimeoutExpired:
        info["qemu"].kill()
    with _lock:
        _running.pop(name, None)
    return jsonify(ok=True)


@app.route("/api/vms/<name>/status", methods=["GET"])
def api_status(name):
    vms = load_vms()
    if name not in vms:
        return jsonify(error="VM not found"), 404
    with _lock:
        info = _running.get(name)
    ws_port = info["ws_port"] if info and info["qemu"].poll() is None else None
    return jsonify(status=vm_status(name), ws_port=ws_port)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="VM Manager Web UI")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000)")
    parser.add_argument("--no-novnc", action="store_true", help="Skip noVNC download")
    args = parser.parse_args()

    if not args.no_novnc:
        ensure_novnc()

    VM_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\n VM Manager running at http://localhost:{args.port}\n")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
