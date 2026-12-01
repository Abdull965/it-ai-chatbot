# Project options (as considered on 2026-11-23)

Status: **settled on 2026-11-23 — the project is an AI chatbot (option A).** See `notes/decisions.md` D-002 and [07-chatbot-requirements.md](07-chatbot-requirements.md). The other options below are kept as the alternatives considered and as possible add-ons (F in particular).

## What any option has to satisfy

From the brief and rubric:
1. Useful to SHU, with a requirement that can be traced to a real SHU need.
2. Built on the module's subject matter: virtualisation, containers, orchestration, cloud.
3. Demonstrates resilience (LO2).
4. More complex than the labs and uses systems the labs did not.
5. Has credible alternatives to compare against (LO3).
6. Buildable and evidenced before 15 Dec 2026 on lab hardware and about $100 of cloud credit.
7. Divisible into 3–4 workstreams so each member has a visible contribution.

## Shared platform idea

Most options below sit on the same base, which is where the "beyond the lab" marks come from:
- Proxmox cluster (from the labs) with shared storage.
- Kubernetes with a highly available control plane rather than the lab's single master.
- An on-premises load balancer and ingress with TLS, because the lecture notes that LoadBalancer services do not work in the lab.
- Persistent storage for stateful workloads.
- Monitoring and alerting (Prometheus, Grafana).
- Infrastructure as code and GitOps so the build is repeatable.
- Failure tests: kill a node, measure recovery.
- Optional hybrid element in Azure: backup, DR or burst.

The application on top is what makes it "for SHU".

## Candidates

### A. Student support chatbot on Kubernetes
"Chatbot" is on the module's own example list. A retrieval-based assistant answering questions from public SHU information, deployed as containerised services.
- For: clear SHU use case, innovative, naturally multi-service (UI, API, vector store, model), strong presentation demo.
- Against: model hosting needs either cloud API spend or a GPU or patience with small CPU models; data protection and accuracy need careful treatment; the AI part can pull attention from the infrastructure the module assesses.
- Alternatives to evaluate: Azure AI services, Microsoft Copilot Studio, Rasa, a self-hosted open model.

### B. Resilient learning platform (Moodle or Nextcloud)
A stateful web application with database, made highly available.
- For: maps exactly onto L4's "web plus SQL" case; easy for a managerial audience to understand; resilience is measurable.
- Against: less novel; WordPress-style projects are common, so the infrastructure depth has to carry it.
- Alternatives: Blackboard (SHU's current VLE), SaaS hosting, VM-based HA versus containers.

### C. Security monitoring (SIEM)
Wazuh or the Elastic stack monitoring the lab AD domain, hypervisors and cluster. On the example list.
- For: strong fit if the group has security interests; clear organisational need; good dashboards for the presentation.
- Against: resource-hungry in nested virtualisation; value depends on generating realistic events.
- Alternatives: Microsoft Sentinel, Splunk, Security Onion.

### D. Virtual desktop or remote lab access
Browser-based access to lab desktops and applications (Apache Guacamole, or Azure Virtual Desktop). On the example list, and SHU already runs AppsAnywhere.
- For: direct student-facing need; ties to L2's VDI discussion; integrates with AD.
- Against: Windows licensing and RAM cost; performance in nested virtualisation.
- Alternatives: VMware Horizon, Citrix, Windows RDS, Azure Virtual Desktop.

### E. Self-service private cloud for teaching labs
A portal where staff request lab environments that are provisioned automatically on Proxmox through its API with Terraform and Ansible.
- For: uses the REST API and automation theme from L7; addresses the shared-lab-machine problem the brief itself describes.
- Against: more custom code; harder to explain to a non-technical audience.
- Alternatives: OpenStack, Azure DevTest Labs, VMware Aria.

### F. Hybrid disaster recovery
On-premises service replicated to Azure with tested failover and failback.
- For: resilience is the whole point; managerial audience understands RTO and RPO.
- Against: cloud credit limits; thinner as a standalone "application".
- Works best as an add-on to another option.

## Initial view

A platform-plus-application shape scores best against the rubric: the platform earns the implementation marks, the application earns the organisational-need marks. With about three weeks left, B is the safest application, A the most distinctive, and F is a strong add-on to either. The choice depends on the answers in [06-open-questions.md](06-open-questions.md), above all whether a proposal is already approved.
