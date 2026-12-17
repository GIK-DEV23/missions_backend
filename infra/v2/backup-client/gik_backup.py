#!/usr/bin/env python3
"""gik-backup: keep a copy of the GIK production database on this machine.

Works on Linux, macOS and Windows 10+. Needs only Python 3.8+ and the
`ssh` client that ships with all three.

    python3 gik_backup.py enable --host 203.0.113.10 --key ~/.ssh/gik_backup
    python3 gik_backup.py status
    python3 gik_backup.py pull        # what the background job runs
    python3 gik_backup.py disable

`enable` saves the settings, installs a background job that runs `pull`
every hour while you are logged in, and runs the first pull. A pull asks the
server for its latest snapshot (the server makes one a day, and only when
the database changed). If it is new, only the files (tables) that changed
are downloaded. Unchanged ones are hard-linked from the previous snapshot,
so each extra day kept costs only the changed tables.

See README.md next to this file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

APP = "gik-backup"
SNAP_RE = re.compile(r"^\d{8}T\d{6}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SYSTEM = platform.system()  # Linux | Darwin | Windows
NO_WINDOW = 0x08000000 if SYSTEM == "Windows" else 0  # CREATE_NO_WINDOW
SCHEDULE_NAME = "GIK Backup"


# --------------------------------------------------------------------------
# Paths and settings
# --------------------------------------------------------------------------
def app_dir() -> Path:
    """Where settings, logs and the installed copy of this script live."""
    if SYSTEM == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif SYSTEM == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP


CONFIG = app_dir() / "config.json"
STATE = app_dir() / "state.json"
LOG = app_dir() / "gik-backup.log"
LOCK = app_dir() / "pull.lock"
INSTALLED = app_dir() / "gik_backup.py"


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError:
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_config() -> dict:
    cfg = load_json(CONFIG)
    if not cfg:
        sys.exit(f"Not set up yet. Run: python3 {Path(__file__).name} enable --host HOST --key KEYFILE")
    return cfg


def log(msg: str, quiet: bool = False) -> None:
    line = f"{dt.datetime.now().isoformat(timespec='seconds')} {msg}"
    if not quiet:
        print(msg)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 1_000_000:
        os.replace(LOG, LOG.with_suffix(".log.1"))
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# --------------------------------------------------------------------------
# SSH
# --------------------------------------------------------------------------
def ssh_cmd(cfg: dict, remote: list[str]) -> list[str]:
    # GIK_BACKUP_SSH replaces the ssh call entirely (used by the test script).
    override = os.environ.get("GIK_BACKUP_SSH")
    if override:
        return override.split() + remote
    return [
        "ssh",
        "-i", str(Path(cfg["key"]).expanduser()),
        "-p", str(cfg.get("port", 22)),
        "-o", "BatchMode=yes",  # never prompt: this runs in the background
        "-o", "IdentitiesOnly=yes",
        "-o", "ConnectTimeout=20",
        "-o", "ServerAliveInterval=15",
        "-o", "StrictHostKeyChecking=accept-new",
        f"{cfg.get('user', 'gikbackup')}@{cfg['host']}",
        *remote,
    ]


def ssh_text(cfg: dict, remote: list[str]) -> str:
    r = subprocess.run(ssh_cmd(cfg, remote), capture_output=True, timeout=120,
                       creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"ssh failed ({r.returncode}): {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode()


# --------------------------------------------------------------------------
# Pull
# --------------------------------------------------------------------------
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def acquire_lock() -> bool:
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOCK.exists() and time.time() - LOCK.stat().st_mtime > 3 * 3600:
            LOCK.unlink()  # left behind by a crash or power cut
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        return False


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)  # no extra space; works on ext4, APFS, NTFS
    except OSError:
        shutil.copy2(src, dst)  # e.g. FAT/exFAT drives have no hard links


def validate_manifest(m: dict) -> None:
    if m.get("format") != 1 or not SNAP_RE.match(str(m.get("snapshot", ""))):
        raise RuntimeError("server sent an unexpected manifest")
    for name, meta in m["files"].items():
        if not NAME_RE.match(name) or not re.fullmatch(r"[0-9a-f]{64}", meta.get("sha256", "")):
            raise RuntimeError(f"server sent a bad file entry: {name!r}")


def pull(args) -> int:
    cfg = load_config()
    quiet = args.quiet
    if not acquire_lock():
        log("another pull is running; skipping", quiet)
        return 0
    state = load_json(STATE, {})
    try:
        state["last_check"] = dt.datetime.now().isoformat(timespec="seconds")
        manifest = json.loads(ssh_text(cfg, ["manifest"]))
        validate_manifest(manifest)
        snap = manifest["snapshot"]

        dest = Path(cfg["dest"]).expanduser()
        snaps = dest / "snapshots"
        snaps.mkdir(parents=True, exist_ok=True)
        if SYSTEM != "Windows":
            os.chmod(dest, 0o700)

        latest = (dest / "LATEST").read_text().strip() if (dest / "LATEST").exists() else ""
        if latest == snap and (snaps / snap).is_dir():
            log(f"up to date (snapshot {snap})", quiet)
            state["last_error"] = None
            return 0

        prev_dir = snaps / latest if latest else None
        prev_files = {}
        if prev_dir and (prev_dir / "manifest.json").exists():
            prev_files = load_json(prev_dir / "manifest.json", {}).get("files", {})

        work = snaps / f".{snap}.partial"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()

        need = []
        for name, meta in manifest["files"].items():
            old = prev_files.get(name)
            if old and old["sha256"] == meta["sha256"] and (prev_dir / name).is_file():
                link_or_copy(prev_dir / name, work / name)
            else:
                need.append(name)

        downloaded = 0
        if need:
            wanted = set(need)
            proc = subprocess.Popen(ssh_cmd(cfg, ["fetch", snap, *need]), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                for member in tar:
                    if member.name not in wanted or not member.isfile():
                        raise RuntimeError(f"unexpected entry from server: {member.name!r}")
                    src = tar.extractfile(member)
                    h = hashlib.sha256()
                    with (work / member.name).open("wb") as out:
                        for chunk in iter(lambda: src.read(1 << 20), b""):
                            h.update(chunk)
                            out.write(chunk)
                    if h.hexdigest() != manifest["files"][member.name]["sha256"]:
                        raise RuntimeError(f"checksum mismatch for {member.name}")
                    downloaded += member.size
                    wanted.discard(member.name)
            err = proc.stderr.read().decode(errors="replace").strip()
            if proc.wait() != 0 or wanted:
                raise RuntimeError(f"download incomplete: {err or sorted(wanted)}")

        write_json(work / "manifest.json", manifest)
        shutil.rmtree(snaps / snap, ignore_errors=True)
        os.replace(work, snaps / snap)
        tmp = dest / "LATEST.tmp"
        tmp.write_text(snap + "\n")
        os.replace(tmp, dest / "LATEST")

        # Keep the newest `keep` snapshots.
        existing = sorted(p for p in snaps.iterdir() if p.is_dir() and SNAP_RE.match(p.name))
        for old in existing[: max(0, len(existing) - int(cfg.get("keep", 7)))]:
            shutil.rmtree(old, ignore_errors=True)

        total = len(manifest["files"])
        log(f"snapshot {snap}: downloaded {len(need)}/{total} files "
            f"({downloaded / 1e6:.1f} MB), reused {total - len(need)}", quiet)
        state.update(last_success=dt.datetime.now().isoformat(timespec="seconds"),
                     last_snapshot=snap, last_error=None)
        return 0
    except Exception as e:  # noqa: BLE001 - background job: record, don't crash
        state["last_error"] = f"{dt.datetime.now().isoformat(timespec='seconds')} {e}"
        log(f"ERROR: {e}", quiet=False)
        return 1
    finally:
        write_json(STATE, state)
        LOCK.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Background job: hourly check while logged in, on each OS
# --------------------------------------------------------------------------
def python_for_background() -> str:
    exe = Path(sys.executable)
    if SYSTEM == "Windows":
        pyw = exe.with_name("pythonw.exe")  # no console window popping up
        if pyw.exists():
            return str(pyw)
    return str(exe)


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check,
                          creationflags=NO_WINDOW)


def systemd_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"


def has_systemd_user() -> bool:
    return shutil.which("systemctl") is not None and run(
        ["systemctl", "--user", "show-environment"], check=False).returncode == 0


def launchd_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / "com.gik.backup.plist"


CRON_MARK = "# gik-backup"


def schedule_install() -> str:
    py, script = python_for_background(), str(INSTALLED)
    if SYSTEM == "Windows":
        tr = f'"{py}" "{script}" pull --quiet'
        if len(tr) > 261:
            raise RuntimeError("install path too long for Task Scheduler; move Python to a shorter path")
        run(["schtasks", "/Create", "/F", "/SC", "HOURLY", "/TN", SCHEDULE_NAME, "/TR", tr])
        return f"Task Scheduler task '{SCHEDULE_NAME}' (hourly while you are logged in)"
    if SYSTEM == "Darwin":
        plist = launchd_plist()
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.gik.backup</string>
  <key>ProgramArguments</key><array>
    <string>{py}</string><string>{script}</string><string>pull</string><string>--quiet</string>
  </array>
  <key>StartInterval</key><integer>3600</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardErrorPath</key><string>{LOG.with_suffix('.stderr.log')}</string>
</dict></plist>
""")
        domain = f"gui/{os.getuid()}"
        run(["launchctl", "bootout", domain, str(plist)], check=False)
        run(["launchctl", "bootstrap", domain, str(plist)])
        return "launchd agent com.gik.backup (hourly, and at login)"
    if has_systemd_user():
        d = systemd_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "gik-backup.service").write_text(f"""[Unit]
Description=Pull GIK database backup

[Service]
Type=oneshot
ExecStart="{py}" "{script}" pull --quiet
Nice=10
""")
        (d / "gik-backup.timer").write_text("""[Unit]
Description=Hourly check for a new GIK database backup

[Timer]
OnStartupSec=3min
OnCalendar=hourly
Persistent=true
RandomizedDelaySec=10min

[Install]
WantedBy=timers.target
""")
        run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "--now", "gik-backup.timer"])
        return "systemd user timer gik-backup.timer (hourly while you are logged in)"
    # Fallback: cron
    current = run(["crontab", "-l"], check=False).stdout
    lines = [ln for ln in current.splitlines() if CRON_MARK not in ln]
    cmd = f'"{py}" "{script}" pull --quiet'
    lines += [f"17 * * * * {cmd} {CRON_MARK}", f"@reboot sleep 180 && {cmd} {CRON_MARK}"]
    subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True, check=True)
    return "cron entries (hourly, and at boot)"


def schedule_remove() -> None:
    if SYSTEM == "Windows":
        run(["schtasks", "/Delete", "/F", "/TN", SCHEDULE_NAME], check=False)
    elif SYSTEM == "Darwin":
        plist = launchd_plist()
        run(["launchctl", "bootout", f"gui/{os.getuid()}", str(plist)], check=False)
        plist.unlink(missing_ok=True)
    else:
        if shutil.which("systemctl"):
            run(["systemctl", "--user", "disable", "--now", "gik-backup.timer"], check=False)
            for unit in ("gik-backup.service", "gik-backup.timer"):
                (systemd_dir() / unit).unlink(missing_ok=True)
            run(["systemctl", "--user", "daemon-reload"], check=False)
        if shutil.which("crontab"):
            current = run(["crontab", "-l"], check=False).stdout
            if CRON_MARK in current:
                kept = [ln for ln in current.splitlines() if CRON_MARK not in ln]
                subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n", text=True, check=True)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------
def enable(args) -> int:
    key = Path(args.key).expanduser()
    if not key.is_file():
        sys.exit(f"SSH key not found: {key}")
    if shutil.which("ssh") is None and not os.environ.get("GIK_BACKUP_SSH"):
        sys.exit("No `ssh` command found. On Windows: Settings > Apps > Optional features > OpenSSH Client.")
    cfg = load_json(CONFIG, {}) or {}
    cfg.update(host=args.host, key=str(key), user=args.user, port=args.port,
               dest=str(Path(args.dest).expanduser()), keep=args.keep)
    write_json(CONFIG, cfg)
    if SYSTEM != "Windows":
        os.chmod(app_dir(), 0o700)
    # Run a stable copy, so moving or deleting the repo doesn't break the job.
    if Path(__file__).resolve() != INSTALLED.resolve():
        shutil.copy2(Path(__file__).resolve(), INSTALLED)
    print(f"Settings saved to {CONFIG}")
    print(f"Backups go to   {cfg['dest']}")
    if not args.no_schedule:
        print(f"Background job: {schedule_install()}")
    print("Running the first pull now...")
    return pull(argparse.Namespace(quiet=False))


def disable(args) -> int:
    schedule_remove()
    print("Background job removed. Backups and settings were left in place:")
    cfg = load_json(CONFIG, {}) or {}
    print(f"  backups:  {cfg.get('dest', '(none)')}\n  settings: {app_dir()}")
    print("Delete those folders yourself if you no longer need them.")
    return 0


def status(args) -> int:
    cfg = load_config()
    state = load_json(STATE, {})
    dest = Path(cfg["dest"]).expanduser()
    latest = (dest / "LATEST").read_text().strip() if (dest / "LATEST").exists() else None
    print(f"server:        {cfg.get('user')}@{cfg['host']}:{cfg.get('port', 22)}")
    print(f"backups:       {dest} (keeping {cfg.get('keep')})")
    print(f"last check:    {state.get('last_check', 'never')}")
    print(f"last success:  {state.get('last_success', 'never')}")
    if state.get("last_error"):
        print(f"last error:    {state['last_error']}")
    if latest:
        snap_dir = dest / "snapshots" / latest
        print(f"latest:        {latest}  ->  {snap_dir}")
        print("\nRestore it into a local Postgres (pg_restore 15 or newer):")
        print(f'  pg_restore --clean --if-exists --no-owner -d "postgresql://USER:PASS@localhost:5435/missions_db" "{snap_dir}"')
    print(f"\nlog: {LOG}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog=APP, description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("enable", help="save settings, start the background job, pull now")
    e.add_argument("--host", required=True, help="server IP or name")
    e.add_argument("--key", required=True, help="private SSH key registered for backups")
    e.add_argument("--user", default="gikbackup")
    e.add_argument("--port", type=int, default=22)
    e.add_argument("--dest", default=str(Path.home() / "GIKBackups"), help="where backups are kept")
    e.add_argument("--keep", type=int, default=7, help="snapshots to keep (default 7)")
    e.add_argument("--no-schedule", action="store_true", help="save settings and pull, no background job")
    e.set_defaults(func=enable)

    pl = sub.add_parser("pull", help="fetch the latest snapshot if it is new")
    pl.add_argument("--quiet", action="store_true", help="log only (used by the background job)")
    pl.set_defaults(func=pull)

    sub.add_parser("status", help="show settings, last run, restore command").set_defaults(func=status)
    sub.add_parser("disable", help="remove the background job (keeps backups)").set_defaults(func=disable)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
