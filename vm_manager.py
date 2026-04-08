#!/usr/bin/env python3
"""
VM Manager - Create and manage virtual machines for Windows, Linux Mint, and Arch Linux.
Uses QEMU/KVM as the virtualization backend.
"""

import argparse
import json
import os
import subprocess
import sys
import shutil
from pathlib import Path

VM_DIR = Path.home() / ".vm_manager"
CONFIG_FILE = VM_DIR / "vms.json"

OS_DEFAULTS = {
    "windows": {
        "ram_mb": 4096,
        "cpus": 2,
        "disk_gb": 60,
        "machine": "q35",
        "boot_args": ["-device", "usb-ehci,id=usb", "-device", "usb-tablet"],
        "extra_args": [
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
        "description": "Windows (10/11)",
    },
    "linuxmint": {
        "ram_mb": 2048,
        "cpus": 2,
        "disk_gb": 30,
        "machine": "q35",
        "boot_args": [],
        "extra_args": [
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
        "description": "Linux Mint",
    },
    "arch": {
        "ram_mb": 2048,
        "cpus": 2,
        "disk_gb": 20,
        "machine": "q35",
        "boot_args": [],
        "extra_args": [
            "-device", "virtio-net-pci,netdev=net0",
            "-netdev", "user,id=net0",
        ],
        "description": "Arch Linux",
    },
}


def load_vms() -> dict:
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {}


def save_vms(vms: dict):
    VM_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(vms, f, indent=2)


def check_qemu():
    if not shutil.which("qemu-system-x86_64"):
        print("Error: qemu-system-x86_64 not found.")
        print("Install QEMU:")
        print("  Ubuntu/Debian/Mint: sudo apt install qemu-kvm qemu-utils")
        print("  Arch Linux:         sudo pacman -S qemu-full")
        print("  Windows:            https://www.qemu.org/download/#windows")
        sys.exit(1)
    if not shutil.which("qemu-img"):
        print("Error: qemu-img not found. Install qemu-utils.")
        sys.exit(1)


def kvm_available() -> bool:
    return os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK)


def cmd_create(args):
    check_qemu()
    vms = load_vms()

    if args.name in vms:
        print(f"Error: VM '{args.name}' already exists.")
        sys.exit(1)

    os_key = args.os.lower().replace(" ", "").replace("-", "")
    if os_key not in OS_DEFAULTS:
        print(f"Error: Unknown OS '{args.os}'. Choose: windows, linuxmint, arch")
        sys.exit(1)

    defaults = OS_DEFAULTS[os_key]
    ram_mb = args.ram or defaults["ram_mb"]
    cpus = args.cpus or defaults["cpus"]
    disk_gb = args.disk or defaults["disk_gb"]

    iso_path = None
    if args.iso:
        iso_path = os.path.abspath(args.iso)
        if not os.path.isfile(iso_path):
            print(f"Error: ISO file not found: {iso_path}")
            sys.exit(1)

    vm_dir = VM_DIR / args.name
    vm_dir.mkdir(parents=True, exist_ok=True)
    disk_path = str(vm_dir / "disk.qcow2")

    print(f"Creating {disk_gb}GB disk image...")
    subprocess.run(
        ["qemu-img", "create", "-f", "qcow2", disk_path, f"{disk_gb}G"],
        check=True,
    )

    vm = {
        "name": args.name,
        "os": os_key,
        "ram_mb": ram_mb,
        "cpus": cpus,
        "disk_gb": disk_gb,
        "disk_path": disk_path,
        "iso_path": iso_path,
        "machine": defaults["machine"],
        "boot_args": defaults["boot_args"],
        "extra_args": defaults["extra_args"],
    }
    vms[args.name] = vm
    save_vms(vms)

    print(f"\nVM '{args.name}' created successfully!")
    print(f"  OS:   {defaults['description']}")
    print(f"  RAM:  {ram_mb} MB")
    print(f"  CPUs: {cpus}")
    print(f"  Disk: {disk_gb} GB  ({disk_path})")
    if iso_path:
        print(f"  ISO:  {iso_path}")
    else:
        print("  ISO:  (none — attach one with --iso when starting, or re-create)")
    print(f"\nStart it with:  python3 vm_manager.py start {args.name}")


def build_qemu_cmd(vm: dict, iso_override: str | None = None, headless: bool = False) -> list[str]:
    iso = iso_override or vm.get("iso_path")

    cmd = [
        "qemu-system-x86_64",
        "-name", vm["name"],
        "-machine", vm["machine"],
        "-m", str(vm["ram_mb"]),
        "-smp", str(vm["cpus"]),
        "-drive", f"file={vm['disk_path']},format=qcow2,if=virtio",
    ]

    if kvm_available():
        cmd += ["-enable-kvm", "-cpu", "host"]
    else:
        cmd += ["-cpu", "max"]

    if iso:
        cmd += ["-cdrom", iso, "-boot", "order=dc"]
    else:
        cmd += ["-boot", "order=c"]

    cmd += vm.get("boot_args", [])
    cmd += vm.get("extra_args", [])

    if headless:
        cmd += ["-display", "none", "-daemonize",
                "-pidfile", str(VM_DIR / vm["name"] / "vm.pid")]
    else:
        cmd += ["-display", "gtk,zoom-to-fit=on"]
        # Fall back to SDL or VNC if GTK not available
        # QEMU will handle the fallback itself

    return cmd


def cmd_start(args):
    check_qemu()
    vms = load_vms()

    if args.name not in vms:
        print(f"Error: VM '{args.name}' not found.")
        sys.exit(1)

    vm = vms[args.name]
    iso_override = os.path.abspath(args.iso) if args.iso else None

    if iso_override and not os.path.isfile(iso_override):
        print(f"Error: ISO file not found: {iso_override}")
        sys.exit(1)

    cmd = build_qemu_cmd(vm, iso_override=iso_override, headless=args.headless)

    if not kvm_available():
        print("Warning: KVM not available — VM will run in software emulation (slow).")
        print("  To enable KVM: sudo modprobe kvm_intel  (or kvm_amd)")

    print(f"Starting VM '{args.name}'...")
    if args.headless:
        subprocess.Popen(cmd)
        pid_file = VM_DIR / args.name / "vm.pid"
        print(f"VM started in background. PID file: {pid_file}")
    else:
        print("(Close the QEMU window to stop the VM)")
        subprocess.run(cmd)


def cmd_stop(args):
    vms = load_vms()
    if args.name not in vms:
        print(f"Error: VM '{args.name}' not found.")
        sys.exit(1)

    pid_file = VM_DIR / args.name / "vm.pid"
    if not pid_file.exists():
        print(f"No PID file found for '{args.name}'. Is it running in headless mode?")
        sys.exit(1)

    pid = pid_file.read_text().strip()
    try:
        subprocess.run(["kill", pid], check=True)
        pid_file.unlink(missing_ok=True)
        print(f"VM '{args.name}' stopped (PID {pid}).")
    except subprocess.CalledProcessError:
        print(f"Could not stop VM (PID {pid}). It may have already exited.")
        pid_file.unlink(missing_ok=True)


def cmd_list(args):
    vms = load_vms()
    if not vms:
        print("No VMs found. Create one with:  python3 vm_manager.py create <name> --os <os>")
        return

    print(f"{'NAME':<20} {'OS':<12} {'RAM (MB)':<10} {'CPUs':<6} {'DISK (GB)':<10} {'STATUS'}")
    print("-" * 72)
    for vm in vms.values():
        pid_file = VM_DIR / vm["name"] / "vm.pid"
        status = "running" if pid_file.exists() else "stopped"
        os_label = OS_DEFAULTS.get(vm["os"], {}).get("description", vm["os"])
        print(f"{vm['name']:<20} {os_label:<12} {vm['ram_mb']:<10} {vm['cpus']:<6} {vm['disk_gb']:<10} {status}")


def cmd_info(args):
    vms = load_vms()
    if args.name not in vms:
        print(f"Error: VM '{args.name}' not found.")
        sys.exit(1)

    vm = vms[args.name]
    pid_file = VM_DIR / vm["name"] / "vm.pid"
    status = "running" if pid_file.exists() else "stopped"
    os_label = OS_DEFAULTS.get(vm["os"], {}).get("description", vm["os"])

    print(f"VM: {vm['name']}")
    print(f"  OS:        {os_label}")
    print(f"  Status:    {status}")
    print(f"  RAM:       {vm['ram_mb']} MB")
    print(f"  CPUs:      {vm['cpus']}")
    print(f"  Disk:      {vm['disk_gb']} GB")
    print(f"  Disk path: {vm['disk_path']}")
    print(f"  ISO:       {vm.get('iso_path') or '(none)'}")
    print(f"\nLaunch command:")
    cmd = build_qemu_cmd(vm)
    print("  " + " ".join(cmd))


def cmd_delete(args):
    vms = load_vms()
    if args.name not in vms:
        print(f"Error: VM '{args.name}' not found.")
        sys.exit(1)

    vm_dir = VM_DIR / args.name
    if not args.yes:
        answer = input(f"Delete VM '{args.name}' and all its data? [y/N] ")
        if answer.lower() not in ("y", "yes"):
            print("Aborted.")
            return

    shutil.rmtree(vm_dir, ignore_errors=True)
    del vms[args.name]
    save_vms(vms)
    print(f"VM '{args.name}' deleted.")


def cmd_show_cmd(args):
    """Print the QEMU command without running it."""
    vms = load_vms()
    if args.name not in vms:
        print(f"Error: VM '{args.name}' not found.")
        sys.exit(1)
    cmd = build_qemu_cmd(vms[args.name])
    print(" ".join(cmd))


def main():
    parser = argparse.ArgumentParser(
        prog="vm_manager.py",
        description="Create and manage QEMU virtual machines (Windows, Linux Mint, Arch Linux)",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    # create
    p_create = sub.add_parser("create", help="Create a new VM")
    p_create.add_argument("name", help="Name for the VM")
    p_create.add_argument(
        "--os", required=True,
        choices=["windows", "linuxmint", "arch"],
        help="Operating system (windows | linuxmint | arch)",
    )
    p_create.add_argument("--iso", help="Path to installation ISO (optional at creation)")
    p_create.add_argument("--ram", type=int, help="RAM in MB (default: OS-specific)")
    p_create.add_argument("--cpus", type=int, help="Number of CPUs (default: OS-specific)")
    p_create.add_argument("--disk", type=int, help="Disk size in GB (default: OS-specific)")
    p_create.set_defaults(func=cmd_create)

    # start
    p_start = sub.add_parser("start", help="Start a VM")
    p_start.add_argument("name", help="VM name")
    p_start.add_argument("--iso", help="Override ISO to boot (e.g. for live rescue)")
    p_start.add_argument("--headless", action="store_true", help="Run without a display window")
    p_start.set_defaults(func=cmd_start)

    # stop
    p_stop = sub.add_parser("stop", help="Stop a headless VM")
    p_stop.add_argument("name", help="VM name")
    p_stop.set_defaults(func=cmd_stop)

    # list
    p_list = sub.add_parser("list", help="List all VMs")
    p_list.set_defaults(func=cmd_list)

    # info
    p_info = sub.add_parser("info", help="Show VM details and QEMU command")
    p_info.add_argument("name", help="VM name")
    p_info.set_defaults(func=cmd_info)

    # delete
    p_del = sub.add_parser("delete", help="Delete a VM and its disk image")
    p_del.add_argument("name", help="VM name")
    p_del.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    p_del.set_defaults(func=cmd_delete)

    # show-cmd
    p_sc = sub.add_parser("show-cmd", help="Print the QEMU command for a VM")
    p_sc.add_argument("name", help="VM name")
    p_sc.set_defaults(func=cmd_show_cmd)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
