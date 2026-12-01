# IT service desk chatbot

A proof of concept for Sheffield Hallam University: a chatbot that helps students with IT problems
and offers to pass the problem to IT staff when it cannot. It runs as three copies on a Kubernetes
cluster, inside a three-node Proxmox cluster, on one Windows PC. The language model runs on the same
PC and nothing is sent to an outside AI service.

Version **1.0.0**. Changes between versions are listed in [CHANGELOG.md](CHANGELOG.md).

## What is in this repository

| Folder | What it holds | Start with |
|---|---|---|
| `services/chat/` | The chat service: the web page, the HTTP service behind it, hand-over tickets, tests and measurements. A Python package, `chat` | [services/chat/README.md](services/chat/README.md) |
| `infra/` | Scripts and configuration that build the platform from nothing: virtual machines, Proxmox, Kubernetes, storage, monitoring, the database, the chat service and the off-site backup, with the tests of each | [infra/README.md](infra/README.md) |
| `report-pack/` | Plain-language source material for the report and slides: architecture, build log, troubleshooting, test results, limitations | [report-pack/README.md](report-pack/README.md) |
| `notes/` | The decisions made and why, a log of each working session, and dated evidence with the raw output of the test runs | [notes/README.md](notes/README.md) |
| `research/` | Notes on the assignment and the module, and the first requirements and stack plan | [research/README.md](research/README.md) |

## What you need

To run the tests of the chat service, only:

- Windows 10 or 11 with PowerShell
- Python 3.11 (`py -3.11 --version` should answer)
- Git
- An internet connection for the first install (the libraries, and a copy of the Chromium browser
  of about 350 MB for the page tests)

To run the chat service itself, also:

- A PostgreSQL 18 database with the pgvector extension. The one this project uses is in the cluster.
- [Ollama](https://ollama.com) with the models `qwen3.5:27b` and `bge-m3` pulled. It was built and
  measured on a graphics card with 32 GB of memory.

To build the whole platform, also: a PC with Hyper-V, an `E:` drive (the scripts keep the virtual
machines in `E:\eam-vms`), the OpenSSH client that comes with Windows, an internet connection, and
`kubectl`, `helm` and `qemu-img` installed.
The cluster holds about 35 GB of memory while it runs; the PC it was built on has 64 GB. See
[infra/README.md](infra/README.md).

## Set up and test the chat service

```powershell
git clone https://github.com/Abdull965/it-ai-chatbot.git
cd it-ai-chatbot
cd services\chat
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements.lock -e ".[dev]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest -q
```

The tests take about three minutes and need nothing else running: no model, no database, no
cluster. Tests that need the database are skipped unless `DATABASE_URL` is set, and the two that
open the page served by the cluster are skipped unless `CHAT_CLUSTER_ENTRY` is set. The summary line
also counts seven "xfailed": known minor defects in reading, splitting and fetching help pages,
recorded as tests that are expected to fail. `requirements.lock` fixes the version of every library, so each install gets the
same code.

## Run the chat service on a PC

The service reads its settings from the environment:

| Setting | Meaning | Default |
|---|---|---|
| `DATABASE_URL` | Where the PostgreSQL database is, as a connection address | none; required |
| `OLLAMA_URL` | Where Ollama answers | `http://127.0.0.1:11434` |
| `CHAT_MODEL` | The language model | `qwen3.5:27b` |
| `CHAT_HOST` | The address the service listens on | `127.0.0.1` |
| `CHAT_PORT` | The port it listens on | `8000` |
| `CHAT_MAX_IN_FLIGHT` | How many requests one copy handles at once | `8` |

`DATABASE_URL` has the form `postgresql://user:password@host:5432/database`. With the cluster
running, `scripts\Connect-DevDatabase.ps1` opens a tunnel to its database and sets `DATABASE_URL`
for the session; it needs `kubectl` and the cluster's credentials file, which the build puts in
`%USERPROFILE%\.kube\eam-cluster.yaml`. If PowerShell refuses to run the script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. Once `infra\host\01-open-model-to-cluster.ps1` has been run, Ollama
answers on the cluster network's address and no longer on `127.0.0.1`, so `OLLAMA_URL` has to say so
(leave that line out otherwise). Then, still in `services\chat`:

```powershell
. .\scripts\Connect-DevDatabase.ps1
$env:OLLAMA_URL = 'http://10.50.0.1:11434'
.\.venv\Scripts\python.exe -m chat.schema
.\.venv\Scripts\python.exe -m chat.loader library
.\.venv\Scripts\python.exe -m chat.web
```

The `chat.schema` and `chat.loader` lines create the tables and load the help library; both are safe to repeat and
are only needed on an empty database. The page is then at http://127.0.0.1:8000.

## Build the platform and run the service in the cluster

Once per PC, as administrator: enable
Hyper-V and run `infra\hyperv\01-network.ps1`, then sign out and in again. Then, with your normal
account:

```powershell
cd infra
.\Build-All.ps1
```

This creates every virtual machine, installs each layer in order, installs the chat service and runs
the platform's tests. On 2026-12-01 a run from nothing, with the database restored from the backup,
took 35 minutes. Two more scripts are run once as administrator: `host\01-open-model-to-cluster.ps1`
lets the cluster reach the model (until then every question gets "not available at the moment"), and
`host\02-site-names.ps1` tells the PC where `https://chat.eam.test` is.
A new build has empty tables: the help library is loaded from a PC with the tunnel, `OLLAMA_URL`,
`chat.schema` and `chat.loader` lines of the section above (the loader fetches the pages from the
internet and needs Ollama), unless the build was set to restore the database from a backup.
[infra/README.md](infra/README.md) has each step, the secrets kept outside this repository, the
off-site backup and how to restore from it.

To switch the cluster off and on afterwards, from `infra`:

```powershell
.\proxmox\Stop-Cluster.ps1
.\proxmox\Start-Cluster.ps1
```

## Versions

The version number is written once, in `services/chat/src/chat/__init__.py`; the package and the
service's published contract (`/api/openapi.json`) both take it from there. Each release is a Git tag
of the form `v1.0.0`. To use a particular version:

```powershell
git checkout v1.0.0
```

## Secrets

No password, key or token is in this repository. The build scripts create them on the PC, under
`%USERPROFILE%\.eam`, `%USERPROFILE%\.ssh` and `%USERPROFILE%\.kube`, and `infra/README.md` lists
each one. The one you make yourself is the Amazon access key for the off-site backup. The storage
encryption key (`%USERPROFILE%\.eam\longhorn-crypto-key`) is needed to restore a backup: keep a copy
of it somewhere other than the PC.

## What this is not

A proof of concept, not a service ready for students. No real IT staff read the tickets, there is no
sign-in, and advice from the model's own knowledge is labelled but not checked.
[report-pack/09-limitations-and-future.md](report-pack/09-limitations-and-future.md) lists what real
use would need.
