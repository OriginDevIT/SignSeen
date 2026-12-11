# 6. Backup handling

**Status: Current** for the routines and managed-service settings
stated in the deployment docs. The application itself has no
automated backup feature; backups are an operator routine.

## What a backup contains

A full backup is two parts (`docs/self-hosting.md`, section 5):

1. The database (`pg_dump` of the Postgres database) - all tables
   in `01-data-inventory.md`, including account records, documents,
   sessions, audit events, webhook endpoints and deliveries.
2. The media volume (tar of the `media` volume) - uploaded
   documents, sealed PDFs, field images, witness photos, brand
   logos.

Backups therefore carry personal data (names, emails, signatures,
witness photos). Backup retention, storage location, and access to
backup files are the operator's responsibility; the repo sets no
backup retention period and no backup encryption. Keep backups off
the host, and test a restore before one is needed (load the dump
into a scratch Postgres and point a local stack at it).

## Self-hosted (compose) - Current

Manual routine, documented in `docs/self-hosting.md` (section 5).
No schedule is enforced by the application; the operator chooses
the frequency. The Redis cache is not backed up (no persistence,
reconstructable counters only - see `01-data-inventory.md`).

## Managed deployments - Current, per deploy doc

| Deployment | Database backup | Media / file backup | Source |
| --- | --- | --- | --- |
| AWS | Postgres 16 on RDS, 7-day backups. The stack snapshots the database instead of dropping it if the stack is deleted. | EFS filesystem for media (no backup retention stated in the doc). | `docs/aws.md` |
| GCP | Cloud SQL Postgres 16, daily backups. | Not stated in the doc. | `docs/gcp.md` |
| Azure | Postgres 16 on Flexible Server, 7-day backups. | Not stated in the doc. | `docs/azure.md` |
| Railway | (Managed Postgres; no backup retention stated in the doc.) | `media` volume, 5 GB, stated weekly backups. | `docs/railway.md` |
| DigitalOcean | Dev database: **no backups; deleted if the app is deleted.** A managed Postgres cluster is optional and must be attached separately. | Not stated in the doc. | `docs/digitalocean.md` |
| Fly.io | No backup provision stated in the doc. | No backup provision stated in the doc. | `docs/flyio.md` |
| Vercel | Not applicable: Vercel hosts the web app only. The API, Postgres, storage, and mail still need a host. | Not applicable. | `docs/vercel.md` |

Where a doc states no backup provision, that is a property of the
documented deployment shape, not a claim about the provider.
Confirm the live configuration before relying on it.

## Restore

- Self-hosted: load the database dump into a scratch Postgres and
  point a local stack at it; restore the media tar to the volume
  (`docs/self-hosting.md`, section 5).
- AWS / GCP / Azure: restore from the managed backup (each deploy
  doc has a "Backups, updating, deleting" section with the
  commands).
- No restore has been tested as part of this pack. A restore test
  is the operator's job; an untested backup is not a backup.
