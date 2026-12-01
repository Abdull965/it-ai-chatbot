# Changelog

Versions follow [Semantic Versioning](https://semver.org). Each release is a Git tag, `v` followed by
the number.

## 1.0.0 — 2026-12-01

The first packaged release: the system as built and tested between 2026-11-23 and 2026-12-01.

- **Chat service** (`services/chat`): the chat page, replies shown as they are written, answers from
  a help library of 39 pages with their sources, a label saying what each reply rests on, the offer
  to pass a problem to IT staff, hand-over tickets and the staff command for them.
- **Platform** (`infra`): three Proxmox nodes and a storage machine on Hyper-V, three Kubernetes
  nodes inside them, load balancer, HTTPS certificates, replicated storage (encrypted for the database), monitoring,
  a three-copy PostgreSQL database with separate logins, a nightly encrypted backup to Amazon S3
  and a tested restore, all built by `infra\Build-All.ps1`.
- **Packaging**: the version is written once, in `services/chat/src/chat/__init__.py`; a README at
  the top of the repository gives the steps to install, configure, run and test.

Earlier work was not versioned. `report-pack/06-build-log.md` records it day by day.
