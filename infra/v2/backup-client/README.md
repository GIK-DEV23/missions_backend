# gik-backup — keep a copy of the production database on your machine

One Python file, `gik_backup.py`. It runs on Linux, macOS and Windows 10+, and
needs only Python 3.8+ and the `ssh` command that comes with all three.

Once enabled it checks the server **every hour while your computer is on**.
The server makes **one snapshot a day, and only if the database changed**. When
there is a new one, only the tables that changed are downloaded. Unchanged
tables are hard-linked from the previous day, so keeping 7 days costs little
more than keeping one.

> ⚠️ **This is production data**, including personal data about souls (Kenya Data
> Protection Act). Only enable it on a machine with **full-disk encryption**
> (BitLocker on Windows, FileVault on macOS, LUKS on Linux), and run `disable`
> (then delete the backup folder) when you no longer need it.

## How access works

Each person gets **their own SSH key**. An admin registers its *public* half:
`infra/v2/scripts/gik-admin backup-key add <their .pub file, or the key pasted in>`. The list is
stored encrypted and never committed. On the server, that key can only **list
and download backups** through the `gikbackup` account. It cannot open a shell,
forward ports, or touch anything else. It works from any network. To revoke
someone: `infra/v2/scripts/gik-admin backup-key delete <name>`.

## Set up (each person, once)

1. **Make a key just for this** (no passphrase, so the background job can use it):
   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/gik_backup -N "" -C "gik-backup $(whoami)"
   ```
   Windows (PowerShell): `ssh-keygen -t ed25519 -f $HOME\.ssh\gik_backup -N '""'`

2. **Send the admin `~/.ssh/gik_backup.pub`** (the `.pub` file only; never the
   other one). Wait until they confirm it is added.

3. **Enable** (from the repo, or wherever you saved `gik_backup.py`):
   ```bash
   python3 infra/v2/backup-client/gik_backup.py enable --host <server IP> --key ~/.ssh/gik_backup
   ```
   Windows: use `py` instead of `python3`.
   Options: `--dest <folder>` (default `~/GIKBackups`), `--keep <n>` snapshots (default 7).

   This saves the settings, copies the script to a fixed place so the repo can
   move, registers the background job, and runs the first pull.

| OS | Background job |
|----|----------------|
| Linux | systemd user timer `gik-backup.timer` (falls back to cron) |
| macOS | launchd agent `com.gik.backup` |
| Windows | Task Scheduler task "GIK Backup", runs without a console window |

## Everyday commands

```bash
python3 gik_backup.py status    # last run, last error, latest snapshot + restore command
python3 gik_backup.py pull      # check now instead of waiting for the hour
python3 gik_backup.py disable   # stop the background job (keeps your backups)
```

## Where things are

```
~/GIKBackups/
  LATEST                      name of the newest snapshot
  snapshots/20261217T013012/  one pg_dump "directory format" dump per day
```

Settings and log: `~/.local/share/gik-backup/` (Linux),
`~/Library/Application Support/gik-backup/` (macOS), `%LOCALAPPDATA%\gik-backup\` (Windows).

## Restore a snapshot

Into the local dev database (`docker-compose.local.yaml`, port 5435):
```bash
pg_restore --clean --if-exists --no-owner \
  -d "postgresql://postgres:PASSWORD@localhost:5435/missions_db" \
  ~/GIKBackups/snapshots/$(cat ~/GIKBackups/LATEST)
```
`pg_restore` must be version 15 or newer. Without it installed, use the
container's own copy:
```bash
docker cp ~/GIKBackups/snapshots/<id> missions_postgres:/tmp/restore
docker exec missions_postgres pg_restore -U postgres --clean --if-exists --no-owner -d missions_db /tmp/restore
```

## Troubleshooting

- `status` shows **`Permission denied (publickey)`**: your key is not on the server
  yet, or `--key` points at the wrong file.
- **`no snapshot on the server yet`**: the server makes its first one at 01:30.
  An admin can run `sudo gik-db-backup` on the server to make one now.
- **`snapshot … is no longer on the server`**: your machine was off for several
  days and the server pruned that snapshot mid-download. The next pull fetches the newest.
- Windows: **`No ssh command found`**: Settings → Apps → Optional features → add
  *OpenSSH Client*.
