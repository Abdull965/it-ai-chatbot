# Lab environment and available resources

## Actual build host: my PC (decided 2026-11-23)

The PoC will **not** run on the Cantor lab machines. It runs on my own PC. Checked on 2026-11-23, changing nothing:

| Item | Value |
|---|---|
| CPU | AMD Ryzen 9 9950X, 16 cores / 32 threads, virtualisation enabled in firmware |
| RAM | 64 GB (2 × 32 GB DDR5), about 40 GB free at time of check |
| GPU | NVIDIA GeForce RTX 5090, 32 GB VRAM (about 3.8 GB in use at idle), driver 621.24 |
| Storage | Three 1 TB NVMe SSDs. Free: C: 287 GB, D: 115 GB, E: 869 GB (this project is on E:) |
| OS | Windows 11 Pro, build 26300 (an Insider preview build) |
| Hypervisor | Windows reports a hypervisor running (likely Windows security features). The Hyper-V role is **not** enabled (no management service or cmdlets) and WSL is **not** installed (only the stub). Both are Windows features that need admin rights and a reboot to enable. |
| Board | Gigabyte X870 Gaming X WiFi7 |

Tooling present: Node.js, VS Code, winget, the `py` launcher (no real Python install behind the `python` alias).
Not installed: Git, Docker, kubectl, Helm, Ollama, Terraform, AWS CLI, VMware Workstation, VirtualBox.

What this changes:
- A self-hosted language model on the GPU is fast and comfortably within 32 GB of VRAM. The "model too slow" risk is gone.
- 64 GB RAM is enough for several Linux VMs forming a multi-node Kubernetes cluster alongside the model.
- Everything is on **one physical machine**, so node-failure tests show software resilience only. The host itself is a single point of failure; this must be stated in the critical evaluation and is the natural job for a cloud element.
- Windows 11 Pro includes Hyper-V, a type 1 hypervisor, so real VMs are available without extra licences.
- GPU passthrough into Hyper-V guest VMs is not straightforward on desktop Windows. Simplest reliable layout: model server on the host with the GPU, cluster in VMs, cluster calls the model over the virtual network.

The sections below describe the Cantor lab. They are now background: what the module taught and the baseline to exceed, not where we build.

Reconstructed from slide text. Diagrams were not viewed, so confirm against the real lab before relying on addresses.

## Cantor lab machine

- Physical PC with a key-switched hard drive (the group's drive key). Use the same machine all semester.
- Windows 10 host running VMware Workstation Pro (a type 2 hypervisor), with everything else nested inside.
- Three NICs: SHU (black, disabled), red (internal), green (to the lab ISP).
- VMnet0 "red": private internal network. VMnet2 "green": outside interface of the router.

## Lab topology (inside VMware Workstation)

- Internal network 192.168.7.0/24, domain `cantor.shu`.
- VyOS router: gateway at .254, NAT from internal to outside. Outside network 172.16.1.0/24.
- Windows AD domain controller (Server Core) at .253.
- TrueNAS at .252 (SMB, iSCSI target).
- Windows 11 management client at .10.
- Hypervisor hosts at .248 and .249, cluster address .250, "broker1" at .246. L1 labels these Hyper-V; later lectures describe three Proxmox nodes (proxmox1–3) with HA and live migration.
- Kubernetes lab: three Ubuntu VMs on Proxmox — `km` (control plane), `kn1`, `kn2`.

## What the labs already cover (the baseline to exceed)

- Hypervisor install, domain controller, RSAT.
- DHCP, DNS, TrueNAS shared storage over iSCSI.
- Failover clustering, HA, replication, live migration.
- Resource management: reservations, limits, shares, resource pools.
- Alarms and a self-inflicted HA test loop.
- Docker on a VM and in Azure.
- kubeadm cluster, deployments, scaling, NodePort.

## Cloud

- Azure for Students: $50 credit, registered with the SHU email.
- AWS (class invitation): $50 credit.
- **Update from me, 2026-11-23:** Azure was unavailable for a period and the cohort was told to switch to AWS. Treat AWS as the sanctioned cloud. Not yet known: whether the AWS access is an AWS Academy Learner Lab (restricted services, timed sessions) or plain account credit.
- Cost note: a managed Kubernetes control plane on AWS (EKS) bills about $0.10 an hour, roughly $73 a month, before any nodes. That exceeds a $50 credit, so plan on EC2 instances and S3 rather than EKS.
- Warning from the slides: shut services down when not in use; they keep billing after logout.

## Constraints to plan around

- Lab machines are shared across tutorial groups. Dedicated access only in the group's own timetabled session.
- Nested virtualisation three levels deep (Workstation, Proxmox, VMs, then containers) limits RAM and performance.
- Hyper-V work needs a bench agreed with the module leader.
- Licences: Microsoft evaluation (90 days), Azure for Students, open source, or trials of 60 days or more.

## Unknown (ask the team)

- RAM, CPU and disk of the lab machine.
- Whether the group has other hardware: personal PCs, a home server, spare machines.
- How much Azure and AWS credit is left.
