# Requirements and risks

**Written 2026-11-24; brought up to date 2026-11-25** after the Proxmox layer was added and the chatbot was moved into the cluster, and again on 2026-12-01 (N4, N6, N14, R2b, R7, R9 and P4). For the "Organisational requirements analysis" part of the report (15% of the marks): what the organisation needs, what could go wrong, and how the design answers both.

**Read this first.** Two things in here are honest gaps, and both cost marks if they are hidden:

1. **Nobody at SHU has been asked what they need.** Every requirement below comes from the assignment brief, the module's lectures, the team, or reasoning about what a university IT help desk would want. The top band for this criterion asks for "communication with SHU staff over requirements". The only staff contact so far is the tutor's advice on the hosting environment (section 5), which did change the design. The questions to ask are in section 6.
2. **The numbers for scale are assumptions.** They are marked as such wherever they appear.

Terms in *italics* are in the glossary (`02-glossary.md`).

---

## 1. The need, in plain words

Students with an IT problem (Wi-Fi, signing in, printing, software) want an answer at once, at any hour. A help desk has limited staff and the same questions arrive again and again, most of all at the start of term.

The proposal: a chatbot that talks a student through a common IT problem, answers from a library of help pages where it can, says where each answer came from, and passes anything that needs a person to IT staff with the details already written down. (In a real deployment the library would be the university's own help pages. Ours is built from public sources that allow reuse; see `05-architecture.md`, "The help library".)

For this module the chatbot is the reason; the thing being assessed is the **platform that keeps it running**: virtual machines, a cluster, load balancing, storage and a database that each survive a failure.

**Why this topic.** The tutor directed the group to build an AI chatbot. Other groups had taken Student Support, the Library and Assessment Support, so ours had to be different and specific. Decision D-006 in `notes/decisions.md` records the five topics considered.

## 2. Where each requirement came from

| Source | What it gave us |
|---|---|
| Assignment brief | A proof of concept useful to SHU; a 2,000-word report; a 30-minute presentation; allowed software licences |
| Module lectures and labs | The concepts to demonstrate: virtualisation, high availability, load balancing, shared storage, containers, monitoring, security, cloud |
| Tutor, 2026-11-24 | Fault tolerance, high availability and load balancing must be shown in the virtualised environment itself (section 5) |
| Us, as the builders | Scale to a whole university; no sign-in and nothing stored about a person; answers tied to sources; everything tested; strong security |
| Independent reviews during the build | Requirements we had not thought of, found by things going wrong (marked "review" below) |
| SHU staff | **Nothing yet** |

## 3. What the system must do

"Met" means built and tested, with the evidence in `08-test-results.md`. "Partly" and "Not yet" are explained.

| # | Requirement | Status | Evidence or reason |
|---|---|---|---|
| F1 | A student can ask a question in a web browser | Met | Chat page; 08 section 9 |
| F2 | An answer drawn from the help library shows the pages it came from; any other answer says it is general knowledge | Met, with a measured error | Label right in 48 of 51 scripted conversations; every library answer checked was in the cited page. 08 section 19 |
| F3 | It does not invent a web address, email address or phone number, or the university's own details | Met in testing | Enforced by code for addresses and numbers; none stated in 122 live turns. General-knowledge advice itself is not checked: see risk R3. 08 section 19 |
| F4 | It declines things that are not IT matters | Met | 6 of 6 in each accuracy run |
| F5 | It hands over to IT staff with the problem written down, and only if the student agrees | Met as a proof of concept | Staff offered in 11 of 11 conversations that needed them and 0 of 7 that did not; a ticket is stored and staff can read it. No real IT staff receive it. 08 sections 10 and 19 |
| F6 | The help library can be loaded, reloaded and changed | Met | 39 pages from three sources, each with its licence. A source is a short list of page addresses. 08 section 19 |
| F7 | It follows a conversation over several messages | Met | 08 section 9 |
| F8 | It recognises a kind of problem that keeps coming up | Not yet | Designed (D-019), not built |
| F9 | It works without the student signing in | Met | Decision D-018 |

## 4. How well it must do it

| # | Requirement | Status | Evidence or reason |
|---|---|---|---|
| N1 | **Survives the loss of one node** | Met | *Updated 2026-11-25.* A Proxmox node was cut three times, once each. A service with a copy on every node was disturbed for under a minute (longest unbroken gap 9 to 20 seconds); the lost Kubernetes machine was running again elsewhere after 159 to 223 seconds with nobody touching it. With the chatbot in use, 41 of 42 questions were answered through a cut. 08 sections 14 and 15. (Section 3 has the earlier design.) |
| N2 | **Requests are shared across nodes (load balancing)** | Met | One entry address, three copies of the entry point. 08 section 1 |
| N3 | **Data survives a failure** | Met | Three copies of storage and of the database. Database takeover: writes interrupted for 5.1 seconds, none that had been confirmed was lost. 08 sections 1 and 3 |
| N4 | **Recovers from a total stop without help** | Met on the first design; by choice no longer automatic | After a clean power-off and after a crash the first cluster came back by itself (08 sections 7 and 12). Since 2026-11-26 the machines are set not to start with the PC, so one command, `Start-Cluster.ps1`, brings the system back |
| N5 | Survives the loss of a hypervisor host | Partly | *Updated 2026-11-25.* Met for a Proxmox host: three of them now form a cluster that restarts a lost host's machine on another (N1). Not met for the physical PC underneath, of which there is one, or for the single storage machine all three hosts depend on. See section 5 |
| N6 | Scales to a university | Partly | *Updated 2026-11-25.* Built so that every part can grow by adding copies. In the cluster, one to eight students at once were all answered, each waiting longer as the number rose; up to 16 were measured that night (08 section 16). The limit is the one AI model on one graphics card, which now works on four requests at a time. The figures are indications only (small samples, graphics card shared). 08 sections 8 and 15 |
| N7 | Answers in a few seconds | Partly | Measured on the PC on 2026-11-24: typical 1.8 seconds, growing by about 2.4 seconds for each request waiting ahead (08 section 8). *Added 2026-11-25:* through the cluster, an answer with steps took about 10 seconds for one student, and about 5 seconds as a typical figure across a mix of replies, with the graphics card shared with another program (08 section 15). The two days' figures are not comparable, and "a few seconds" is not met for a full answer |
| N8 | Chooses the right action at least 95% of the time | **Not met** | About 90% on unseen tests. 08 sections 4 and 6 |
| N9 | Traffic and stored data are encrypted | Mostly | *Updated 2026-11-25.* The chatbot now runs in the cluster: students reach it over HTTPS only, and its connection to the database is encrypted with the database's certificate checked (08 section 15). The database refuses unencrypted connections and its disks are encrypted (08 section 1). Two links are not encrypted, both on private networks inside the PC: from the entry point to the chatbot's copies, and from the chatbot to the AI model |
| N10 | Keeps nothing about a student unless they choose | Met | No sign-in; conversation held only in the browser; tickets are opt-in; the address and conversation are deleted when a ticket is closed. Tickets over 90 days old are deleted by a job that runs every day (added 2026-11-25). 08 sections 10 and 15 |
| N11 | Usable with a keyboard, a screen reader and a phone | Partly | Checked by automated browser tests. Not tried with a real screen reader or a real phone. 08 section 9 |
| N12 | Can be rebuilt from scratch from its own scripts | Met | On 2026-12-01 one command rebuilt every machine, the platform and the chatbot, and restored the database with its help pages and tickets from the off-site backup, in 35 minutes 1 second with nobody touching it; 143 of 143 checks passed (08 section 26). An attempt two nights earlier had needed a person twice (section 24). Limits: the downloaded Ubuntu image and Proxmox installer were already on the PC, and so were the scripts and keys |
| N13 | Is monitored | Met | Dashboards and alerts on every node. 08 section 1 |
| N14 | Has an off-site backup | Partly | Nightly encrypted copy of the database to Amazon S3, restore tested 2026-11-29 (08 section 17). Partly, because reading it needs a key that is only on the PC. A restore onto a rebuilt cluster was done on 2026-11-29 and 2026-12-01 (08 sections 24 and 26) |
| N15 | Uses only software the brief allows | Met | Windows 11 with Hyper-V is a Microsoft product; everything installed on top of it is open source |
| N16 | Tolerates a slow first connection between its parts (review) | Partly; untested | Found in testing (`07-troubleshooting.md` item 5) and written down as a design rule. *Updated 2026-11-25:* the chatbot now gives up on connecting to the model after 5 seconds (it was 60), tested in the cluster. The first-connection delay itself has not been looked for between the chatbot and the database |
| N17 | The staff tool does not trust what a ticket contains (review) | Met | `07-troubleshooting.md` item 14 |

### The scale estimate, and why it is only an estimate

We asked for a design that could serve about 20,000 students. That does not mean 20,000 at once. A working estimate:

| Step | Figure | Basis |
|---|---|---|
| Students | 20,000 | Given as an example by the team; **not SHU's figure** |
| Use it on a peak day | 10%, so 2,000 | **Assumption** |
| Questions each | 5, so 10,000 a day | **Assumption** |
| In the busiest hour | 15%, so 1,500 | **Assumption** |
| Per second at the peak | about 0.4 | Arithmetic from the above |
| Bursts | perhaps three times that, about 1.2 | **Assumption** |

What was measured on 2026-11-24: one AI model on one graphics card, answering one request at a time, about 2.4 seconds each, so about 0.4 a second at best. On these assumptions the proof of concept sits at the edge of the average peak and cannot absorb a burst.

*Added 2026-11-25:* the model was then set to work on four requests at once. Through the cluster, eight simulated students asking questions that need a full answer got 18.4 answers a minute between them, about 0.3 a second, with the graphics card shared with another program. That is an indication, not a clean measurement, and it is still below the estimated peak. Serving a university would need several model servers. **Replace the assumptions with real help desk figures if SHU staff will give them.**

## 5. The requirement that changed: the tutor's advice

- **What we told the tutor:** that the build uses Hyper-V on one team member's own PC, with AWS only as a backup. The message did not mention Kubernetes.
- **What the tutor said (2026-11-24), in summary:** fault tolerance, high availability and load balancing have to be shown within the virtualised environment, Hyper-V alone cannot do that, and he strongly advised a Proxmox environment like the one in the labs.
- **Where we stood on 2026-11-24:** those three concepts were built and measured one layer up, in Kubernetes. They were not shown at the hypervisor layer, which is what the module's labs teach on Proxmox.
- **What was done:** a follow-up question was sent to the tutor asking whether the Kubernetes layer would do, or whether a Proxmox cluster was needed. No answer had come a day later. On 2026-11-25 we chose the nested Proxmox cluster. A half-day trial on one spare machine came first; it passed, and the cluster was built and tested the same day (`05-architecture.md`, "Where it runs"; `08-test-results.md` section 14).
- **Where we stand now:** fault tolerance and high availability are shown at both layers. Load balancing at the Proxmox layer is shown only as moving a running machine between hosts; balancing of visitors is done in Kubernetes.
- **The tutor's second reply (shared 2026-11-26):** "You would need to clearly define in your work how Kubernetes & Hyper-V is providing FT, HA and LB. Remember the Kubernetes environment is dependant on the underpinning virtualised infrastructure of Hyper-V. Hyper-V on its own does not provide HA, FT and LB unless you incorporate clusters, etc using SCVMM or a similar set of tooling. This is why ProxMox would be more appropriate to use." This supports the Proxmox layer already built, and adds a requirement on the report: define which layer provides each of the three. That is set out in `11-ft-ha-lb.md`.
- **What he meant, and how it was met:** use a Proxmox environment like the one in the labs. He did not say the project had to be built on the lab machines. It was built as a Proxmox cluster on a student's own PC (nested inside Hyper-V), because the AI model needs that PC's graphics card.
- **Why this is worth space in the report:** it is a requirement changing after contact with staff, with the options weighed and then acted on. Decisions D-029, D-031 and D-032; screenshots of both messages are in `notes/evidence/assets/tutor-*.png`.

## 6. Questions for SHU staff (not yet asked)

Asking even two or three of these, and recording who answered and when, is what the top band for this criterion asks for. An IT help desk member or a lecturer who uses the service would both count.

1. How do students get IT help now, and where do they wait longest?
2. Which questions come up most? Would a list of the top ten be available?
3. Roughly how many requests arrive on a busy day at the start of term?
4. What would SHU need before a chatbot could be put in front of students (data protection, accessibility, approval)?
5. Where would such a service run in SHU's real infrastructure?
6. Would students have to sign in, and what would the help desk want to know about who is asking?
7. What should a hand-over to staff contain to be useful?

**Do not write down an answer nobody gave.** If no member of staff can be reached, say so in the report and say what was tried.

## 7. Risk register

Impact uses the scale from the project planning lecture: insignificant, minor, moderate, major, severe. "Happened" means it occurred during the build, which makes it evidence and not just a prediction.

### Risks to the service

| # | Risk | Likelihood | Impact | What the design does about it | State now |
|---|---|---|---|---|---|
| R1 | A node fails | Likely over time | Moderate | Three nodes at each of two layers; three copies of every service, of storage and of the database; a lost node's machine is restarted on another | Tested three times on 2026-11-25; service continued. A service with only one copy was down for about three minutes |
| R2 | **The one physical PC fails** | **Happened** (crash, 2026-11-24) | Severe: everything stops | Nothing can, on one machine. It recovered by itself when the PC returned (4 minutes, on the earlier design; not retested with the Proxmox layer) | **Open. The main limitation.** The cause of the crash is unknown; Windows' records point to memory |
| R2a | The PC runs out of memory | **Nearly happened** (2026-11-25) | Severe | The model now unloads after five idle minutes; scripts stop and start the whole cluster | Open. With the cluster, the model and one other large program, the PC came within 2 GB of its limit |
| R2b | The one storage machine fails | Possible | Severe: all three Kubernetes machines lose their disks | Nothing prevents it; the labs' design has the same weakness | **Open.** Tested on 2026-11-29 and 2026-12-01: an interruption of 52 or 72 seconds healed by itself; after three minutes everything stopped and needed a person (08 sections 23 and 26) |
| R3 | The chatbot gives a confident wrong answer | **Happened** in testing, in both designs | Major: a student follows wrong steps | Every answer says whether it came from a library page or from the model's general knowledge; library answers list their pages; no invented addresses or numbers; staff offered in security cases by the service itself | Reduced, not removed. General-knowledge advice is not checked, and the label was wrong in 3 of 51 conversations |
| R4 | A student's personal details are stored or exposed | Possible | Major | No sign-in; nothing stored unless the student sends a ticket; conversation only if they tick a box; deleted on closing and after 90 days | Controlled. The check for personal details in a ticket summary is not perfect |
| R5 | Someone tricks the chatbot with a crafted message | **Happened** in testing | Minor: the reply goes only to that person and reveals nothing | Instructions to the model; every action the model asks for is checked by ordinary code | Accepted as a limit (D-028) |
| R6 | Someone floods the ticket form | Possible | Moderate | At most 2,000 open tickets, so answers keep working; the entry point refuses requests that arrive too fast | Partly. The limit cannot tell one visitor from another, so there is still no limit per person |
| R7 | Demand exceeds what one AI model can serve | Likely at real scale | Major: long waits | A "busy, try again" answer instead of an endless queue; the model works on four requests at once; design allows more model servers | Measured up to 16 students at once, not solved |
| R8 | Stored data is lost | Possible | Major | Three copies inside the cluster; since 2026-11-29 a nightly encrypted copy on Amazon S3 with a tested restore | Reduced. Still open: the key that reads the backup is only on the PC |
| R9 | A weakness in the build lets someone in | Possible | Major | Encryption inside the cluster; the database closed to everything in the cluster except programs labelled as the chatbot; independent security review of each part | Reviewed; several faults found and fixed, including on the Proxmox hosts. The chatbot runs without administrator rights, cannot reach anything but the database and the model, and its traffic from students is encrypted (N9). Since 2026-11-29 it logs in to the database with a login that can only read help pages, add a ticket and see whether tickets are closed (D-036; 08 section 18) |

### Risks to the project

| # | Risk | Likelihood | Impact | What is being done | State now |
|---|---|---|---|---|---|
| P1 | Only one person understands the build | Certain, by the way the team is split | Major: all four present and take questions | This pack, the glossary, the questions-and-answers file, walkthroughs | In progress |
| P2 | The tutor requires a different hosting environment | **Happened** | Major: up to four days of rebuilding | Asked which option he accepts before rebuilding. With no answer after a day, a Proxmox cluster was trialled and then built on 2026-11-25, in a day | Dealt with in the build. His view on its being on a student's own PC is still awaited |
| P3 | Time: deadline 15 December | Likely to be tight | Major | Platform first, features after; this pack written as the build goes | 20 days left on 2026-11-25. The build is largely done; the report, the presentation and the team evidence are not started |
| P4 | The build PC is lost or its work is lost | **Nearly happened** (crash with a day's work unsaved) | Severe | Work is saved to Git after each piece, which protects against a crash or a bad edit | Reduced on 2026-12-01: the files and their history have a copy in a private GitHub repository. The keys are still only on the PC |
| P5 | Evidence of team process is missing | Likely unless acted on | Severe: 25% of the marks | **Only the team can fix this**: minutes, roles, plan, progress tracking, starting now | **Open** |
| P6 | No contact with SHU staff | Likely unless acted on | Moderate: caps the requirements mark | Questions ready in section 6 | **Open** |
| P7 | Results are overstated | **Happened** several times | Major: a claim that does not survive a question | Figures are taken from saved result files, and most have been checked against them by a separate review; corrections are recorded | Partly controlled. It happened again on 2026-11-25 (a failover reported as cleaner than it was) and we caught it in review |
| P8 | The cloud budget is overspent | Unlikely | Minor | One small use (backup storage under 1 GB, no servers), on $100 of free credit | In use since 2026-11-29; a few cents a month |

**How the risks were identified.** The first list was drafted at the start from the brief and the lectures (it is in `research/07-chatbot-requirements.md`); it was not a team exercise, and the report should not call it one. The rest came from experience during the build: five of the rows above are marked "happened" and two "nearly happened". That is the strongest thing to say in the report, because it shows the register was kept alive instead of written once. **If the team holds its own risk session** (the lectures name brainstorming, Delphi and SWOT), record it with its date and add what it finds.

## 8. Does the design meet the need? A fair summary

- **Yes, shown:** it answers common IT questions from help pages with sources, hands over what it cannot answer, keeps nothing about a student by default, and keeps working when a node is lost, at the Kubernetes layer and at the hypervisor layer.
- **Not shown:** that SHU wants it (nobody was asked); that it works with SHU's real pages (a library of public guidance was used; SHU's terms forbid copying its pages); that it copes with a whole university (one model on one graphics card); that it survives the loss of the physical PC or of its one storage machine.
- **The point to make in your own words:** workable approach, limits located, not ready for students.
