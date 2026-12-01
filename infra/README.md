# Infrastructure

Everything needed to rebuild the platform the chatbot runs on, as scripts and configuration files.

## Network plan

One private network, `10.50.0.0/24`, on a Hyper-V internal switch named `eam-cluster`. Only this PC and the virtual machines are on it.

| Address | What |
|---|---|
| 10.50.0.1 | This PC. Gateway for the VMs, and where the AI model server (Ollama) listens once `host\01-open-model-to-cluster.ps1` has been run. |
| 10.50.0.10 | Reserved: shared address for the cluster's API |
| 10.50.0.11 | `k3s-1` — Kubernetes node, a VM inside Proxmox |
| 10.50.0.12 | `k3s-2` — Kubernetes node, a VM inside Proxmox |
| 10.50.0.13 | `k3s-3` — Kubernetes node, a VM inside Proxmox |
| 10.50.0.21–23 | `pve-1` to `pve-3` — Proxmox nodes, Hyper-V VMs. Web page on port 8006. |
| 10.50.0.30 | `storage-1` — the disk the Proxmox nodes share, over iSCSI |
| 10.50.0.200–220 | Reserved for the load balancer to hand out to services |

There are two layers of virtual machine since 2026-11-25 (decisions D-031 and D-032). Hyper-V runs three Proxmox nodes and one storage machine. The Proxmox nodes form a cluster, and each runs one Kubernetes node. If a Proxmox node fails, the cluster restarts its Kubernetes node on another.

Each Proxmox node: 6 virtual CPUs, 11 GB RAM. Each Kubernetes node: 4 virtual CPUs, 5 GB RAM, 60 GB disk on the shared storage, Ubuntu Server LTS. Three nodes at each layer because a cluster needs a majority to agree, and three is the smallest number that survives losing one.

The plan (names, addresses, which Kubernetes node lives where) is in one file, `proxmox/nodes.ps1`.

The range was chosen to stay clear of the home network (`192.168.8.x`), the VPN (`10.5.x.x`) and Hyper-V's own default switch (`172.x`).

## Scripts

Run in this order to build everything from nothing.

| Script | Run as | What it does |
|---|---|---|
| `hyperv/00-prepare.ps1` | Your normal account, once | Downloads the pinned Ubuntu image, checks its checksum, converts it for Hyper-V, and creates the SSH key. Needs qemu-img (`winget install cloudbase.qemu-img`). |
| `hyperv/01-network.ps1` | Administrator, once | Creates the switch, this PC's address on it, and internet access for the VMs. Also lets your account manage Hyper-V. |
| `proxmox/00-create-storage.ps1` | Your normal account (must be in Hyper-V Administrators), as are all below | Creates the storage machine and offers its second disk to the Proxmox nodes over iSCSI. |
| `proxmox/01-prepare-discs.ps1` | | Downloads the pinned Proxmox installer, checks its checksum, and makes one disc per node that installs by itself. |
| `proxmox/02-create-node.ps1` | | Creates one Proxmox node as a Hyper-V VM and waits while it installs. Run once per node. |
| `proxmox/03-form-cluster.ps1` | | Joins the three nodes into one cluster and attaches the shared disk. |
| `proxmox/04-create-guests.ps1` | | Creates the three Kubernetes nodes as VMs inside Proxmox. |
| `proxmox/05-high-availability.ps1` | | Tells Proxmox to restart a Kubernetes node elsewhere if its Proxmox node fails. |
| `proxmox/99-remove-everything.ps1 -Yes` | | Not part of a build: deletes all four machines and their disks, to test a rebuild from nothing. |

Supporting files:
- `hyperv/02-create-node.ps1`, `hyperv/cloud-init/`, `hyperv/lib/New-SeedIso.ps1` — create an Ubuntu VM directly on Hyper-V. Now used only for the storage machine; until 2026-11-25 the Kubernetes nodes were made this way.
- `proxmox/discs/`, `proxmox/storage/`, `proxmox/cluster/` — the parts of the scripts above that run on the machines themselves.
- `proxmox/cloud-init/` — the first-boot settings of a Kubernetes node inside Proxmox.
- `proxmox/Save-VmScreen.ps1` — saves a picture of a Hyper-V VM's screen, to see where an unattended install has got to.

## Switching the cluster off and on

The cluster holds about 35 GB of the PC's memory while it runs.

```powershell
.\proxmox\Stop-Cluster.ps1     # Kubernetes machines first, then the nodes, storage machine last
.\proxmox\Start-Cluster.ps1    # storage machine first, then the nodes, then the Kubernetes machines
```

Measured on 2026-11-25: stopping took 148 s and left 43.0 GB free; starting took 416 s, most of it waiting for storage (412 s and 410 s on 2026-11-30 and 2026-12-01). The start script finishes only when every node has reported in for itself and, if the chatbot is installed, it answers a real request. After the whole cluster has been off, every storage volume shows as faulted for the first minutes and recovers by itself; `Start-Cluster.ps1` waits until all are healthy before it says the cluster is up. Since 2026-11-26 the machines do not start when the PC starts (our choice: on 2026-11-26 the machines had started by themselves after a boot and left the PC with 3.5 GB of memory free). After a PC restart, crash included, the cluster stays off until `Start-Cluster.ps1` is run.

The storage machine exercise: `proxmox\tests\Invoke-StorageLoss.ps1 -Yes` cuts the power to the storage machine for three minutes and records what happens. Run on 2026-11-29: everything stops and nothing recovers by itself; afterwards reset the three Kubernetes machines (`qm reset 101` on pve-1, `102` on pve-2, `103` on pve-3) and run `Start-Cluster.ps1`, which waits until the chatbot really answers. With `-OutageSeconds 30` or `60` (2026-12-01) the system healed by itself.

To check the Proxmox layer at any time (24 checks: majority, shared storage on every node, each Kubernetes machine started on its own node and on shared storage):

```powershell
.\proxmox\tests\Test-ProxmoxCluster.ps1
```

## Things to know about Proxmox on Hyper-V

- The Proxmox VMs are generation 1. As generation 2 the Proxmox 9.2 installer could not find its own disc.
- Each has virtualisation passed through and MAC address spoofing allowed, or the VMs inside it would be slow and unreachable.
- The storage machine is a single point of failure for the Proxmox layer. Kubernetes keeps its own three copies of data on top (Longhorn), but a Kubernetes node cannot run while its disk is unreachable.
- The Proxmox web page is at `https://10.50.0.21:8006` (any node), user `root`. The password is in `%USERPROFILE%\.eam\pve-root-password`.
- Only this PC and the nodes themselves can reach a node's SSH and web page; the Kubernetes machines cannot (Proxmox's firewall, set by `03-form-cluster.ps1`). Root logs in over SSH with the key only.
- A Kubernetes machine cannot be moved off its own node by hand while that node is up: Proxmox refuses. To empty a node, put it into maintenance mode (`ha-manager crm-command node-maintenance enable pve-2`, and `disable` to bring its machine home).
- `kubectl` on this PC talks to `k3s-1` only (the shared API address 10.50.0.10 is still not active), so it does not answer while `k3s-1` is down or being restarted elsewhere.

## Things kept outside this folder on purpose

| Where | What | Why not in Git |
|---|---|---|
| `E:\eam-vms\images\` | The downloaded Ubuntu image and its converted copy | Large, and can be downloaded again |
| `E:\eam-vms\<node>\` | Each VM's disk and seed disc | Large, machine-specific |
| `%USERPROFILE%\.ssh\eam_cluster` | The private SSH key for logging in to the nodes | A secret. Anyone holding it can administer the cluster. |

## Building the Proxmox layer

```powershell
.\proxmox\00-create-storage.ps1
.\proxmox\01-prepare-discs.ps1
.\proxmox\02-create-node.ps1 -Name pve-1 -Ip 10.50.0.21 -Mac 00155D500021 -InstallerIso E:\eam-vms\iso\pve-1-auto.iso
.\proxmox\02-create-node.ps1 -Name pve-2 -Ip 10.50.0.22 -Mac 00155D500022 -InstallerIso E:\eam-vms\iso\pve-2-auto.iso
.\proxmox\02-create-node.ps1 -Name pve-3 -Ip 10.50.0.23 -Mac 00155D500023 -InstallerIso E:\eam-vms\iso\pve-3-auto.iso
.\proxmox\03-form-cluster.ps1
.\proxmox\04-create-guests.ps1
.\proxmox\05-high-availability.ps1
```

A Proxmox node installs itself in about two and a half minutes. On 2026-11-25 the three were created at the same time, by hand; `Build-All.ps1` creates them one after another.

## Forming the Kubernetes cluster

```powershell
.\k3s\01-install-cluster.ps1 -NewCluster    # first time only: starts a new cluster
.\k3s\01-install-cluster.ps1                # any later run: adds or re-adds nodes to it
```

Installs k3s on the three nodes (all of them control-plane nodes) and saves the admin credentials to `%USERPROFILE%\.kube\eam-cluster.yaml`. `k3s\install-node.sh` is the part that runs on each node.

To use the cluster from this PC:

```powershell
$env:KUBECONFIG = "$HOME\.kube\eam-cluster.yaml"
kubectl get nodes
```

Two more secrets live outside this folder: the cluster token (`%USERPROFILE%\.eam\k3s-token`) and those admin credentials. Neither belongs in Git.

`10.50.0.10` is reserved as a single shared address for the cluster's API; it is not active yet.

## Platform services

Run in order. Each is safe to run again, except the restore at the end, which is for a new, empty database and refuses any other.

| Script | What it adds |
|---|---|
| `platform/01-metallb.ps1` | MetalLB: gives services a real address from `10.50.0.200–220`. The cluster's web entry point (Traefik) is on `10.50.0.200`. |
| `platform/02-cert-manager.ps1` | cert-manager and a private certificate authority, so sites get HTTPS certificates automatically. Saves the CA's public certificate to `%USERPROFILE%\.eam\eam-ca.crt`. |
| `platform/03-longhorn.ps1` | Longhorn: storage kept in three copies across the nodes. It is the cluster's default, so any volume gets it. Also lets monitoring read storage health. |
| `platform/04-monitoring.ps1` | Prometheus, Grafana and Alertmanager. Grafana is at `https://grafana.eam.test`; its admin password is in `%USERPROFILE%\.eam\grafana-admin-password`. |
| `platform/05-entry-point-and-dns.ps1` | Runs the entry point and the internal name lookup on every node, and redirects plain HTTP to HTTPS. |
| `platform/06-database.ps1` | The chatbot's database: PostgreSQL 18 with pgvector, three copies with automatic takeover, in the `chatbot` namespace. The owner's login is in the secret `chatbot-db-app` and is used only to create tables, load help pages and restore a backup. Running programs use three narrower logins made here (`chat_web`, `ticket_staff`, `backup_reader`; secrets `chatbot-db-chat-web`, `-ticket-staff`, `-backup-reader`), whose rights are granted by `07-chat-service.ps1` from `chat\grants.sql`. Connections must be encrypted, and only pods in `chatbot` labelled `chatbot/db-access=true` can reach it. Its volumes are encrypted; the key is also saved at `%USERPROFILE%\.eam\longhorn-crypto-key`. Backed up by `08-backup.ps1`. |
| `platform/07-chat-service.ps1` | The chatbot itself: builds the chat service into a container image on the storage machine, loads it onto each Kubernetes node, and runs three copies behind `https://chat.eam.test`, with a daily job that deletes tickets over 90 days old. There is no image registry, so a node rebuilt from nothing needs this run again. Answers also need `host\01-open-model-to-cluster.ps1` (below). |
| `platform/08-backup.ps1 -Bucket <name> -Region <region>` | The backup that leaves the PC. Every night at 03:30 UK time a job writes a full dump of the database to a small encrypted volume, and at 04:30 UTC Longhorn uploads that volume to an Amazon S3 bucket, keeping the last seven backups. A dump that has not succeeded for 26 hours raises the alert `DatabaseDumpStale` in Prometheus. Needs the bucket and key described under "The off-site backup" below. `Build-All.ps1` runs it only when given `-BackupBucket` and `-BackupRegion`. |
| `platform/09-restore-database.ps1` | Not part of a normal build. Loads the database from the off-site backup onto a cluster that has just been built: see "The off-site backup" below. |

Call these scripts plainly, for example `.\platform\03-longhorn.ps1`. Do not add `2>&1`: Helm prints harmless warnings on its error channel, and in Windows PowerShell 5.1 that redirect turns them into errors that stop the script half way.

## Database logins

No running program uses the database owner's login (decision D-036). `06-database.ps1` makes three logins and a secret for each; `07-chat-service.ps1` creates the tables with a short job under the owner's login and then gives each login its rights from `platform\chat\grants.sql`.

| Login | Used by | Secret | May |
|---|---|---|---|
| `chat_web` | the three copies of the chat service | `chatbot-db-chat-web` | read help pages; add a ticket (its six student-supplied fields only); see whether tickets are closed |
| `ticket_staff` | `platform\chat\Invoke-TicketTool.ps1`, the nightly clean-up | `chatbot-db-ticket-staff` | read and delete tickets; change only what closing a ticket changes |
| `backup_reader` | the nightly dump | `chatbot-db-backup-reader` | read the three tables |
| `chatbot` (owner) | the table job, the page loader, the development tunnel, the restore job, the test client of `tests\Test-DatabaseClient.ps1` | `chatbot-db-app` | everything in the `chatbot` database |

Staff commands: `.\platform\chat\Invoke-TicketTool.ps1 list`, `show <reference>`, `close <reference>`.

To change a login's password: delete its secret and run `06-database.ps1` again (it makes a new one, and the operator applies it), then restart whatever uses it (`kubectl rollout restart deployment/chat -n chatbot` for `chat_web`).

If a login's password was changed from inside the database (PostgreSQL lets any login change its own), pods already running carry on but new ones fail with "password authentication failed", and the operator does not notice. Make it apply the secret again by changing anything on the secret, for example `kubectl annotate secret chatbot-db-chat-web -n chatbot nudge=1` followed by `kubectl annotate secret chatbot-db-chat-web -n chatbot nudge-`.

`tests\Test-DatabaseLogins.ps1` tries what each login may and may not do; `tests\Test-DatabaseLoginEscapes.ps1` tries ways round.

## The off-site backup

Made by hand in the AWS console, once (done on 2026-11-29, free plan, $100 credit):

1. An S3 bucket: private ("Block all public access" on), encrypted (SSE-S3), no versioning. Ours is `eam-backup-7k3q9x` in `eu-north-1` (Stockholm).
2. An IAM user with no console access and one inline policy that allows listing that bucket and reading, writing and deleting objects in it, and nothing else in the account.
3. An access key for that user, downloaded as a file and moved to `%USERPROFILE%\.eam\aws-backup-key.csv`. It is never pasted anywhere or put in Git.

Then:

```powershell
.\platform\08-backup.ps1 -Bucket eam-backup-7k3q9x -Region eu-north-1
.\tests\Test-BackupRestore.ps1
```

The test runs the dump and the upload now, restores the backup from the bucket into a throwaway namespace, loads it into a throwaway PostgreSQL and compares it with the live database. It takes about two and a half minutes and adds one backup of about 100 MB to the bucket.

`tests\Test-BackupRestoreChecksCanFail.ps1` shows those checks fail on a wrong or cut-short dump, in throwaway namespaces. Each run of `Test-BackupRestore.ps1` counts as one of the seven backups kept.

What a restore needs: the bucket, its key, **the storage encryption key** (`%USERPROFILE%\.eam\longhorn-crypto-key`), because the backup is uploaded still encrypted, and a cluster with Longhorn, which these scripts build. The key is only on this PC. Keep a copy of it somewhere else (not in the bucket), or losing the PC loses the backup with it. This repository has a copy on GitHub; the keys are not in it.

Restoring onto a cluster built from nothing (done on 2026-11-29):

```powershell
.\Build-All.ps1 -BackupBucket eam-backup-7k3q9x -BackupRegion eu-north-1 -RestoreDatabase -RestoreBackupUrl '<address of the backup to load>'
```

The bucket now holds backups from more than one cluster, so the backup has to be named. The address is the one Longhorn shows for a backup (`s3://...?backup=...&volume=...`); the last backup check's result file in `notes\evidence\assets` (`backup-restore-check-*.txt`) prints it. If you do not have it, run without `-RestoreBackupUrl`: the build stops at the restore step, about half an hour in, and lists the newest backup from each cluster. Then carry on with `-StartAt 'Database loaded from the backup' -RestoreBackupUrl '<the one you chose>'`.

That runs `06-database.ps1`, then `08-backup.ps1`, then `platform\09-restore-database.ps1`, and only then `07-chat-service.ps1`. The order matters: 07 creates empty tables, and a dump cannot be loaded over them. `09-restore-database.ps1` loads the backup as the database's owner in one transaction and refuses a database that already has tables. If the bucket holds backups from more than one cluster it lists the newest of each and stops, and you pass the one you want as `-BackupUrl` (`-RestoreBackupUrl` on `Build-All.ps1`). Give it `-Expect @{ TICKETS = 257 }` (or `-RestoreExpect` on `Build-All.ps1`) and it fails if the restored figures differ. The dump carries no permissions; 07 gives them again from `chat\grants.sql`.

The old cluster's backups stay in the bucket under its volume's name and are never pruned by the new cluster.

Cost: storage of under 1 GB, a few cents a month from the credit. Nothing in AWS is running. To remove it all: empty and delete the bucket, and delete the IAM user.

## Checking the platform

```powershell
.\tests\Test-Platform.ps1
```

Publishes a throwaway site on replicated storage, fetches it over HTTPS with certificate checking, confirms the volume has three healthy copies and that Grafana answers, then removes what it created. Run it after any platform change.

The other scripts in `tests\` each look at one part in depth: `Test-Certificates`, `Test-LoadBalancer`, `Test-StoragePersistence`, `Test-ClusterNetwork`, `Test-Monitoring`, `Test-PlatformHardening` (encryption at rest, default storage, three copies, one per node, HTTP redirect), `Test-Database` (three copies, encrypted on disk, followers in step), `Test-DatabaseLogins` (38 checks: as each of the three narrow database logins, what it can do and what the database refuses, and that nothing is connected as the owner), `Test-ChatService` (the chatbot in the cluster, 18 checks: three copies, HTTPS, a ticket stored, shown and closed by the staff tool and not readable by the service itself, the clean-up job, and that the service is not root, cannot write its files, holds no Kubernetes credentials, checks the database's certificate, can reach the database but not the internet, is reachable only through the entry point, and is rate-limited there), `Test-ChatChecksCanFail` (shows that four of those checks do report a failure when the protection is missing, in a throwaway namespace), `Test-ChatApiEdges` (bad requests through the entry point get the documented refusals), `Test-DatabaseClient` (connects over the network with the database owner's login: encryption in transit, who may connect, what that account may do; add `-IncludeFailover` to kill the primary and measure what a client sees) and `Test-PlatformRerun` (runs the four install scripts again and checks nothing changed). Each prints PASS or FAIL per check and saves its result under `notes\evidence\assets`.

Checks on the scripts themselves, added 2026-12-01. They run the real scripts against recorded answers, so they need no cluster, except where said:

| Script | What it checks |
|---|---|
| `tests\Test-RestoreDatabaseLogic.ps1` | The restore's decisions: which backup it picks, when it refuses, what `-Expect` accepts (19 checks) |
| `tests\Test-RestoreJobSql.ps1` | The restore itself, loading a dump as a non-administrator into a throwaway PostgreSQL. **Uses the live cluster**: it creates the namespace `tester-restore-sql` and removes it (10 checks) |
| `tests\Test-BuildAllSteps.ps1` | The order of steps in `Build-All.ps1` with and without `-RestoreDatabase`, and `-StartAt` (13 checks) |
| `proxmox\tests\Test-StartClusterLogic.ps1` | `Start-Cluster.ps1`'s waits, with a stand-in cluster and clock (20 checks) |
| `proxmox\tests\Test-StorageLossHealthyRule.ps1` | The rule `Invoke-StorageLoss.ps1` uses to call the system healthy. Reads the live cluster, changes nothing (13 checks) |

`tests\Test-DatabaseClient.ps1 -IncludeFailover` kills the main database copy and checks that writes resume, none is lost, and all three copies come back (19 checks; repaired on 2026-12-01, when its test pods were being refused by the namespace's own rules).

## Building everything in one go

```powershell
.\Build-All.ps1
```

Runs every script above in order (except `01-network.ps1`, which is a one-time administrator step), then the tests, timing each step. On 2026-11-23 the ten build steps took 15 minutes 30 seconds from no machines to a fully installed platform. That figure does not include the tests: on that run the script stopped during the second test because of a fault in the script itself, since fixed, and the remaining tests were run separately afterwards. (A clean run of build and tests in one pass came later: see below.)

Since 2026-11-25 it builds the Proxmox layer too. On 2026-12-01 it was run from nothing with `-RestoreDatabase` in one uninterrupted run: 35 minutes 1 second including the eleven test scripts, 28 minutes 51 seconds for the build steps alone. (Two nights earlier the same run had stopped twice, on faults since fixed.) `-StartAt` carries on from a named step after a failure has been fixed.

To delete everything first (all four machines and their disks; the downloaded image, installer discs and keys are kept):

```powershell
.\proxmox\99-remove-everything.ps1 -Yes
```

## Losing a node

The Proxmox-layer exercise is `proxmox\tests\Invoke-NodeFailover.ps1 -Node pve-3 -Yes`: it cuts the power to a Proxmox node, times how long Proxmox takes to restart its Kubernetes node elsewhere and what a visitor sees meanwhile, then switches the node back on. It deletes nothing.

A Kubernetes machine that is lost outright is not replaced by a script today. Proxmox restarts it on another node if its own node fails; if its disk were destroyed, the route back is the full rebuild above.

`k3s\Restore-Spread.ps1` puts the entry point and name lookup back to one copy per node, and can be run at any time.

`k3s\01-install-cluster.ps1` only ever starts a cluster when given `-NewCluster`, which `Build-All.ps1` does. Do not pass it by hand while any node still holds the cluster.

### Removed on 2026-12-01

Three scripts from before the Proxmox layer were deleted: `hyperv\99-remove-nodes.ps1`, `k3s\02-replace-node.ps1` and `tests\node-loss\Invoke-NodeLossExercise.ps1`. They acted on Hyper-V machines named `k3s-1` to `k3s-3`, which no longer exist, and two of them would have created a Hyper-V machine on an address a running node uses. The node-loss results of 2026-11-23 in the report pack were produced with them. They are not in this repository's history.

## Settings on the PC itself

Two scripts change Windows settings, so they are run by you, as administrator, once each. Each can be undone with `-Remove`.

| Script | What it changes |
|---|---|
| `host\01-open-model-to-cluster.ps1` | Makes the AI model server (Ollama) listen on the cluster network only, and adds a firewall rule letting only the three cluster machines reach it. Run it after the models have finished downloading. |
| `host\02-site-names.ps1` | Adds the cluster's site names to the Windows hosts file so a browser can open them. |

The first was run on 2026-11-25; the second has not been. Since then Ollama listens on 10.50.0.1 only, so tools on this PC must be told where it is (`$env:OLLAMA_URL = 'http://10.50.0.1:11434'`), and Ollama has to be running for the chatbot in the cluster to answer.

## Opening the sites in a browser

The names are private, so this PC has to be told where they are: run `host\02-site-names.ps1`.

The browser will warn about the certificate until the private CA (`%USERPROFILE%\.eam\eam-ca.crt`) is imported as a trusted root. Importing it is optional and is your decision: it makes this PC trust any certificate that CA signs.
