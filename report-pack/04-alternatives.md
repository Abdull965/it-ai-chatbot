# Alternatives considered

**Written 2026-11-24.** For the "evaluation of alternatives" part of the requirements criterion, and for the module's third learning outcome (LO3: critically evaluate, apply and justify suitable tools, techniques and platforms). The rubric lists "no investigation of alternatives" as a reason to fail.

For each major choice this gives: what was chosen, what else was on the table, why, and what evidence from our own build supports it. The full records, with dates and who decided, are in `notes/decisions.md` under the numbers given (D-003 and so on).

## Read this before you cite anything

**This file contains no checked references.** The reasons below are ours, and the evidence is from our own build. The brief wants every decision backed by a reference, so for each choice you use in the report you need to find a real source and read enough of it to confirm it says what you claim. Section 4 lists what to look for. Do not cite a source you have not opened, and do not copy a reference without checking that the page exists.

**Three kinds of status are used, and they must not be mixed up in the report:**
- **Built:** exists, was tested, results are in `08-test-results.md`.
- **Compared by measurement:** two options were both tried and measured.
- **Reasoned only:** the alternative was considered on paper and not tried. Most rows are this. Say "we considered", not "we evaluated".

Terms in *italics* are in the glossary (`02-glossary.md`).

---

## 1. The big choices

### A. Where to build it (D-003)

| Option | For | Against |
|---|---|---|
| **A team member's own PC (chosen)** | A fast graphics card for the AI model, 64 GB of memory, available at any hour | One machine, so one point of failure; not the environment the module provides |
| The university lab machines | The module's own Proxmox environment; several machines | Shared, with access only in timetabled sessions; no graphics card for the model |
| Cloud only (AWS) | No single machine; scales | Cost; graphics-card servers are expensive; no account at the time |

- **Status:** built on the PC. **Changed on 2026-11-25:** a Proxmox layer was added on the same PC, following the tutor's advice (section 3).
- **Our evidence:** the single point of failure is real and was shown: the PC crashed on 2026-11-24 and nothing was available for about ten minutes, seven until the PC restarted and three more until the database was running again (`08-test-results.md` section 12).

### B. The hypervisor (D-009, reopened as D-029)

| Option | For | Against |
|---|---|---|
| **Hyper-V on Windows 11 (chosen)** | Already part of Windows; runs directly on the hardware; taught in the module; can be scripted | No clustering on Windows 11: one host, no automatic restart of a VM elsewhere, no live migration |
| Proxmox | What the module's labs use; clustering, automatic restart and live migration built in; free | On one PC it has to run inside another hypervisor, three layers deep |
| VMware Workstation, VirtualBox | Familiar | Run on top of Windows as ordinary programs; an extra install; no clustering either |

- **Status:** Hyper-V is built and stays as the bottom layer; since 2026-11-25 a Proxmox cluster runs inside it (section 3).
- **Honest point for the report:** the choice was made for speed of getting started. It left out the hypervisor-level features the lectures teach, and that gap is what the tutor identified.

### C. Kubernetes: which kind, and how many control nodes (D-009)

| Option | For | Against |
|---|---|---|
| **k3s with all three nodes as control nodes (chosen)** | No single node whose loss stops the cluster; simple to install; can be scripted | A lighter distribution than the one in the labs |
| kubeadm with one control node and two workers (the lab's layout) | Matches the lab exactly | The one control node is a single point of failure |
| kubeadm in highly available mode | Standard tooling | Needs a separate load balancer and more manual steps |

- **Status:** built. The whole system, Proxmox layer and database included, was rebuilt from nothing by one command in 35 minutes 1 second on 2026-12-01 (`08-test-results.md` section 26). The first measurement, 15 minutes 30 seconds on 2026-11-23, was of the platform alone.
- **Our evidence:** a node was switched off without warning and the cluster kept serving (`08-test-results.md` section 3).
- **Be careful with the comparison to the lab.** The difference only shows when the controlling node is the one that fails: the lab's cluster could then no longer be managed, and ours could. The node we switched off (the third) would have been a worker in the lab's layout, and the lab's cluster would also have kept serving. We did not test losing the node our management tools talk to. So the claim is "no single controlling node by design", not "we showed the lab's cluster would have stopped".

### D. Load balancing (stack plan, built 2026-11-23)

| Option | For | Against |
|---|---|---|
| **MetalLB giving one shared address, Traefik behind it on all three nodes (chosen)** | One address for users; requests spread across nodes; the address moves if a node dies | Two components to run |
| NodePort only (the lab's method) | Simplest | Users must know a particular node's address; if that node dies, so does access |
| A cloud load balancer | Managed for you | Not available on a PC |

- **Status:** built and tested.
- **Our evidence:** the first version ran the entry point on one node only, which independent testing caught; it was fixed to one copy per node (`07-troubleshooting.md` item 4).
- **A limit to know about:** the shared address is held by one node at a time. All requests arrive at that node and are spread across the three nodes from there, inside the cluster. If that node dies the address moves to another. So it removes the single point of failure, but all incoming traffic still passes through one node, which a larger service would address with a different mode or an external load balancer.

### E. Storage (stack plan, built 2026-11-23)

| Option | For | Against |
|---|---|---|
| **Longhorn: every volume kept as three copies on three nodes (chosen)** | Data survives a node failure; runs inside the cluster | Uses three times the disk; needed fixing after a node replacement |
| Each node's own disk | Simplest and fastest | Data on a failed node is gone |
| One shared file server (the lab uses TrueNAS) | What the lab teaches | The file server itself becomes the single point of failure |

- **Status:** built and tested, including after a hard crash.
- **Our evidence:** after a node was replaced, storage did not heal until a fault in our replacement procedure was fixed (`07-troubleshooting.md` item 8).

### F. The database (D-014)

| Option | For | Against |
|---|---|---|
| **PostgreSQL with the pgvector add-on, three copies, managed by CloudNativePG (chosen)** | One database for both ordinary records (tickets) and "search by meaning"; automatic takeover | Search by meaning is an add-on, not its main purpose |
| A dedicated search database (Qdrant) plus PostgreSQL | Each does one job | Two systems to run, back up and secure, for no gain at this size |
| MongoDB, SQLite | Simple | No fit for both needs; SQLite cannot be shared between nodes |

- **Status:** built. This was a change of plan: Qdrant was proposed first and replaced once tickets became a requirement.
- **Our evidence:** takeover measured at 5.1 seconds with no confirmed write lost (`08-test-results.md` section 3).

### G. Where the AI model runs (D-013)

| Option | For | Against |
|---|---|---|
| **Our own copy of an open model, on the PC's graphics card (chosen)** | Students' questions never leave our systems; no cost per question | Needs a powerful graphics card; works on only a few requests at a time (one as first set up, four since 2026-11-25) |
| A cloud AI service | No hardware; handles many users | Questions are sent to another company; cost; may not be allowed for student data |
| The graphics card passed into a virtual machine | Model inside the cluster | Hard to do on desktop Windows |

- **Status:** built.
- **Our evidence, and the cost of this choice:** response time is good for one user and grows by about 2.4 seconds per request waiting. The model is the limit on scale (`08-test-results.md` section 8).

### H. Which size of model (D-021) — compared by measurement

| Option | Chose the right action |
|---|---|
| **Qwen 3.5, larger size (27b) (chosen)** | About 90% on tests it had never seen |
| Qwen 3.5, smaller size (9b) | 64% |

- **Status:** both were run on the same tests. This is the one alternative in the project decided by measuring both.
- **Limit:** the family (Qwen 3.5) was a team member's choice and was not compared with other families. The target of 95% was not reached.

### I. How answers are kept honest (D-008, D-023, D-024)

| Option | For | Against |
|---|---|---|
| **Search the help pages first; the model may only answer from what was found; if nothing is found it cannot write an answer at all (chosen)** | Answers can be traced to a page; "I don't know" is enforced by ordinary code, not by asking the model nicely | Depends on the search; a similar-but-wrong page still gets through |
| Let the model answer from its own knowledge | Always has an answer | Invents steps; nothing to check against |
| Train the model on SHU's pages | No search step | Costly, has to be redone when pages change, still cannot show a source |

- **Status:** built, and changed twice after testing found holes (`07-troubleshooting.md` item 11).

### J. Signing in and what is kept (D-018, D-019)

| Option | For | Against |
|---|---|---|
| **No sign-in; nothing kept about a person; the conversation lives only in the browser (chosen)** | Nothing stored means nothing to leak; one whole service fewer to build | Cannot remember a student between visits; anyone can use it |
| Sign-in with stored conversations | Continuity; knows who is asking | A store of personal conversations to protect; days more work |
| Anonymous sessions kept for a while | Some continuity | Still a store of personal text |

- **Status:** built. A team member's decision, replacing the first proposal of sign-in with stored conversations.
- **The cost:** with no sign-in, anyone can send tickets (`08-test-results.md` section 10).

### K. Build it or buy it (stack plan) — reasoned only

| Option | For | Against |
|---|---|---|
| **Small services written for this project (chosen)** | Control over showing sources, refusing when unsure, and hand-over; gives the platform a real workload to keep running | More work; we own every fault |
| A ready-made chat front end for local models (for example Open WebUI) | Working chat in an afternoon | No control over the rules above |
| A commercial chatbot service (for example Microsoft Copilot Studio, AWS's chatbot services) | Supported; scales | Cost; students' questions leave the university; little to show for the module's infrastructure content |

- **None of the "buy" options was tried.** If the report discusses them, it needs sources for what they do and cost.

### L. The web service and the page (D-025, D-026)

| Choice | Chosen | Main alternative | Why |
|---|---|---|---|
| Web framework | FastAPI | Starlette alone; Flask | Reuses the input checks already written; publishes its own contract. We chose it from two options |
| Keeping state | None: any copy can answer any request | A session kept on the server | Lets Kubernetes add and remove copies freely |
| Under overload | Answer "busy, try again" at once | Let requests queue | With a model that works on only a few requests at a time, a long queue means a timeout |
| The page | Plain HTML, CSS and JavaScript, no framework | React or Vue | One form and one list; a framework would add a build step and code the presenters could not explain |
| Browser testing | Playwright | Testing by hand | A team requirement; 146 automated browser tests on 2026-11-24 |

### M. Cloud (D-005, D-035)

- **Chosen:** AWS storage (an S3 bucket) as an off-site backup of the database, answering the single-PC weakness for a small cost.
- **Alternatives considered:** no cloud (leaves out one of the module's three subject areas); everything in the cloud (cost); managed Kubernetes on AWS (its fixed cost alone exceeds the student credit).
- **Status:** built on 2026-11-29. A nightly encrypted copy of the database goes to an S3 bucket in Stockholm. A restore from it was proved three ways: inside the running cluster, onto a cluster rebuilt from nothing on 2026-11-29, and again in one uninterrupted rebuild on 2026-12-01 (`08-test-results.md` sections 17, 24 and 26).

## 2. Planned but not built

These were in the plan (`research/08-stack-plan.md`). The first table lists what has since been built, so nobody describes it as missing. The second lists what still does not exist: do not describe any of those as done.

**Built since this list was first written:**

| Item | When | Where to read about it |
|---|---|---|
| Running the chatbot inside the cluster | 2026-11-25: three copies behind the HTTPS entry point, one per node | `08-test-results.md` section 15 |
| Load testing | 2026-11-25: up to 16 students at once, with the project's own tool, not k6 | `08-test-results.md` sections 15 and 16 |
| Off-site backup | 2026-11-29 | M above; `08-test-results.md` sections 17, 24 and 26 |

**Still not built:**

| Item | Purpose | Alternative noted |
|---|---|---|
| Automatic scaling of the web service | Capacity follows demand | Fixed number of copies (the lab) |
| A gateway in front of the model | More model servers, or a cloud model as overflow, without changing the chatbot | Chatbot calls the model directly (as now) |
| A cache for repeated questions | IT questions repeat; saves the model's time | No cache (as now) |
| Recognising recurring problems | The second kind of "memory" in D-019 | — |

## 3. The hypervisor layer (D-029; decided 2026-11-25, D-031)

On 2026-11-24 the tutor wrote that fault tolerance, high availability and load balancing must be shown in the virtualised environment, that Hyper-V alone cannot do it, and advised using a Proxmox environment like the one in the labs.

| Option | What it would mean | For | Against |
|---|---|---|---|
| Keep Hyper-V; argue the concepts are implemented in Kubernetes | No rebuild | Already built and measured | Not what the labs teach; the tutor may not accept it |
| A three-node Proxmox cluster nested inside Hyper-V on the same PC, with the Kubernetes nodes inside it | About four days | Shows both layers: Proxmox restarts a VM on another host; Kubernetes keeps the service running meanwhile | A third layer of virtualisation; still one PC |
| The lab machines themselves | Unknown until access rules are known | Separate real machines | The model needs the PC's graphics card, which the lab cannot reach |

- **Status on 2026-11-24:** the tutor has been asked which he will accept. No answer yet. Nothing has been rebuilt.
- **Decided on 2026-11-25 (D-031):** no answer had come after a day, so we chose the second option, with a trial first. The trial passed and the cluster was built the same day, in hours, not the four days estimated. It was not a like-for-like estimate: the work was done by scripts.
- **The tutor's second reply** (shared 2026-11-26) says Proxmox "would be more appropriate to use" than Hyper-V with Kubernetes. What it requires of the report is in `11-ft-ha-lb.md`.
- **For the report:** this is the clearest example in the project of weighing alternatives against a requirement from staff. Use it.

### Choices inside the Proxmox layer (D-032)

| Choice | Chosen | Alternatives | Why | How we know |
|---|---|---|---|---|
| Shared storage | One small storage machine offering a disk over iSCSI, as in the labs | Ceph spread over the three nodes; Proxmox's built-in replication between local disks; TrueNAS as the storage machine | Ceph has no single point of failure but needs about 45 GB in all, more than the PC can spare. Replication keeps copies a minute or more behind, which is risky for a Kubernetes node's own database. TrueNAS asks for 8 GB where a plain Linux machine does the job in 2 GB. | Reasoned from the memory measured on the PC; Ceph and replication were not built and compared |
| Size of the nodes | 11 GB per Proxmox node, 5 GB per Kubernetes machine | 8 GB Kubernetes machines as before; 12 GB nodes | A node must be able to hold two Kubernetes machines when another node fails. Measured use of the old 8 GB machines was 2.2 to 3.5 GB. | Measured: it works, but the node carrying two machines used about 0.8 GB of swap in both power-cut tests |
| Installing Proxmox | A disc per node that installs by itself | Clicking through the installer three times | Repeatable, and a rebuilt node is identical | Measured: 156 s per node, three at once |
| Type of Hyper-V machine | Generation 1 | Generation 2 (the modern type) | The Proxmox installer could not find its disc on generation 2 | Observed in the trial; the underlying cause was not confirmed |
| Where each Kubernetes machine lives | One per Proxmox node, each preferring its own and returning to it | Let Proxmox place them freely | Two on one node in normal running would mean one node's failure takes out two thirds of Kubernetes | Reasoned; the return home was measured |

## 3b. Choices made on 2026-11-29: how the chatbot answers, and what it knows

### How strictly to hold the AI model (decision D-037)

| Option | For | Against |
|---|---|---|
| Answer only from a library page; otherwise hand over (the first design, built and measured) | No answer without a source. About nine in ten right on unseen conversations | With any realistic library, most questions are handed over. Reads like a form, not a helper |
| **Let the model converse and use its own knowledge, with every answer labelled (chosen)** | Helps with what the library does not cover. Feels like a person helping | Unchecked advice can be wrong. The label is itself a model's judgement |
| The same, but the model labels its own answers | One request fewer per reply | Tried: the label was missing from 2 of 10 replies |
| The same, but forbid general-knowledge answers on security topics | Safer where it matters most | More rules for the model to get wrong; a staff offer enforced by the service covers the risk better |

- **Why the change was made:** we tried the first design and found it "a generic chatbot". That is a requirement arriving from use, not from a document.
- **Our evidence:** section 19 of `08-test-results.md`; the earlier design in sections 4 to 6 and 13.
- **The honest cost:** some wrong advice now reaches students, labelled as unchecked. The first design would have refused instead.

### Where the chatbot's knowledge comes from (decision D-038)

| Option | For | Against |
|---|---|---|
| The university's own IT help pages | Exactly what students need | The university's website terms forbid copying them. Not downloaded |
| Search the live web for each question | Covers everything, always current | Sends students' questions to an outside service; brings back unchecked pages; invented references come from here |
| **A library of openly licensed pages, each chosen and its terms read (chosen)** | Every source is real, known and allowed; shown with each answer | Small. Nothing on Mac, phones, printers, Office, or any university's own systems |
| Pages written by the project for an imagined university | Could cover exactly the gaps | Would be the project's own unchecked words presented as a source. We put this on hold |
| Standards bodies' documents (IEEE, ISO) | Authoritative | Sold, not open. NIST's are free and one is loaded |

- **What was loaded:** UK National Cyber Security Centre guidance (Open Government Licence v3.0), Microsoft's Windows troubleshooting articles (Creative Commons Attribution 4.0), NIST SP 800-63B (public information).
- **What was refused or left out, to say plainly:** Wikipedia refused the loader, which asked too fast and gave no contact details; it was not worked round. One US agency's pages were left out because no reuse terms could be found.
- **For the references list:** each of the three sources is a real, citable publication. Cite the pages themselves, not this pack.

## 4. Sources you will need to find and check

For each choice you write about, look for one source of each kind. Prefer the first two kinds; the brief wants "good synthesis of sources", which means more than product pages.

| Kind of source | Use it for | Where to look |
|---|---|---|
| The module's own lectures and lab sheets | What the concepts mean; what the lab's method is and its limits | The module's slides (not in this repository; summarised in `research/03-lecture-notes.md`, with lecture numbers) |
| Textbooks and published papers | General claims: why three nodes for a majority vote; what "search then answer" (retrieval-augmented generation) is and why it reduces invented answers; data protection principles | The library; search for the term in quotes |
| Official documentation of each product | What a product does: k3s, MetalLB, Traefik, Longhorn, CloudNativePG, PostgreSQL and pgvector, Ollama, FastAPI, Playwright, Proxmox VE, Hyper-V | Each project's own website |
| Regulators and standards | Privacy and accessibility: the UK's data protection guidance (ICO); the Web Content Accessibility Guidelines (WCAG) 2.1 level AA, which the page's contrast and keyboard tests were written against | The publishing body's own site |
| Our own evidence | What happened in this build | `08-test-results.md`, `07-troubleshooting.md`. Cite as the project's own test records, in an appendix |

**Three claims in this pack that most need an outside source,** because we assert them and did not prove them:
1. A cluster needs a majority of its members to agree, which is why three is the minimum that survives one loss.
2. Searching first and answering from what is found (retrieval-augmented generation) reduces invented answers, and letting a model answer without it increases them.
3. A language model cannot be made fully safe against instructions hidden in its input.

## 5. The overall picture, as points to write from

- Most choices were made by reasoning and then tested by building. Only the model size was decided by measuring two options side by side.
- Several first choices were wrong and were changed: the search database was replaced; sign-in was dropped; the rule against invented answers was rewritten twice and then replaced by labelled answers; the first help library was replaced; the hypervisor layer was added after the tutor's advice.
- Each change, with its date and what prompted it, is in `notes/decisions.md`. A plan that changed for recorded reasons is evidence of process, not a weakness.
