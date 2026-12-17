# infra/v2 — current infrastructure (Oracle Cloud)

| Part | Folder | What it does |
|------|--------|--------------|
| **Terraform** | `terraform/` | Creates the cloud resources: network, firewall rules, the VM, its data disk, and the backup bucket. |
| **Ansible** | `ansible/` | Configures what runs *inside* the VM: OS updates, SSH hardening, firewall, data disk, Docker, the app's `.env`, HTTPS, `docker compose up`, daily backups. |
| **gik-admin** | `scripts/gik-admin` | Admin script: add or delete the SSH keys allowed to pull backups or deploy. |
| **Backup client** | `backup-client/` | Optional: keeps a daily copy of the database on a team member's own machine. See its README. |

Terraform writes `ansible/inventory/hosts.ini` (server IP, disk, bucket) so
Ansible knows where to connect. CI builds the image to GHCR, then the "Deploy
to Server" workflow updates the server. Watchtower runs in monitor-only mode
and restarts nothing.

`../v1/` is the previous version (GCP VM). Nothing here depends on it.

**Production:** Oracle VM `84.8.143.157` (`VM.Standard.E2.1.Micro`, x86,
1 GB RAM, Johannesburg), serving `api.godinkenyamissions.com`. It ran on a
temporary AWS server until Oracle had capacity; the data moved to Oracle and
the AWS server was deleted on 2026-12-17. `terraform-aws/` (only the AWS
budget alert remains) can rebuild one with the same Ansible
(`ansible-playbook -i inventory/hosts-aws.ini site.yml`) if Oracle is ever
unavailable.

---

## OCI in five minutes

| OCI term | What it is | AWS/GCP equivalent |
|----------|------------|--------------------|
| **Tenancy** | Your whole Oracle Cloud account. | AWS account / GCP organization |
| **Compartment** | A folder for resources: grouping, billing, access control. Terraform creates one called `gik`. | Resource group / GCP project |
| **OCID** | The unique ID of anything in OCI, e.g. `ocid1.instance.oc1.af-johannesburg-1.aaaa…` | ARN / resource ID |
| **Home region** | Fixed at sign-up. Always Free compute only works there. Yours is **South Africa Central (Johannesburg)** = `af-johannesburg-1`. | Region |
| **Availability domain (AD)** | A data center in a region. Johannesburg has just one. | Availability zone |
| **VCN / security list** | Private network / its firewall rules. | VPC / security group |
| **Shape** | VM size. `VM.Standard.A1.Flex` = Ampere **ARM**; "Flex" means you pick CPU and memory. | Instance type |
| **OCPU** | One physical core (1 vCPU on ARM, 2 on x86). | — |
| **Policy / dynamic group** | Permissions. Everything is denied until a policy allows it. A dynamic group lets a *VM* hold permissions, so no keys are stored on it. | IAM policy / instance role |

### Free tier: what this costs

Your account is a **Free Trial**: $300 of credits for 30 days, then only
**Always Free** resources keep working. Everything here is sized to stay inside
Always Free, so nothing breaks or bills when the trial ends:

| Resource | This setup | Always Free total | Left for the next server |
|----------|-----------|-------------------|--------------------------|
| A1 compute | 1 OCPU, 6 GB RAM | 4 OCPU, 24 GB | 3 OCPU, 18 GB |
| Block storage | 50 GB boot + 50 GB data | 200 GB | 100 GB |
| Reserved public IP | 1 | 2 | 1 |
| Object Storage (backups) | grows with dumps + uploads | 20 GB | — |
| Outbound traffic | | 10 TB/month | |

Two free-tier catches:
- **"Out of host capacity"** when creating an A1 VM is common on free accounts.
  Retry later (often early morning works), or use the fallback
  `instance_shape = "VM.Standard.E2.1.Micro"` (free AMD x86, 1 GB RAM: slow but works).
  Upgrading to Pay-As-You-Go (top banner → *Upgrade*) fixes this: Always Free resources
  stay free there too. Add a budget alert (Billing → Budgets) if you do.
- Oracle may **reclaim Always Free VMs that sit idle** (very low CPU, network and
  memory use for 7 days) on non-upgraded accounts. A server with real users rarely
  hits this.

---

## 1. Let Terraform sign in to Oracle (one time, on your laptop)

Terraform signs in with an **API signing key**: a key pair whose public half is
attached to your Oracle user. No password is involved.

1. In the console, click the **profile icon** (top right) → **My profile**
   (or *User settings*).
2. Under **Resources** on the left (or the tabs), open **API keys** → **Add API key**.
3. Choose **Generate API key pair** → **Download private key** (a `.pem` file) →
   **Add**.
4. A **Configuration file preview** appears. **Copy it.** It looks like:
   ```ini
   [DEFAULT]
   user=ocid1.user.oc1..aaaa...
   fingerprint=12:34:...
   tenancy=ocid1.tenancy.oc1..aaaa...
   region=af-johannesburg-1
   key_file=<path to your private keyfile> # TODO
   ```
5. Save it on your laptop:
   ```bash
   mkdir -p ~/.oci && chmod 700 ~/.oci
   mv ~/Downloads/*.pem ~/.oci/oci_api_key.pem && chmod 600 ~/.oci/oci_api_key.pem
   nano ~/.oci/config     # paste the preview, then set: key_file=~/.oci/oci_api_key.pem
   chmod 600 ~/.oci/config
   ```
6. **Check it works** (optional, needs the OCI CLI: `pip install oci-cli`):
   ```bash
   oci iam region list --output table
   ```
   Or skip straight to `terraform plan` below: it fails fast if sign-in is wrong.

Keep `~/.oci/` private: that key can do anything your account can. If it leaks,
delete it under *API keys* and make a new one.

Other tools: Terraform ≥ 1.5, Ansible ≥ 2.15, and an SSH key at
`~/.ssh/id_ed25519` (or set `ssh_public_key_path`).

---

## 2. Create the server (Terraform)

```bash
cd infra/v2/terraform
cp terraform.tfvars.example terraform.tfvars
# set tenancy_ocid (same value as tenancy= in ~/.oci/config) and region = "af-johannesburg-1"
terraform init     # downloads the OCI provider
terraform plan     # read it: about 15 resources to add
terraform apply
```

It prints the public IP and writes `../ansible/inventory/hosts.ini`.

To see the result in the console, choose the **`gik` compartment** in the
compartment dropdown on any list page (Compute → Instances, etc.).

---

## 3. Point the domain at the server (Spaceship)

The server's public IP is **reserved**: it belongs to the account, not the VM, so
it stays the same through reboots, stop/start, and even the server being deleted
and rebuilt. Set these records once. `terraform output public_ip` shows it.
(`reserved_public_ip = false` would use an ephemeral IP instead, which is released,
and the records need updating, if the server is ever deleted.)

In Spaceship: **Domain Manager → godinkenyamissions.com → DNS → Advanced DNS** (or "DNS
records"). Remove any parking/default `A` or `URL redirect` records for `@` and
`www`, then add:

| Type | Host | Value | TTL |
|------|------|-------|-----|
| A | `@` | the public IP | 5 min (raise to 1 hour once it works) |
| A | `www` | the public IP | 5 min |

Later, for the backend subdomain: an `A` record for `api`, then add
`api.godinkenyamissions.com` to `app_domains` in `ansible/group_vars/all/main.yml`
and re-run the playbook to add it to the certificate. Django already accepts it:
`ALLOWED_HOSTS` is `.godinkenyamissions.com`, which covers the domain and every subdomain.

Check propagation with `dig +short godinkenyamissions.com` (should print the IP).

---

## 4. Configure the server (Ansible)

> **Merge this branch to `main` first.** The server clones `main` and runs the image CI
> builds from it. The arm64 build, `nginx-locations.conf`, and the Django HTTPS
> settings only exist after the merge.

```bash
cd infra/v2/ansible
cp group_vars/all/vault.yml.example group_vars/all/vault.yml
nano group_vars/all/vault.yml    # app secrets (DB password, Django key, email, ...)
openssl rand -base64 32 > .vault_pass && chmod 600 .vault_pass   # also save it in your password manager
ansible-vault encrypt group_vars/all/vault.yml --vault-password-file .vault_pass
# then uncomment `vault_password_file = .vault_pass` in ansible.cfg

# Who may SSH in as deployer (you; later the GitHub Actions key):
../scripts/gik-admin deploy-key add ~/.ssh/id_ed25519.pub --no-apply

ansible app -m ping              # can Ansible reach it?
ansible-playbook site.yml
```

**Two files play the role of `.env` for infrastructure.** Both are gitignored
and encrypted with the same vault password:
- `vault.yml`: app secrets.
- `access.yml`: the **SSH keys** allowed to deploy or pull backups. Only edit it
  through `scripts/gik-admin` (see "Managing access" below).

The **first run stops on purpose** and prints a public key. Add it on GitHub
(missions_backend → Settings → Deploy keys → *Add deploy key*, read-only), then run
`ansible-playbook site.yml` again. That key lets the server pull the repo.

**HTTPS happens on its own**: the playbook starts the site over HTTP, checks that
every name in `app_domains` points at the server, gets a Let's Encrypt
certificate, and switches nginx to HTTPS, with HTTP redirecting to it. If DNS
isn't ready yet it says which records are missing and carries on over HTTP:
re-run once DNS has updated. Renewal is automatic (certbot's timer, then nginx reloads).

Re-running is always safe, e.g. `ansible-playbook site.yml --tags app` after
editing `.env` values.

| Role | Does |
|------|------|
| common | OS upgrades, automatic security updates, fail2ban, SSH keys-only, swap, timezone |
| firewall | Opens 80/443 in the VM's own iptables (see gotcha 1) |
| storage | Formats (first time only) and mounts the data disk at `/srv/data` |
| docker | Docker Engine + compose from Docker's repo, data on `/srv/data/docker`, log rotation |
| app | `deployer` user, GitHub deploy key, repo in `/opt/missions/app`, `.env`, prod compose override + nginx config, HTTPS certificate, `docker compose up -d` |
| backup | Daily DB snapshot at 01:30, offsite copy to Object Storage, restricted `gikbackup` account |

---

## Managing access (who may SSH in)

`scripts/gik-admin` edits the encrypted `access.yml` and applies the change to the
server. It is admin-only in practice: it needs the vault password (from
`ansible/.vault_pass`, or it asks), and applying needs SSH access as `ubuntu`.

```bash
infra/v2/scripts/gik-admin list

# add: the key pasted straight in, a .pub file, or a file with several keys (one per line)
infra/v2/scripts/gik-admin backup-key add ssh-ed25519 AAAAC3Nza... jane@laptop
infra/v2/scripts/gik-admin backup-key add jane_gik_backup.pub
infra/v2/scripts/gik-admin backup-key add team-keys.txt

# delete: by name (see `list`), by the key itself, or by a file of keys
infra/v2/scripts/gik-admin backup-key delete jane@laptop

infra/v2/scripts/gik-admin deploy-key add ~/.ssh/gik_ci_deploy.pub
```

Each key's comment (the last part, e.g. `jane@laptop`) becomes its name; `--name`
picks another for a single key. Changes apply to the server right away;
`--no-apply` saves only (push later with `gik-admin apply`). If anything in the
input is invalid, nothing is changed.

Keys work from any network. A backup key can only list and download backups:
no shell, no port forwarding, nothing else. Only ever accept **`.pub`** files; the
script refuses private keys.

---

## Domains: who serves what

| Name | Served by | Notes |
|---|---|---|
| `api.godinkenyamissions.com` | this server: Django (API, `/admin/`, static, media) | |
| `godinkenyamissions.com`, `www.` | **gik-web**: Vercel for now; the server can run it as a container | the bare domain redirects to `www.` while the site is on Vercel (`app_web_external_url`) |
| `manage.godinkenyamissions.com` | **missions-web-admin**: Vercel for now; the server can run it as a container | |

`/admin/` and `/api/` on the main domain redirect to `api.` for old links and clients.

**The HTTPS certificate follows DNS.** Each run, Ansible checks which names
point at the server and requests the certificate for exactly those. A name
hosted elsewhere (Vercel issues its own) is left off, so renewals never fail
on it. After changing an A record or CNAME, re-run the playbook.

**Moving a frontend from Vercel to this server:** its repo has a
`feat/docker-deploy` branch with a Dockerfile and CI that builds and tags the
image and pushes it to GHCR. Merge that branch, set `app_web_image` /
`app_admin_image` in `group_vars/all/main.yml`, re-run the playbook, then
point the DNS record at the server and re-run once more for the certificate.

## Docker context: run `docker` commands against the server from your laptop

A Docker context makes your local `docker` CLI talk to the server's Docker
over SSH, so `docker ps`, `docker logs`, `docker exec` and `docker compose`
work as if the containers were on your machine. Nothing is opened on the
server: it reuses the same SSH login as Ansible (no Swarm, no TCP port 2376).

**Who can use it:** only people with a **deploy key** (`gik-admin deploy-key add …`).
Access to Docker on the server is root-equivalent, so backup keys do not get it.

### One-time setup

```bash
# 1. Your SSH key must be registered as a deploy key, and work:
ssh deployer@<server IP> true

# 2. Create the context (name it after the server)
docker context create gik-oracle --description "GIK on Oracle" --docker "host=ssh://deployer@84.8.143.157"

docker context ls
```

Use the IP (or `api.godinkenyamissions.com`) rather than a name that may later
move, and make sure the host is in `~/.ssh/known_hosts` first (step 1 does that).

### Using it: prefer `--context` per command

`docker context use gik-oracle` switches **every** later `docker` command in
**every** terminal to production until you switch back. It is easy to forget
and run something destructive on the server. Prefer one of these:

```bash
docker --context gik-oracle ps                                   # one command
DOCKER_CONTEXT=gik-oracle docker ps                              # same, via env var

# For a working session in one terminal only:
export DOCKER_CONTEXT=gik-oracle     # ...work...     unset DOCKER_CONTEXT
```

If you do use `docker context use gik-oracle`, switch back with
`docker context use default` when done. `docker context show` prints the
active one; add it to your shell prompt if you use contexts a lot.

### Common how-tos

| Task | Command |
|---|---|
| List containers | `docker --context gik-oracle ps` |
| Follow backend logs | `docker --context gik-oracle logs -f --tail 200 missions_backend` |
| nginx logs | `docker --context gik-oracle logs --tail 200 missions_nginx` |
| Django shell | `docker --context gik-oracle exec -it missions_backend python manage.py shell` |
| Run a management command | `docker --context gik-oracle exec missions_backend python manage.py <command>` |
| Create another admin | `docker --context gik-oracle exec -it missions_backend python manage.py createsuperuser` |
| psql into the database | `docker --context gik-oracle exec -it missions_postgres psql -U postgres -d missions_db` |
| Container CPU / memory | `docker --context gik-oracle stats --no-stream` |
| Restart the backend | `docker --context gik-oracle restart missions_backend` |
| Disk used by Docker | `docker --context gik-oracle system df` |

Check the actual database user and name in the server's `.env`
(`ssh deployer@<IP> cat /opt/missions/app/.env`) if `psql` refuses.

### Docker Compose through the context

Compose reads the compose files **from your laptop** but runs the containers
on the server. Bind mounts (`./nginx.conf`, `./frontend/dist`, …) are resolved
**on the server**, and the server also has its own `.env` and the
Ansible-generated `docker-compose.override.yaml`, which your laptop does not.
So for anything that (re)creates containers, run Compose on the server:

```bash
ssh deployer@<IP> 'cd /opt/missions/app && docker compose ps'
ssh deployer@<IP> 'cd /opt/missions/app && docker compose up -d'
```

Read-only commands by container name (`ps`, `logs`, `exec`, `stats`) are fine
through the context. Changes to configuration go through Ansible, not by hand.

### Do not

- `docker --context gik-oracle compose down -v`, `volume rm`, `system prune --volumes`:
  these delete the database volume. Backups exist, but restoring loses the
  changes since the last snapshot.
- Build images through the context (`docker --context gik-oracle build`): it
  builds on the 1 GB server. CI builds the image.
- Leave `docker context use gik-oracle` active and forget it: run
  `docker context show` when unsure.

### Removing access

Delete the person's deploy key (`gik-admin deploy-key delete <name>`). Their
context stops working immediately; they can remove it locally with
`docker context rm gik-oracle`.

## 5. Point GitHub Actions at the new server

Repo → Settings → Secrets and variables → Actions:

| Secret | Value |
|--------|-------|
| `HOST` | `godinkenyamissions.com` (or `terraform output -raw public_ip`) |
| `USERNAME` | `deployer` |
| `PROJECT_PATH` | `/opt/missions/app` |
| `SSH_PRIVATE_KEY` | private half of a deploy key (`gik-admin deploy-key add`) |

Use a dedicated key for CI:
```bash
ssh-keygen -t ed25519 -f ~/.ssh/gik_ci_deploy -N "" -C github-actions-deploy
```
Register it with `infra/v2/scripts/gik-admin deploy-key add ~/.ssh/gik_ci_deploy.pub`
and put the private key (`~/.ssh/gik_ci_deploy`) in the secret.

---

## Storage and backups

**What lives where.** The boot disk (50 GB) holds only the OS. The **data disk**
(50 GB, `/srv/data`) holds Docker (images, Postgres, uploads) and local backups.
Rebuilding or replacing the VM leaves the data disk alone.

| What | Rough size |
|------|------------|
| Docker images (×2 during updates) | ~5 GB |
| Postgres | small: < 2 GB for years of text records |
| Uploads (media) | the real driver: photos up to 5 MB; ~2 GB per 1,000 photos |
| Local DB snapshots (3 kept) | a few × the DB size |

Grow the disk when needed, with no downtime: raise `data_volume_size_gb`,
`terraform apply`, then on the VM run `sudo resize2fs $(findmnt -no SOURCE /srv/data)`.

**Backups, three copies:**
1. **On the server**: `gik-db-backup` runs daily at 01:30. It makes a `pg_dump`
   with one compressed file per table. If no table changed, nothing new is kept.
   The newest 3 snapshots are kept in `/srv/data/backups/gik/db/`.
2. **Offsite**: each new snapshot is uploaded to the `gik-backups` bucket (`db/`,
   deleted after 30 days), and new uploads are synced to `media/`. The VM signs in
   as itself (instance principal), so no keys are stored on it.
3. **Team machines** (optional): `backup-client/` pulls each new snapshot to
   people's own computers, downloading only the tables that changed.

Run a backup now: `ssh ubuntu@<ip> sudo gik-db-backup`. Logs: `journalctl -u gik-db-backup`.

---

## Gotchas

1. **Two firewalls.** Traffic must pass the *security list* (Terraform) **and**
   the VM's *iptables* (Ansible). Oracle's Ubuntu images reject every port but 22
   by default. If a port is unreachable, check both.
2. **ARM.** A1 servers are `arm64`. `.github/workflows/build-and-push.yaml`
   builds the image for both `amd64` and `arm64`. A1 servers can only run images
   that include an `arm64` build. Postgres, Redis, nginx and Watchtower all do.
3. **Docker bypasses the host firewall.** Ports published by compose are reachable
   even if iptables does not allow them. The Ansible-managed
   `docker-compose.override.yaml` removes the public Postgres/Redis/Django ports in
   production, and the security list does not open them either.
4. **The OS image is pinned after creation.** Terraform ignores newer Ubuntu
   images so it never rebuilds the server on its own. Ansible applies OS updates in place.
5. **`terraform destroy` refuses to run** because the data disk and the reserved IP
   have `prevent_destroy`. That is deliberate: they hold the data and the address DNS
   points to. To tear everything down, first take a backup, then remove those lines in
   `terraform/compute.tf`.
6. **Never change Docker's data location on a running server.** Images and volumes
   would stay at the old path and Postgres would start empty. `docker_data_root` is
   meant to be set once, before the first run.

## Remote state (later)

Terraform's state (`terraform/terraform.tfstate`) maps this code to the real
resources. It is gitignored and lives only on your laptop, so back it up. Once
someone else needs to run Terraform, move it to an Object Storage bucket
(Terraform's `oci` backend) so everyone shares one copy.

## Still to do (not handled here)

- **Renew the GHCR pull token before 2027-12-16.** The server pulls the
  private image with a classic token on the shared GIK account
  (`godinkenyadev-ops`, `read:packages` only). If it expires, image pulls,
  Watchtower updates and CI deploys stop. To replace it: create a new token
  the same way, `ansible-vault edit ansible/group_vars/all/vault.yml`, set
  `vault_ghcr_token`, re-run the playbook, then `docker restart
  missions_watchtower` on the server (Watchtower keeps reading the old login
  file until it restarts).
- **Raise HSTS** (`app_hsts_max_age`) from 1 day to 1 year once HTTPS has run
  smoothly for a while.
- **Restore drill:** restore one offsite dump into a scratch database once, so
  the steps are known before they are needed.
