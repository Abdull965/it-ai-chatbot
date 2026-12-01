# Lecture notes, condensed (L1–L10)

Purpose: the vocabulary and ideas the markers taught, so the design, report and Q&A answers use them. No L8 in the folder.

## L1 — Module overview
- Module themes: managing demand (elasticity, availability), growth (scalability), and change (deploying the same application across environments).
- IT projects fail often; the stated remedy is the right architecture plus appropriate processes.
- Virtualisation is the foundation for cloud and containers and leads to programmability, automation and software-defined networking.
- Example projects given: WordPress, SharePoint, mobile device management, security monitoring system, chatbot, VDI, virtualisation infrastructure, container orchestration, SDN management, or something relevant of the group's choice.
- Assessed: team building, teamwork, project planning, design, risk analysis, troubleshooting, critical reflection, implementation.
- Technical skills taught: virtualisation, Docker, Kubernetes, basic PowerShell and Linux, Microsoft AD, shared storage (TrueNAS), public cloud (AWS, Azure).

## L2 — Fundamentals of virtualisation
- Type 1 (bare metal) versus type 2 (hosted) hypervisors; nested virtualisation.
- Five kinds: server, desktop (VDI), application (SHU uses AppsAnywhere), storage, network.
- Benefits: cost, consolidation, provisioning speed, scalability, easier business continuity and DR.
- VDI pros: central management, thin clients, BYOD, security, fast patching. Cons: skilled staff, network dependence, latency, hardware cost, peripheral drivers.
- Network virtualisation terms: VLAN, VXLAN, NFV, VRF, SDN.

## L3 — Virtual storage and networking
- SAN is block storage presented as LUNs, managed by the server; NAS is file storage (SMB/CIFS, NFS) managed by the NAS.
- iSCSI: SCSI over TCP/IP, initiator (client) and target (server). Lab: TrueNAS target, Proxmox initiator.
- Thick versus thin provisioning; overcommitting storage until physical space runs out.
- Proxmox LVM: physical volumes, volume groups, logical volumes.
- vSwitch: software layer-2 switch, no STP, knows only its own VMs' MACs. Port groups, VMkernel ports.
- VLAN tagging modes: EST (physical switch tags, access link), VST (vSwitch tags, trunk), VGT (guest tags, trunk).
- NIC teaming for failover and load distribution.

## L4 — Load balancing, HA, fault tolerance
- Load balancing options: DNS round robin (no failure detection, caching problems), Windows NLB (detects node failure but not service failure, same-subnet limit, switch flooding), hardware load balancer (weights, response time, connection count), cloud load balancer.
- **Load balancing is not fault tolerance.**
- Cluster terms: node, cluster, resource, split-brain, quorum, partition, quorum resource.
- Proxmox HA: automatic restart on another node, quorum-based, needs at least 3 nodes. It is fast recovery, not continuous availability: in-flight transactions are lost and there is downtime while the VM boots.
- Five nines is 5.26 minutes of downtime a year.
- VMware Fault Tolerance (vLockstep): a secondary VM in lockstep on another host. Proxmox has no equivalent. FT doubles resources and does not protect against OS or application faults.
- Choosing: static web servers use load balancing; web plus SQL uses a load balancer for web and an application cluster for the database; single critical servers use FT or an application cluster.
- Availability layers: business continuity, application availability, infrastructure availability, performance and scalability.

## L5 — Resource management
- Four resources: CPU, RAM, disk, network.
- Reservations (guaranteed), limits (ceiling), shares (relative priority, only matter under contention).
- Right-sizing VMs; memory overcommitment through ballooning, transparent page sharing, compression, and hypervisor swapping as a last resort.
- Resource pools, for example production with 4,000 shares against development with 1,000.
- Multiple vCPUs can slow scheduling; avoid CPU affinity unless required.

## L6 — DRS and live migration
- Allocation is what is set; utilisation is what is used.
- vMotion and live migration move a running VM between hosts. Proxmox has a very brief pause. This is not HA by itself.
- Prerequisites: enough RAM, compatible CPUs, storage reachable from both hosts, same subnet.
- DRS (VMware) rebalances automatically; Proxmox and Hyper-V do not migrate in response to utilisation without extra tooling.
- Affinity and anti-affinity rules: keep chatty VMs together, keep redundant pairs such as domain controllers apart, pin licensed VMs to hosts.
- Distributed power management consolidates VMs and powers hosts down: "greener IT".
- SHU fact from the slides: DRS has moved VMs about 23,000 times since the cluster was built.

## L7 — Virtualisation in the enterprise
- SHU first virtualised mainly for power consumption; today the driver is flexibility and scalability.
- Templates, cloning problems (SID, hostname, MAC, IP, licence), Sysprep.
- Performance monitoring across the four resources, real-time and historical.
- Alarms: counter, threshold, time period, action.
- Hybrid operation: Azure with on-premises Hyper-V, replication and failover for DR.
- REST APIs for automating health checks, networking, backup and VM lifecycle.

## L9 — Docker
- Image versus container; daemon, client, registry (Docker Hub, Quay, cloud registries).
- Benefits: portability, density, fast start, standardisation. Drawbacks: shared kernel security, networking complexity, different backup and troubleshooting practice.
- Containers commonly run inside VMs.
- Networks: bridge, host, overlay, macvlan, none. Volumes for persistent data.
- GUIs: Portainer, Docker Desktop.
- Group question posed: which systems would you run as containers for SHU?

## L10 — Kubernetes
- Why: service discovery and load balancing, automated rollout, resource management, self-healing, storage orchestration, secrets.
- Control plane: kube-apiserver, etcd, scheduler, controller manager, cloud controller manager. Nodes: kubelet, container runtime, kube-proxy.
- Declarative objects in YAML; Kubernetes reconciles toward desired state, for example replica counts.
- Pods, Deployments, Services (ClusterIP, NodePort, LoadBalancer). **LoadBalancer services work in cloud, not in the lab VM setup** — fixing that on-premises (MetalLB or similar) is a visible "beyond the lab" step.
- Lab: three Ubuntu VMs on Proxmox (km, kn1, kn2), kubeadm, deployments, scaling, a NodePort service.
- Risks the lecture raises: blast radius, vulnerable images replicated at scale, API exposure, misconfiguration at scale, east-west movement, defaults left in place. Mitigations: RBAC, least privilege, network policies, segmentation.
- Isolation notes: resource requests and limits, liveness and readiness probes, PodDisruptionBudgets, topology spread and anti-affinity, ResourceQuotas, NetworkPolicies, namespace-scoped RBAC, separate clusters per environment.

## Project planning and team building lecture
See [02-marking-rubric.md](02-marking-rubric.md), "Team-process theory".
