# Fault tolerance, high availability and load balancing: which layer provides each

Written 2026-11-26 in answer to the tutor's second reply. Facts and evidence for the report writers, not report text.

## Why this page exists

The tutor wrote (shared 2026-11-26):

> "You would need to clearly define in your work how Kubernetes & Hyper-V is providing FT, HA and LB. Remember the Kubernetes environment is dependant on the underpinning virtualised infrastructure of Hyper-V. Hyper-V on its own does not provide HA, FT and LB unless you incorporate clusters, etc using SCVMM or a similar set of tooling. This is why ProxMox would be more appropriate to use."

Two things follow for the report:

1. It must say, concept by concept and layer by layer, what provides FT, HA and LB. This page is that.
2. His point is about dependency: a layer cannot be more reliable than what it stands on. So the report must also say what our lowest layer is and what it does not give us.

## The layers, bottom to top

| # | Layer | What it is here | Clustered? |
|---|---|---|---|
| 1 | The PC | One physical computer | No. One machine |
| 2 | Hyper-V | Runs four virtual machines: three Proxmox nodes and one storage machine | No. A single host, no cluster |
| 3 | Proxmox VE | Three nodes in one cluster (`eam`), sharing one disk over the network | Yes |
| 4 | Kubernetes | Three nodes (one virtual machine on each Proxmox node) | Yes |
| 5 | The application | Three copies of the chat service, three copies of the database | Yes |

**Say this plainly:** layers 1 and 2 provide no FT, HA or LB. Hyper-V is used only as the thing that lets one PC pretend to be three servers and a storage box. The tutor's statement about Hyper-V is true of our build as well. Everything below is provided by layers 3 to 5, and all of it stops if the PC stops. That happened once for real (`08-test-results.md` section 12).

## High availability (HA): a failed part is replaced automatically, with a short interruption

| Layer | What provides it | What was measured | Evidence |
|---|---|---|---|
| Proxmox | The cluster's HA manager. The surviving two nodes agree the third is gone, make sure it is really off, and restart its virtual machine on one of them. Possible because the machine's disk is on shared storage, not on the failed node | Power cut to a node, five times: the Kubernetes machine was running again elsewhere after 163, 159, 223, 217 and 172 s | 08 sections 14, 15, 16 |
| Kubernetes | Three control nodes that vote, so the cluster keeps working with one missing. Failed copies of a program are restarted, and visitors are sent only to working copies | A site with a copy on every node lost 9 to 22 of several hundred once-a-second requests during a node's power cut; longest gap 8 to 20 s | 08 sections 14, 15, 16 |
| Application: database | Three copies; one is the main copy and another is promoted if it fails | Graceful removal of the main copy: no ticket lost. **But see the gap below** | 08 sections 15, 16 |
| Application: chat service | Three copies, one per node, and a rule that at least two stay up during maintenance | One copy deleted: 0 of 23 requests failed | 08 section 15 |

**A gap found by testing, and what was done (2026-11-25 and 2026-11-29):** when the node that died held both the database's main copy and the single program that promotes a new one (the operator), the chatbot answered nothing for 3 minutes 44 seconds. HA of the database depended on a part that was not itself highly available. The operator now runs as two copies on different nodes. Retested in the same worst case in independent testing: 113 seconds without an answer. So a node loss still interrupts the chatbot for up to about two minutes; that is HA with a measured interruption, not FT (`08-test-results.md` section 16).

## Load balancing (LB): work is spread across several copies

| Layer | What provides it | What was measured | Evidence |
|---|---|---|---|
| Kubernetes, at the entry | One shared address (MetalLB) in front of three copies of the entry point (Traefik), which pass each request to one of three copies of the chat service | Requests are served from all three nodes; a flood of 600 requests was partly turned away (427 refused, 173 served) | 08 sections 1, 15 |
| Kubernetes, placing programs | The scheduler spreads copies across nodes | Three chat copies on three nodes | 08 section 15 |
| Proxmox | When a machine has to be restarted, Proxmox chooses the node with the most free memory and processor. A running machine can be moved between nodes without stopping it | A machine was moved home while running, several times (50 to 155 s) | 08 sections 14, 16 |

Limits to state:
- **Visitor load balancing is done by Kubernetes, not by Proxmox.** Proxmox balances where virtual machines run, which is a different thing. With one Kubernetes machine per Proxmox node there is nothing for it to rebalance, and its automatic rebalancing was not tested.
- The shared address is held by one Kubernetes node at a time, so all traffic enters through one node and is spread from there (`04-alternatives.md`, D).
- More copies of the chat service do not make answers faster. The one AI model on one graphics card is the limit: about 36 to 38 answers a minute however many students ask (08 section 16).

## Fault tolerance (FT): a failure causes no interruption at all

The lecture's meaning (glossary, L4): a second copy runs in step with the first, so nothing is lost and nobody notices.

- **In that strict sense, no layer here provides FT for a virtual machine.** A Proxmox node failing means its machine is restarted elsewhere, which takes about three minutes. That is HA, not FT. Proxmox VE has no built-in feature that runs a shadow copy of a machine in step. *This claim about Proxmox has not been checked against its documentation; check before it goes in the report.*
- **What we have in its place is redundancy above the virtual machine**, so that the loss of one machine is tolerated by the others while it is being restarted:

| What | How a fault is tolerated | Interruption measured |
|---|---|---|
| Cluster control (Kubernetes) | Three voting copies; any one can be lost | Not measured separately; the cluster kept answering commands during every power cut |
| Stored data (Longhorn) | Every volume kept as three copies on three nodes | Volumes stayed usable with one copy missing, and rebuilt themselves in 1.5 to 2 minutes |
| Database | Three copies kept in step | No ticket lost when the main copy was removed gracefully; 113 s without answers in the worst case above (3 min 44 s before the fix) |
| Web tier | Three copies behind the load balancer | Longest gap 8 to 20 s when a node lost power |

- So the honest wording is: **the system tolerates the loss of any one Proxmox node, Kubernetes node or program copy, with interruptions of seconds for the web tier and up to minutes for the database; it is not fault tolerant in the zero-interruption sense, and it does not tolerate the loss of the storage machine or of the PC.**

## What a single failure does, in one table

| What fails | Result | Tested? |
|---|---|---|
| One copy of the chat service | No visible effect | Yes |
| One Kubernetes node or Proxmox node | Web tier: seconds. Chatbot: one question lost at best, about two minutes without answers at worst (113 s measured; nearly four minutes before a fix) | Yes, seven power cuts |
| The storage machine | All three Kubernetes machines lose their disks. Everything stops | Yes, on 2026-11-29 and 2026-12-01: an interruption of 52 or 72 seconds healed by itself; after three minutes everything stopped and needed a person (08 sections 23 and 26) |
| The PC, or Hyper-V | Everything stops | Yes, by accident: about ten minutes to return |
| The AI model on the PC | The chatbot says it is unavailable; the page and tickets still work | Yes |

## What a production version would need to close these gaps

- More than one physical server, so layers 1 and 2 stop being a single point of failure. With real servers Proxmox would run directly on the hardware and Hyper-V would not be needed at all.
- Storage with no single machine in it (Ceph, or an array with two controllers).
- A faster decision that a node has gone, which is most of the two minutes the chatbot still loses.
- More than one graphics card, or more than one model server, behind a load balancer.

## Where this stands with the tutor

He says Proxmox is more appropriate, and that is what was built. Whether a Proxmox cluster on a student's own PC is acceptable was asked and has not been answered (`03-requirements-and-risks.md`, P2).

Sources: tutor's messages in `notes/evidence/assets/` (`tutor-*.png`, `2026-11-26-tutor-reply-ft-ha-lb.webp`); decisions D-029, D-031, D-032, D-033; `05-architecture.md`; `08-test-results.md`; `09-limitations-and-future.md`.
