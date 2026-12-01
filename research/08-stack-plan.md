# Stack and schedule — proposed

Status: proposed 2026-11-23. What was built, and where it differs, is in `notes/decisions.md` and `report-pack/05-architecture.md`. Versions are chosen at install time and recorded in the build log. Each row is a decision with alternatives, so it doubles as input for the report's "evaluation of alternatives".

## The system in one view

```
 Applicant-style user (browser)
            |
   [ Load balancer IP + ingress, TLS ]            <- inside the cluster
            |
   +--------+---------+-----------------+
   | Chat web UI      | Chat API        |  Ingestion job (scheduled)
   | (replicas)       | (replicas)      |
   +------------------+--------+--------+
                               |
                 Vector database (replicated storage)
                               |
   ------------- virtual network (Hyper-V switch) -------------
                               |
        Model server on the Windows host, using the RTX 5090

   Kubernetes cluster = 3 Ubuntu VMs on Hyper-V, all on one PC
   Off-site: AWS object storage for backups (standby site as a stretch)
```

## Choices

| Layer | Proposed | Alternatives to discuss in the report | Why this one |
|---|---|---|---|
| Hypervisor | Hyper-V (Windows 11 Pro) | VMware Workstation (lab), VirtualBox, Proxmox nested | Type 1, already licensed, taught in the module, scriptable with PowerShell |
| Guest OS | Ubuntu Server LTS | Debian, Rocky Linux | Same as the Kubernetes lab; wide documentation |
| VM layout | 3 VMs, each about 4 vCPU, 8 GB RAM, 60 GB disk | 1 control plane plus 2 workers (the lab layout); 5 nodes | Three is the minimum for quorum; about 24 GB of the 64 GB RAM, leaving headroom |
| Kubernetes | k3s with all three nodes as control-plane servers (built-in etcd) | kubeadm (used in the lab), MicroK8s, RKE2, Talos | Highly available control plane with far less setup; the lab's single master is a single point of failure |
| Virtual network | Hyper-V internal switch with NAT, static addresses | Default switch (addresses change), external bridged switch | Stable addresses, isolated from the home network |
| Load balancer | MetalLB | NodePort only (the lab), kube-vip, cloud load balancer | Gives real LoadBalancer addresses on-premises; L10 notes these do not work in the lab |
| Ingress and TLS | Traefik (ships with k3s) and cert-manager with a private certificate authority | Other ingress controllers, Gateway API, no TLS | Already included; encrypts traffic |
| Storage | Longhorn (volumes replicated across nodes) | k3s local storage (data dies with the node), NFS from one VM | Stateful data survives a node failure; the container-era version of L3's shared storage |
| Model server | Ollama on the Windows host with the GPU | GPU passed into a VM, vLLM, a cloud model API | Simplest reliable use of the GPU; keeps queries on our own hardware |
| Model | Chosen by testing two or three open models that fit in 32 GB | Larger or smaller models; cloud models | The comparison (speed against answer quality) is evidence in itself |
| Database and search index | **Changed 2026-11-23 (D-014):** PostgreSQL with pgvector, three instances under the CloudNativePG operator | Qdrant plus PostgreSQL, MongoDB, SQLite | Tickets and issue counts need a relational database anyway; one system to run, back up and secure. Built 2026-11-23. Holds passages, hand-over tickets and anonymous issue counts, not conversations (D-018, D-019). |
| Sign-in | **None (D-018, my decision 2026-11-23).** The conversation lives in the browser tab; the server stores no conversations. | Keycloak with stored, owner-protected conversations; SHU's Microsoft sign-in in front of the page | A one-time help service does not need to remember people; nothing kept means nothing to leak |
| Model | **Decided 2026-11-23 (D-013):** Qwen 3.5; 9b and 27b compared by measurement; bge-m3 for embeddings | — | My choice of family |
| Chatbot application | Small custom services: web UI, API, ingestion job | Open WebUI (ready-made), Rasa, Microsoft Copilot Studio, AWS chatbot services | Control over citing sources, refusing when unsure and ticket hand-off; a proper multi-service workload to make resilient |
| Autoscaling | Kubernetes Horizontal Pod Autoscaler on the web and API tiers | Fixed replica counts (the lab), event-driven scaling with KEDA | Added 2026-11-23 for the university-scale requirement; shows capacity following demand |
| Model gateway | One internal address in front of the model server(s), able to route to more than one backend | Chatbot calls the model server directly | Lets model capacity grow, or overflow to a cloud model, without changing the chatbot |
| Answer cache | Cache repeated questions (Redis) | No cache | IT questions repeat heavily; cuts GPU load. A "should", after the core works |
| Model concurrency | Ollama with parallel requests first; measure | vLLM (built for many simultaneous users, Linux only) | Simplest start; vLLM is the likely production recommendation if measurements show the limit |
| Monitoring | Prometheus, Grafana, Alertmanager | Cloud monitoring, Zabbix | Standard for Kubernetes; gives dashboards and alerts (the L7 alarm model) |
| Load testing | k6 | Locust, JMeter | Scriptable, light |
| Deployment method | Everything as files in Git, applied with Helm and kubectl | Manual clicks; Argo CD or Flux (stretch) | Repeatable, and the history is evidence |
| Cloud | AWS S3 for off-site backups of the index and configuration | No cloud; managed Kubernetes on AWS (too costly) | Answers the single-PC weakness for a few dollars |
| Cloud stretch | A standby copy of the chatbot on one small AWS instance | — | Only if the core is finished early |

Open points:
- Where container images are built and stored (a registry inside the cluster, or GitHub's registry).
- Whether to add sign-in. There is no Active Directory on the PC, so this is a "could".
- Which SHU IT help pages form the knowledge base, and whether SHU is content with them being copied for a PoC. Ask SHU IT staff; this doubles as the staff-contact evidence.

## Schedule (22 days from 2026-11-23)

| Dates | Stage | Done when |
|---|---|---|
| 23–25 Nov | Foundation: enable Hyper-V, install tools, create 3 VMs, form the cluster | `kubectl get nodes` shows three ready nodes |
| 26–29 Nov | Platform: load balancer, ingress and TLS, replicated storage, monitoring | A test web page is reachable over HTTPS and visible in Grafana |
| 30 Nov–4 Dec | Chatbot: model server, index, ingestion of IT help pages, API and UI, model comparison | A question about Wi-Fi gets a sourced answer in the browser |
| 5–7 Dec | Proof: failover, scaling, load and accuracy tests; AWS backup and restore | Results and recordings captured |
| 8 Dec | Walkthrough with the team; report pack complete | Teammates have everything for the report |
| 9–14 Dec | Buffer, fixes, slides support, final recordings | — |
| 15 Dec 15:00 | Submission | — |

Critical path: Hyper-V enabled → VMs → cluster → storage → chatbot → tests → report pack. Monitoring and AWS can slip without delaying the rest.

## Risks specific to this plan

- Windows is on an Insider preview build, where Hyper-V can misbehave. Fallback: VMware Workstation.
- Enabling Hyper-V needs administrator rights and a restart; the working session is not elevated.
- One person builds everything. Keep the scope to the "must" items first.
