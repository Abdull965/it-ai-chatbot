# Build log

What was installed and configured, in order, with the reason. Versions are the ones actually installed.

## 2026-11-23 — Tools on the Windows host

Installed with winget (Windows' package manager) from each publisher's official release. winget checked each download against its published hash.

| Tool | Version | What it is for |
|---|---|---|
| Git | 2.56.1 | Keeps every change to the project's files, with history |
| kubectl | 1.37.2 | The command-line tool for controlling a Kubernetes cluster |
| Helm | 4.3.2 | Installs packaged applications into Kubernetes |
| Ollama | 0.40.16 | Runs the AI language model on the graphics card |

Checks made afterwards: each tool reports its version from the command line, and Ollama's local service answers on the PC.

Settings changed:
- A setting was added to store Ollama's models on E:. It did not take effect: when the models were downloaded later that day they went to Ollama's default folder on C: (`%USERPROFILE%\.ollama\models`, 23.5 GB). The setting was removed so that a restart could not make Ollama look in an empty folder. C: has ample space.

Notes:
- Ollama currently accepts connections only from the PC itself. Before the cluster can use it, it has to listen on the virtual network as well, restricted to the cluster's machines.
- No model has been downloaded yet.

## 2026-11-23 — Hyper-V enabled

Hyper-V (the hypervisor built into Windows 11 Pro) was switched on and the PC restarted. Checked afterwards: the Hyper-V management services are running.

First obstacle: the everyday Windows account could not list or create virtual machines ("You do not have the required permission"). Cause: Hyper-V only lets administrators or members of the "Hyper-V Administrators" group manage it. Fix: the network script below adds the account to that group, which grants VM management without full administrator rights.

Also on this day: the project folder became a Git repository, so every change from here has a history. The module's slides are excluded from it because they belong to the university.

## Network design

A private network (`10.50.0.0/24`) for the cluster, described in `infra/README.md`. The script `infra/hyperv/01-network.ps1` creates it.

## 2026-11-23 — Cluster network created (after a fault)

The first run of the network script failed when creating the virtual switch ("Internal miniport create failed ... file already exists"). After the VPN software's background services on the PC were stopped, the same script succeeded without a restart, which points to the VPN software as the cause. Full account with screenshots: `notes/evidence/2026-11-23.md`.

Result, checked afterwards:
- Virtual switch `eam-cluster` (internal: only this PC and the VMs are connected).
- This PC has address `10.50.0.1` on it.
- NAT is active for `10.50.0.0/24`, so VMs will be able to reach the internet through the PC.

## 2026-11-23 — Operating system image prepared

| Item | Detail |
|---|---|
| Operating system | Ubuntu Server 24.04 LTS ("noble"), official cloud image from cloud-images.ubuntu.com |
| Download check | The file's SHA-256 checksum matched the one Ubuntu publishes, so it arrived intact and unaltered |
| Conversion | Converted from Ubuntu's disk format (qcow2) to Hyper-V's (VHDX) with qemu-img 2.3.0 |

Why a cloud image and not an installer: a cloud image is an already-installed system that configures itself on first boot from a small settings file (a tool called cloud-init). Every node is built the same way from the same files, with no manual installer steps, so the build is repeatable. This is the Linux counterpart of the templates and Sysprep covered in lecture 7.

Also prepared:
- An SSH key pair for administering the nodes. Nodes accept only this key; password logins are switched off.
- `infra/hyperv/02-create-node.ps1`, which creates a node: 4 virtual CPUs, 8 GB fixed memory, 60 GB disk, Secure Boot on, fixed address.

## 2026-11-23 — Three virtual machines created

After signing out and in, the everyday Windows account could manage Hyper-V (the group membership fix worked). The node script was run once per machine and each worked first time.

| Node | Address | CPUs | Memory | Disk | System |
|---|---|---|---|---|---|
| k3s-1 | 10.50.0.11 | 4 | 8 GB | 58 GB usable | Ubuntu 24.04.5 LTS |
| k3s-2 | 10.50.0.12 | 4 | 8 GB | 58 GB usable | Ubuntu 24.04.5 LTS |
| k3s-3 | 10.50.0.13 | 4 | 8 GB | 58 GB usable | Ubuntu 24.04.5 LTS |

Each machine took under a minute to boot and about two more to finish configuring itself.

Checks run on every node, by logging in over SSH:
- First-boot configuration finished with no errors.
- Correct name and fixed address.
- Disk grew from the image's 3.5 GB to the full size.
- Reaches the internet through the PC (an HTTPS request returned success) and resolves names.
- Reaches the other nodes and the PC.
- Secure Boot is on (checked on k3s-1).
- Password login is off; only the project's SSH key is accepted.

Host after all three were running: about 21 GB of memory still free, 856 GB of disk free.

## 2026-11-23 — Kubernetes cluster formed

k3s version v1.37.2+k3s1 (the current stable release, pinned in the script) was installed on all three machines by `infra/k3s/01-install-cluster.ps1`. It worked first time.

| Node | Role | Status |
|---|---|---|
| k3s-1 | control plane + database (etcd) | Ready |
| k3s-2 | control plane + database (etcd) | Ready |
| k3s-3 | control plane + database (etcd) | Ready |

How this differs from the lab: the lab cluster had one master and two workers, so losing the master stopped the cluster being managed. Here all three nodes run the control plane and hold a copy of the cluster's database. Any one can be lost and the other two still form a majority (quorum, lecture 4).

Choices made during the install:
- The nodes prove they belong to the cluster with a shared secret. It is generated on the PC, kept outside the project folder, and written on each node to a file only the system administrator account can read.
- k3s's built-in basic load balancer is switched off, because a fuller one (MetalLB) is installed in the next stage.
- The cluster's security certificate already includes a spare address (10.50.0.10), reserved for a single shared entry point to all three control-plane nodes.

Test run afterwards:
- Three copies of a small web server were started. Kubernetes placed one on each node without being told to.
- The web server answered through every node's address (HTTP 200 from all three).
- The test was then removed.

Included with k3s and running: Traefik (routes web traffic into the cluster), CoreDNS (internal names), metrics-server (measures CPU and memory, needed for automatic scaling), and a simple storage provisioner.

## 2026-11-23 — Load balancer (MetalLB 0.16.2)

Installed by `infra/platform/01-metallb.ps1`.

Why it is needed: lecture 10 notes that a Kubernetes "LoadBalancer" service works in the cloud but not in the lab, because nothing on your own hardware hands out the address. MetalLB does that job. It was given the range `10.50.0.200` to `10.50.0.220`.

Result:
- The cluster's web entry point (Traefik) had been waiting for an address and immediately received `10.50.0.200`.
- A request to that address from the PC reached Traefik over both HTTP and HTTPS. It answered "404 not found", which is the correct answer at this stage: the entry point is reachable and no website has been published behind it yet.

One node answers for the address at a time; if that node is lost, another takes over. That hand-over is part of the planned failover test.

Screenshot of the three VMs and the cluster's node list: `report-pack/screenshots/01-three-vms-and-cluster-nodes.webp`.

## 2026-11-23 — Encryption certificates (cert-manager v1.21.3)

Installed by `infra/platform/02-cert-manager.ps1`.

Websites need a certificate to be served over HTTPS. Public certificate authorities will not issue one for a private name such as `grafana.eam.test`, so the cluster runs its own private certificate authority. Any site in the cluster can now ask for a certificate and gets one automatically, renewed automatically. A real deployment at SHU would use the university's certificate authority or a public one.

## 2026-11-23 — Storage that survives a node failing (Longhorn 1.13.0)

Installed by `infra/platform/03-longhorn.ps1`.

Normally a container's data sits on the disk of whichever node it runs on, and is lost with that node. Longhorn keeps three copies of every volume, one on each node, and keeps them in step. This is the container-era version of the shared storage in lecture 3: the lab used one TrueNAS box, which is itself a single point of failure; here the storage is spread across the nodes.

A fault occurred during this install and was fixed (a tooling problem, not a Longhorn one). See `notes/evidence/2026-11-23.md`, 16:24.

## 2026-11-23 — Monitoring (kube-prometheus-stack 93.9.0)

Installed by `infra/platform/04-monitoring.ps1`: Prometheus collects measurements from every node and service, Grafana shows them as dashboards, Alertmanager handles alerts. Their data sits on the replicated storage. Grafana is published at `https://grafana.eam.test` with a certificate issued automatically by the private certificate authority. This is the counterpart of the performance monitoring and alarms in lecture 7.

## 2026-11-23 — Platform tests

`infra/tests/` holds seven test scripts. The main one, `Test-Platform.ps1`, publishes a throwaway website that keeps its page on replicated storage, fetches it over HTTPS from the PC with the certificate checked, then removes it.

Its first run failed two of six checks, for an instructive reason: Windows asks whether a certificate has been revoked, and a private certificate authority publishes no revocation list. The test was adjusted to skip only that lookup. Detail: `notes/evidence/2026-11-23.md`, 16:29.

## 2026-11-23 — Independent review, and what it found

The finished platform was then checked by a separate review (read-only) and a separate round of testing, each done without looking at our own assessment of the build. They found real problems:

| Problem | Why it mattered | Outcome |
|---|---|---|
| The dashboards could be opened over unencrypted HTTP | A password could have crossed the network unprotected | Fixed: unencrypted requests are now redirected to HTTPS |
| The entry point and the internal name lookup each ran on one node only | Losing that one node would have taken everything down, despite three nodes | Fixed: three copies of each, one per node |
| Passwords and keys stored by the cluster were not encrypted on disk | Against the project's own security rule | Fixed, applied by the rebuild below |
| Storage requested without naming a type landed on a single node | Data would not survive that node failing | Fixed, applied by the rebuild below |
| Rebuilding the first node would have started a second, separate cluster | A recovery step that would have made things worse | Fixed in the scripts |
| Scripts did not notice some failed steps | A failure could surface minutes later with a vague message | Fixed |
| The build could not be repeated from the project files alone | Two preparation steps had been done by hand | Fixed: now a script |
| Monitoring data was using most of the storage | Little room left for the chatbot's data | Fixed, applied by the rebuild below |

After the fixes, six test scripts ran with 32 checks and no failures.

One problem is still open: the first name lookup in a newly created area of the cluster sometimes timed out. Its cause was not found, and it has not recurred since the name lookup service was given three copies.

The full list, including suggestions that were deliberately not followed and why, is in `notes/decisions.md` (D-010). This section is useful for the report twice over: as troubleshooting evidence, and as an example of work checked independently before being accepted.

## 2026-11-23 — The whole platform rebuilt from scratch in 15 minutes 30 seconds

To apply the last three fixes cleanly, and to prove the build is repeatable, the three virtual machines were deleted and everything was built again by one script, `infra/Build-All.ps1`. The ten build steps below ran unattended. The tests are not included in the time: the script stopped during the second test because of a fault in the script (not in the platform), so the remaining tests were run separately straight afterwards. State it that way in the report; a single clean pass of build plus tests had not been done at that point (done since: 08 sections 14 and 26).

| Step | Seconds |
|---|---|
| Prepare the operating system image and login key | 1 |
| Create three virtual machines | 50 |
| Form the Kubernetes cluster | 164 |
| Load balancer | 229 |
| Certificates | 40 |
| Replicated storage | 114 |
| Monitoring | 281 |
| Entry point and name lookup on all three nodes | 51 |
| **Total** | **930 (15 min 30 s)** |

Confirmed afterwards on the new cluster:
- Passwords and keys held by the cluster are encrypted on disk, on all three nodes.
- The default storage is the three-copy kind; the single-node kind no longer exists.
- Monitoring uses 8 GB per copy, down from 20 GB.
- All seven test scripts pass: 43 checks, no failures.

Two more faults came out of the rebuild, both in the build scripts and both fixed (`notes/evidence/2026-11-23.md`, 17:09 and 17:26). One of them could only ever have been found by rebuilding: the cluster script would have refused to connect to brand-new machines.

Why this matters for the report: a platform that exists only as a set of manual steps cannot be recovered quickly or reproduced at SHU. One that rebuilds from files in a quarter of an hour can. It is also a measured recovery time for losing the entire on-site cluster.

## 2026-11-23 — Second independent review

The rebuilt platform was put through a second review and a second round of testing. These confirmed the earlier fixes by observation (for example, by reading the cluster's database on each node and seeing the stored secrets were encrypted) and found more:

| Problem | Outcome |
|---|---|
| The earlier fix for "a second cluster could be started" was incomplete | Fixed properly: a cluster is only ever started on an explicit instruction, and never if any node already holds one |
| The written steps for replacing a lost node would not have worked | A script now does it in the right order. **Not yet tried for real.** |
| The entry point's "one copy per node" was down to luck | A rule now enforces it. The first attempt at the rule did not work during an update; the second did. |
| An unused network service was listening on every node | Switched off, and checked closed |
| A storage volume too large to place looked healthy to Kubernetes | Storage health figures now reach the monitoring system |
| Switching those figures on failed its own test: monitoring was blocked from reading them | One narrow network rule added; test passes |
| Machines were treated as ready before their first-boot setup had finished | The build now waits for it |

Result: eight test scripts, 56 checks, no failures.

One fault from the first round was explained. What looked like a slow name lookup is something else: the very first connection to a service created a moment ago can hang, because the cluster's routing rules for it arrive a second or two later. It does not affect a service that has been running for more than a few seconds. The chatbot's services will be written with short connection timeouts and retries, which is good practice anyway.

Point for the report: the reviews found faults in our fixes, not only in the original work. One review pass would not have been enough.

## 2026-11-23 — A node lost and replaced, for real

One node's power was cut while two sites were being requested every second, and the node was then replaced with a new machine. The service was disturbed for under a minute, with a longest gap of about 12 seconds without an answer, and then ran normally on two nodes. The figures and method are in `08-test-results.md`.

The exercise also exposed four faults, all fixed: storage silently stayed one copy short after the replacement; the first fix for that was refused by the storage system; the new node ended up running none of the key services; and one test raised a false alarm. This is the strongest troubleshooting evidence in the project so far, because nothing looked wrong until it was tested.

Screenshots: `screenshots/2026-11-23-node-loss-1-before.jpg`, `-2-k3s-3-off.jpg`, `-3-k3s-3-replaced.jpg` (in the last one, k3s-3 has been running 30 minutes while the others show over two hours).

## 2026-11-23 — The chatbot's database (PostgreSQL 18.7, three copies)

Installed by `infra/platform/06-database.ps1`. Design reasons are in `05-architecture.md`.

- One copy on each node. One is the primary and takes all changes; the other two follow it.
- A change is only confirmed once a follower also has it, so losing the primary cannot lose something a student was told had been saved.
- Search by meaning (the pgvector add-on) is built in, so the help-page passages live in the same database as the tickets.
- The database's password is generated inside the cluster and never written to a file.

Measured: with a stand-in for the chat service writing once a second, the primary was killed without warning. Writes were interrupted for 5.1 seconds (2 of 34 failed), a follower took over, and every write that had been confirmed was still there afterwards. The same 5.1 seconds was seen on three runs.

How far that measurement goes: it was the primary's program that was killed, not its whole node. Losing the node would take longer, because the cluster first has to notice the node is gone.

**What independent review found, and what was done the same evening**

| Found | Outcome |
|---|---|
| The database accepted unencrypted connections | Fixed: it now refuses them. Tested by trying one. |
| Any program in the cluster could try to connect | Fixed: only programs carrying a specific label, in the chatbot's own area, can reach it. Tested with two programs that should be refused and one that should not. |
| The data was not encrypted on disk | Fixed: the database's storage is now encrypted. The PC's own drive is not encrypted, so this matters. |
| The takeover measurement was taken the easy way | Re-measured as an application sees it, with the primary killed outright: writes were interrupted for 5.1 seconds and nothing that had been confirmed was lost. |

Because the database was still empty, it was deleted and recreated with the new settings instead of being altered.

**Still not in place:** there is no backup of the database. Three copies protect against a failed node, not against a mistaken deletion or the loss of the PC. This is the job planned for AWS.

Tests: 28 checks across two scripts, all passing.

This is the lecture 4 answer for a web application with a database: load-balance the web tier, and give the database its own takeover mechanism.

## 2026-11-25 — A Proxmox cluster put underneath (two layers of virtual machines)

Everything above this line was built with the Kubernetes nodes as Hyper-V virtual machines. On 2026-11-25 that changed, after the tutor's advice (decisions D-029, D-031, D-032). The picture and the reasons are in `05-architecture.md`, "Where it runs"; the choices in `04-alternatives.md` section 3; the results in `08-test-results.md` section 14.

What was installed, in order, all by scripts in `infra/proxmox/`:

| Step | What | Version or size | Time |
|---|---|---|---|
| Trial | One Proxmox machine beside the old cluster, to answer four go or no-go questions | Proxmox VE 9.2-1 (open source, AGPL v3); installer checked against its published SHA-256 | about 15 minutes |
| Storage machine | `storage-1`: Ubuntu, 2 processors, 2 GB, with a 250 GB disk offered over iSCSI to the three nodes only | Ubuntu 24.04, `targetcli` | about 3 minutes |
| Installer discs | One disc per node that installs with nobody at the keyboard | Proxmox's own disc tool, run in a Debian 13 container | about 2 minutes |
| Three Proxmox nodes | `pve-1` to `pve-3`: Hyper-V machines, 6 processors, 11 GB, virtualisation passed through | pve-manager 9.2.2, kernel 7.0.2-6-pve | 156 s each, three at once |
| Cluster and shared storage | Cluster `eam`, three nodes; the shared disk divided with LVM | | a few minutes, including two reruns after timing faults |
| Kubernetes machines | `k3s-1` to `k3s-3` as machines 101 to 103 inside Proxmox: 4 processors, 5 GB, 60 GB disk on the shared storage | Same Ubuntu image, names and addresses as before | about 4 minutes |
| High availability | Each machine is restarted on another node if its own fails, and returns home afterwards | | 7 s |
| Kubernetes and the platform | The same scripts as on 2026-11-23, unchanged apart from one ordering fault they exposed | k3s v1.37.2, and the versions listed above | 109 s, then 15 min 21 s with all tests |
| Help pages | Reloaded into the new database | 166 pages, 402 passages | 150 s |
| Chat service | Three copies in the cluster at `https://chat.eam.test`, plus a daily job that deletes tickets over 90 days old | Python 3.11.18 image, built on the storage machine with podman 4.9.3 | not timed |

Times marked "about" were not measured by a script; the others are from script output.

What happened to the old machines: the three Hyper-V Kubernetes machines were switched off and kept on the PC's disk as a fallback. Monitoring history and the test tickets in the old database were not carried over.

The cluster now takes about 35 GB of the PC's 62 GB. Two scripts shut it all down and start it again in the right order (148 s and 416 s).

## 2026-11-29 — Operator in two copies, off-site backup, database logins, the chatbot redesigned, a new library, replies as they are written

Six pieces of work in one day, and two more that night. Each has its decision in `notes/decisions.md`, its faults in `07-troubleshooting.md` and its results in `08-test-results.md`.

| What | How it was put in | Decision | Results |
|---|---|---|---|
| The database operator runs as two copies on different machines | `infra/platform/06-database.ps1` with `database/operator-values.yaml` | D-034 | Section 16 |
| A nightly encrypted copy of the database goes to an Amazon S3 bucket in Stockholm, and a restore from it was proved | `infra/platform/08-backup.ps1`; check: `infra/tests/Test-BackupRestore.ps1` | D-035 | Section 17 |
| Each program has its own database login with only the rights it needs | `infra/platform/06-database.ps1`, `chat/grants.sql`; staff commands through `chat/Invoke-TicketTool.ps1` | D-036 | Section 18 |
| The chatbot holds a conversation, may use the model's own knowledge, labels every reply and offers staff by a Yes / No choice | `services/chat`, deployed by `infra/platform/07-chat-service.ps1` | D-037 | Section 19 |
| A new help library: 39 pages (859 passages) from the National Cyber Security Centre, Microsoft and NIST, each under a licence that allows reuse | `python -m chat.loader library` | D-038 | Section 19 |
| Replies appear on the page as they are written, with the safety check kept in front | `services/chat`, image `localhost/eam/chat:0ea5b02cfc56` | D-039 | Section 20 |
| The whole system can be deleted and rebuilt with its data: a script that removes every machine, and a build option that loads the database from the Amazon bucket (night of 2026-11-29) | `infra/proxmox/99-remove-everything.ps1`; `infra/Build-All.ps1 -RestoreDatabase` (uses `infra/platform/09-restore-database.ps1`) | D-041 | Section 24 |
| A power-cut exercise for the storage machine (night of 2026-11-29) | `infra/proxmox/tests/Invoke-StorageLoss.ps1` | none | Section 23 |

Also on this day: the nightly ticket clean-up retries for about ten minutes instead of one.

## 2026-11-30 and 2026-12-01 — Checking and finishing the rebuild work

| What | How it was put in | Decision | Results |
|---|---|---|---|
| The restore asks which backup when the bucket holds more than one cluster's | `infra/platform/09-restore-database.ps1 -BackupUrl`, `infra/Build-All.ps1 -RestoreBackupUrl` | D-041 (changed after review) | Section 26; fault 46 |
| The start script waits for real answers before saying the cluster is up | `infra/proxmox/Start-Cluster.ps1` | none | Section 26; faults 45 and 48 |
| Five sets of checks on the rebuild scripts that can be run again | `infra/tests/Test-RestoreDatabaseLogic.ps1`, `Test-RestoreJobSql.ps1`, `Test-BuildAllSteps.ps1`; `infra/proxmox/tests/Test-StartClusterLogic.ps1`, `Test-StorageLossHealthyRule.ps1` | none | Section 26 |
| The database's own copies may sign in to rejoin after a takeover (a hardening step had locked them out) | `infra/platform/chat/grants.sql`; checks in `infra/tests/Test-Database.ps1` and `Test-DatabaseClient.ps1 -IncludeFailover` | D-036 (corrected) | Section 26; fault 49 |
| A third set of unseen test conversations | `services/chat/evals/conversations/measure-3.json` | none | Section 25 |
| Three scripts written for the old Hyper-V machines removed | deleted | none | none |

## Not done yet

- A single shared address for managing the cluster (kubectl currently talks to one node).
- A video of a power-cut exercise.
- A script to replace a single lost Kubernetes machine under Proxmox. The three from 2026-11-23, written for the old Hyper-V machines, were removed on 2026-12-01 because running them would have done harm. Proxmox restarts a machine whose node fails; a destroyed disk means the full rebuild.
