# infra/

All infrastructure for missions_backend, by version.

| Version | Folder | What it is | Status |
|---|---|---|---|
| **v2** | [`v2/`](v2/README.md) | Terraform for Oracle Cloud (Always Free) and a temporary AWS fallback; Ansible for server setup (hardening, Docker, HTTPS, daily backups); backup client and access tooling | **current** |
| v1 | [`v1/`](v1/terraform/README.md) | The original GCP e2-micro VM (Terraform), GitOps notes, frontend deploy guide | previous; kept for reference |

Start with [`v2/README.md`](v2/README.md). To run `docker` commands against the server from your laptop, see its section **Docker context**.

Still shared by both versions:
- `v1/GITOPS.md`: how CI builds the image and Watchtower/the deploy workflow roll it out.
- `v1/FRONTEND_DEPLOY_VITE.md`: how the React build gets into `frontend/dist` on the server.
