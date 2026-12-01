# Glossary

Plain explanations of the terms used in this project. The lecture that covers each is in brackets.

## Virtualisation

- **Virtual machine (VM)** — a complete computer that exists as software inside a physical computer. One physical machine can run many. (L2)
- **Hypervisor** — the software that creates and runs virtual machines. **Type 1** runs directly on the hardware; **type 2** runs as a program on top of an ordinary operating system. (L2)
- **Hyper-V, VMware, Proxmox** — three hypervisor products. The labs used VMware Workstation and Proxmox; Hyper-V is Microsoft's and is built into Windows 11 Pro. (L2)
- **Virtual switch** — a network switch that exists as software and connects virtual machines to each other. (L3)
- **Shared storage** — disk space several machines can reach over the network, so a workload can move between them. (L3)
- **Thin provisioning** — giving a VM a disk that only takes up real space as it fills. (L3)

## Staying available

- **Cluster** — a group of machines working together as one system. Each member is a **node**. (L4)
- **Load balancing** — spreading incoming requests across several copies of a service. It shares the work; by itself it does not protect against failure. (L4)
- **High availability (HA)** — when something fails, it is restarted automatically somewhere else. There is a short interruption. (L4)
- **Fault tolerance** — a second copy runs in step with the first, so a failure causes no interruption. More expensive. (L4)
- **Failover** — the act of switching to another machine or site after a failure.
- **Quorum** — the rule that a majority of nodes must agree before the cluster acts, so that a cluster split in two does not have both halves making conflicting changes ("split-brain"). This is why clusters usually have three or more nodes. (L4)
- **Single point of failure** — one component whose failure brings down everything.
- **Scalability** — the ability to handle more demand by adding capacity. **Elasticity** is doing that up and down automatically. (L1, L4)
- **Disaster recovery (DR)** — getting the service back after losing an entire site.

## Containers

- **Container** — a package holding one application and everything it needs to run. Lighter than a VM because containers share the host's operating system. (L9)
- **Image** — the template a container is started from. (L9)
- **Docker** — the best-known tool for building and running containers. (L9)
- **Kubernetes** — software that runs containers across a cluster. You declare what should be running; it keeps reality matching that, restarting or moving containers when something fails. (L10)
- **Pod** — the smallest unit Kubernetes runs: one or a few containers together. (L10)
- **Replica** — one of several identical copies of a pod. (L10)
- **Deployment** — the instruction "keep N replicas of this running". (L10)
- **Service** — a stable address for reaching a set of pods, even as individual pods come and go. (L10)
- **Control plane** — the part of Kubernetes that makes decisions; the worker nodes run the actual applications. (L10)
- **YAML** — the text format Kubernetes instructions are written in. (L10)

## Cloud

- **Cloud** — computing resources rented from a provider over the internet and paid for by use.
- **AWS** — Amazon Web Services, the cloud provider we were directed to use.
- **Hybrid** — a system that runs partly on your own hardware ("on-premises") and partly in the cloud. (L7)

## The chatbot

- **Language model (LLM)** — the AI that reads text and writes a reply.
- **Self-hosted model** — a language model running on our own hardware, as opposed to one reached over the internet from a provider.
- **GPU** — graphics card. Language models run far faster on one.
- **Retrieval-augmented generation (RAG)** — look up relevant passages first, then have the model answer from those passages. Keeps answers tied to real sources.
- **Knowledge base (the help library)** — the collection of help pages the chatbot can search: 39 pages from three public sources that allow reuse. Not SHU's own pages, whose terms forbid copying.
- **Basis label** — the line under each answer saying where it came from: the help library, the model's general knowledge, or both.
- **Second reading** — a separate request to the AI model that reads a finished reply and reports what it was based on and whether staff are needed. The model that wrote the reply is not asked to label itself.
- **Open licence** — terms under which a publisher lets others reuse its material. The library uses the Open Government Licence (UK public bodies), Creative Commons Attribution (reuse with credit), and US public information.
- **Vector database** — the kind of search index that finds passages by meaning, not only matching words.
- **Hallucination** — a language model stating something false with confidence. Retrieval, showing sources, labelling what is unsourced and offering a person are the defences. None removes it.

## The products in our build

Names you will see in the other files. Each is free, open-source software unless it says otherwise.

- **k3s** — a compact version of Kubernetes. Ours runs with all three nodes as control-plane nodes, so no single one is essential.
- **MetalLB** — gives the cluster one shared network address that users connect to, and moves that address to another node if the one holding it dies.
- **Traefik** — the cluster's front door (an "ingress" or **entry point**). It receives every request and passes it to a healthy copy of the right service. We run one copy on each node.
- **NodePort** — the simpler method used in the labs: each node opens a port and users connect to a particular node. If that node dies, they lose access.
- **Longhorn** — storage for the cluster. Every volume (a virtual disk) is kept as three copies on three nodes.
- **PostgreSQL** — the database. **pgvector** is an add-on that lets it search by meaning. **CloudNativePG** runs it as three copies and promotes a follower if the leader fails.
- **Ollama** — the program that runs the AI model on the PC's graphics card. **Qwen 3.5** is the model.
- **cert-manager** — issues the certificates that let traffic be encrypted.
- **Prometheus and Grafana** — monitoring: Prometheus collects measurements, Grafana shows them as dashboards.
- **FastAPI** — the framework the chatbot's web service is written with.
- **Playwright** — a tool that drives a real web browser automatically, to test the chat page the way a person would use it.
- **Git** — keeps every version of the project's files. A **commit** is one saved version.

## More terms from the build

- **HTTPS and TLS** — HTTPS is web traffic that is encrypted; TLS is the method that encrypts it. A **certificate** proves a site is who it says it is.
- **Live migration** — moving a running virtual machine from one host to another without stopping it. (L6)
- **Nested virtualisation** — running a hypervisor inside a virtual machine, so there are virtual machines inside virtual machines. The labs do this.
- **Stateless** — a service that remembers nothing between requests, so any copy can answer any request and copies can be added or removed freely.
- **Tool calling** — the model does not act by itself. It asks, in a fixed format, for one of a short list of actions, and ordinary program code checks the request before doing anything. Ours may ask for one more search, and, in a separate request, record what staff should be told.
- **Hand-over and ticket** — when the chatbot cannot fix a problem, it offers to pass it to IT staff (the hand-over). If the student accepts, a record is stored for staff (the ticket) and the student gets a **reference** to quote.
- **Unseen test set** — test questions written by someone who has not seen how the chatbot works, and not used to improve it. Once a set's failures have been used to fix things it is no longer a fair test.
- **Near miss** — our name, in the tests of the first design, for a question about a university system that the help pages did not cover but which sounded like a page they did have.
- **Prompt injection** — text in a message or a web page written to make a language model ignore its instructions. No complete defence is known.
- **WCAG** — the Web Content Accessibility Guidelines, the usual standard for whether a web page can be used by disabled people. "AA" is the level most organisations aim for.
- **Blue screen (stop error)** — Windows halting completely because of a fault it cannot recover from. Ours happened once, on 2026-11-24.
- **Independent review** — in this project: after each piece is built, we review it separately against the requirements and test it separately to try to break it, each time without looking at our own assessment of the build.

## Project terms

- **Proof of concept (PoC)** — a small working version built to show that an idea is workable, not a finished product.
- **Critical path** — the chain of tasks that determines the earliest finish date; a delay to any of them delays the whole project.
- **Gantt chart** — a timeline showing tasks, their durations and dependencies.
- **Belbin roles** — nine team roles (for example Co-ordinator, Implementer, Completer-Finisher) used to assess who suits what.
