# How the chatbot is put together

**Status on 2026-11-29: built and running in the cluster.** Built and tested: the platform on two layers of virtual machines (`06-build-log.md`), the database, the help library and search over it, the conversation with the AI model, the chat page, hand-over tickets, an off-site backup, and separate database logins. Three copies of the service run in the cluster at `https://chat.eam.test`. Not built: the issue memory (see "Three kinds of memory").

**The chatbot itself was redesigned on 2026-11-29** (decisions D-037 and D-038). Until then it could answer only from a help page and otherwise passed the student to staff, and its help pages were for Linux desktops. It now holds a conversation, may use the AI model's own knowledge of IT, says where each answer came from, and has a library chosen for the purpose. The sections "How a reply is made" and "The help library" describe it as it is now. Test results from before that date (`08-test-results.md` sections 4 to 6 and 13) describe the earlier design.

*This page was first written on 2026-11-23 as a plan and brought up to date on 2026-11-25. Where the build ended up different from the plan, it says so.*

## The idea in one paragraph

A student opens the page and types an IT problem. There is no login. The system looks for relevant passages in its help library, and an AI language model talks the problem through with the student the way a person on a help desk would: it asks what it needs to know, gives a step or two, and asks what happened. Each answer says whether it came from the library, with the pages listed, or from the model's general knowledge of IT. When only staff can fix the problem, or nothing has worked, the chatbot asks "Pass this to IT staff?" and the student answers Yes or No. The conversation exists only in that browser tab: nothing about it is kept afterwards, and no student can see another's.

## The parts

```
   Student's browser
          |  HTTPS
   [ Entry point: load balancer + Traefik, one copy on every node ]
          |
   Chat service, three copies, one per node
   (serves the page, and does the work behind it;
    remembers nothing between requests)
          |
          +--------------------+
          |                    |
    Database              AI model
 (help-page passages    (on the PC's graphics card,
  for search, and        outside the cluster)
  tickets; three copies)

   Knowledge loader: run by hand when the help pages change.
   It reads the pages, prepares them for search and stores them in the database.
```

| Part | What it does | Copies | Keeps data? |
|---|---|---|---|
| Chat page | The chat screen in the browser. Holds the conversation while the tab is open. It is a few plain files handed out by the chat service. | Served by all 3 | Only in the student's own browser, until the tab closes or is reloaded |
| Chat service | Searches the help library, asks the model for a reply, has the reply read a second time to label it, returns it; stores a ticket when a student sends one | 3, one per node. It does not add copies by itself under load: the one AI model is the limit, not the service | No |
| Database | The searchable help-page passages, and tickets | 3 (one in charge, two standing by) | Yes, on storage kept in three copies and encrypted |
| AI model | Holds the conversation and writes the replies. In separate, narrow requests it also judges which passages fit the question, what a finished reply was based on, and what staff should be told | 1 (one graphics card). It can work on four requests at once, each then slower | No |
| Knowledge loader | Fetches the library's pages from their sources, cuts them into passages, prepares them for search, and stores each with its address and licence | Run by hand; not on a schedule | No |

The plan had a separate web page part and a loader on a schedule. As built, the service serves the page itself (one thing fewer to run), and the loader is a command.

Parts that keep no data can be copied freely and replaced at will; that is what lets them scale and survive a node failing. Everything that must be remembered lives in one place, the database.

## Where it runs: two layers of virtual machines (since 2026-11-25)

A virtual machine (VM) is a computer that exists as software inside a real one. The system now has VMs inside VMs. This was added after the tutor advised that fault tolerance, high availability and load balancing had to be shown in the virtualised environment itself, using Proxmox, the product the module's labs teach (decisions D-029, D-031 and D-032 in `notes/decisions.md`).

```
 The PC (Windows 11, Hyper-V)                         AI model, on the PC's graphics card
 |
 +-- storage-1   one shared disk, offered over the network (iSCSI)
 |                      |  every Kubernetes VM's disk lives here
 +-- pve-1  (Proxmox) --+-- k3s-1  (Kubernetes node)
 +-- pve-2  (Proxmox) --+-- k3s-2  (Kubernetes node)
 +-- pve-3  (Proxmox) --+-- k3s-3  (Kubernetes node)
        \___ one Proxmox cluster ___/     \___ one Kubernetes cluster: the parts in the picture above ___/
```

| Layer | What it is | What it protects against | How |
|---|---|---|---|
| Proxmox cluster (3 nodes) | Manages VMs | A whole Proxmox node failing | The other two notice, and restart its Kubernetes VM on one of them. This works because the VM's disk is on the shared storage, not on the failed node. A running VM can also be moved between nodes without stopping it. |
| Kubernetes cluster (3 nodes) | Manages the chatbot's programs | A program or a Kubernetes node failing | Keeps several copies of each program on different nodes and sends visitors only to working ones. Its storage (Longhorn) and the database each keep three copies of the data. |

The two layers do different jobs. Kubernetes keeps the service answering while a node is missing. Proxmox brings the missing node back without anyone rebuilding it. Before this change a lost node had to be rebuilt by script.

Facts for the report:
- Each Proxmox node is a Hyper-V VM with 6 processors and 11 GB of memory. Each Kubernetes node inside has 4 processors, 5 GB and a 60 GB disk. The storage machine has 2 GB. About 35 GB of the PC's 62 GB in all.
- Everything is built by scripts (`infra/proxmox/`). A Proxmox node installs itself in about two and a half minutes with nobody at the keyboard.
- The programs above the VM layer were reinstalled by the same scripts as before, unchanged except for one ordering fault the rebuild exposed (`07-troubleshooting.md`).

Weaknesses of this layer, to be said plainly:
- The storage machine is one machine. If it stops, all three Kubernetes VMs lose their disks. Measured: a three-minute loss took the service down with no recovery until a person reset the machines (`08-test-results.md` section 23); losses of 52 and 72 seconds healed by themselves within three minutes (section 26). The labs' design has the same weakness. A production system would use storage with no single point of failure (Ceph, or a storage array with two controllers). Ceph was considered and does not fit in this PC's memory (D-032).
- It is all still one PC. The Proxmox "nodes" share one processor, one power supply and one disk drive, so this demonstrates the mechanism, not real independence of hardware.
- Storage is nested three deep (Kubernetes storage, on a VM disk, on the shared disk, on a file on the PC), which costs speed.
- One network carries everything. Production would separate storage, cluster and visitor traffic.

## Decisions and why

### The AI model: Qwen 3.5, run on our own hardware
Our choice. It is an open model, so it runs on the PC's graphics card and students' questions never leave our own systems. Two sizes were compared by measurement (9 billion and 27 billion parameters). The larger chose the right action more often and is the one in use (`08-test-results.md` section 4, decision D-021). The cost is speed and capacity: about 10 seconds for an answer with steps when one student asks, and longer when several ask at once (section 15).

### The database: PostgreSQL, with its search extension (built 2026-11-23)
One database does three jobs: it holds the help-page passages, it finds the passages closest in meaning to a question (through an add-on called pgvector), and it stores tickets raised for the service desk. It does not store conversations.

| Option | For | Against |
|---|---|---|
| **PostgreSQL + pgvector** (chosen) | One system to run, back up and secure. Mature. A well-understood way to run three copies with automatic takeover. Tickets fit naturally as a table. | Search by meaning is slower than a specialist product at very large scale, far beyond our few thousand passages |
| Qdrant + PostgreSQL | Qdrant is built for search by meaning | Two databases to run, back up, secure and keep available, for no benefit at our size |
| MongoDB | Flexible records | No advantage here; conversations and tickets are naturally tables with relationships |
| SQLite | Simplest | One file on one node: cannot be shared between copies of the chat service |

This is the "application cluster for the database" answer from lecture 4: the web tier is load-balanced, the database has its own takeover mechanism.

### No login, and nothing remembered
We decided this on 2026-11-23. See "How each student's session stays private" below.

### How a reply is made (since 2026-11-29)

One message from a student leads to between two and four requests to the AI model, each with one narrow job. Splitting it this way was not the first design: it is what was left after trying the simpler one and measuring it.

| Step | Who does it | What happens |
|---|---|---|
| 1. Search | Ordinary program | The student's words are compared by meaning with every passage in the library. Only close matches are kept. This always happens; the model is not asked whether to search |
| 2. Check the matches | AI model, a narrow request | "Which of these passages are about the same system and task as the question?" It can only answer with numbers. The rest are dropped |
| 3. Reply | AI model | It reads the conversation and any passages and writes its reply in its own words. With no passage, it uses its own knowledge of IT. It may ask for one more search |
| 4. Check the reply | Ordinary program | A reply containing a web address, email address or phone number that is not in a library page (and that the student did not write) is sent back once, then replaced by the service's own words |
| 5. Read it again | AI model, a narrow request | A separate request reads the finished reply against the passages and reports: does it give advice, which passages is that advice in, does it go beyond them, does it offer staff, and is the student's situation one for staff |
| 6. Note for staff | AI model, a narrow request | Only when staff are being offered: a summary of the problem, what was tried, and a category. Checked for personal details |

**The reply appears as it is written (since 2026-11-29, decision D-039).** Step 3 takes a few seconds, and the student used to see nothing until step 6 was done. Now the words go to the page while the model writes them, but step 4 stays in front: the service only passes on the part of the reply that has already passed the check, holds back a word or number that is not finished, and takes the words off the page again if the reply fails. Steps 5 and 6 still happen afterwards, so the label, the sources and any offer of staff appear about three seconds after the words. Measured: first words after about a quarter of a second, finished reply after about four (`08-test-results.md` section 20).

**What the student sees under each answer:** "Judged to be from the help library", with the pages; or "From general IT knowledge, not checked against the help library. Treat it as a suggestion."; or a mix of the two; or nothing, when the reply only asks a question.

**Three things were first left to the model and are now done by the service, because each failed when tested:**

- *Saying where an answer came from.* Asked to label its own replies, the model left the label off two in ten. A separate reading does it (step 5).
- *Offering staff in a security case.* In three cases out of three (a password typed into a fake page, mail sent from the student's account, a lost phone with the sign-in app) the model helped and never offered staff. Step 5 now reports such situations and the service adds the offer itself.
- *The "Ask IT staff" button.* It used to send a sentence and hope the model offered staff. It now makes the offer directly, and works even when the model cannot be reached.

**What nothing checks:** whether advice from the model's own knowledge is correct. It is labelled so the student can weigh it. That is the price of a chatbot that can help with things its library does not cover; the earlier design refused instead. Both the label and the passage check are themselves the model's judgement and can be wrong (`08-test-results.md` section 19 has the measured rates).

## How each student's session stays private

Our decision: this is a help service used once at a time, not an assistant that should remember people. So there is no login and no stored history.

**How it works**
- The conversation is held in the student's own browser tab. With each new message, the browser sends the recent messages of that one conversation so the chatbot can follow a back-and-forth such as "that didn't work, what next?".
- The chat service keeps nothing between requests. It receives one conversation, answers, and forgets.
- The AI model has no memory of its own between requests.
- Closing the tab ends the conversation for good.

**Why that makes sessions private**
There is nothing shared to leak. No conversation is stored on the server, so there is no place where one student's words could be shown to another, and no database of chats to be breached. This is stronger than access controls on stored conversations, because the safest data is data that is not kept (the "data minimisation" principle in UK data protection law).

**Three kinds of memory, and only three** (our decision, 2026-11-23)

| Memory | What it is for | What is kept | For how long |
|---|---|---|---|
| Within one chat | Following a back-and-forth ("that didn't work, what next?") | The messages of that chat, in the student's browser only | Until the tab closes |
| Issue memory **(planned, not built)** | Recognising that a problem has been seen before: "several students reported this today, there may be a wider fault", and knowing which answer fixed it for others | The type of problem (from a fixed list), the day, whether the answer helped, and which help passage was used. No message text, nothing about who asked. | Kept, because it identifies nobody |
| Hand-over to a human | So staff start from a description of the problem | A summary of the problem, its category, what was tried and a reply address. The conversation itself only if the student ticks a box, which starts unticked. | The address and conversation are deleted when staff close the ticket. Every ticket is deleted after 90 days. |

Every new chat starts fresh. The chatbot never knows who a student is or what they asked last time.

**Handing over to a person**
Staff are offered in three ways: the model offers when only staff can fix the problem or nothing has worked; the service adds the offer when the situation is one for staff and the model did not; and the student can press "Ask IT staff" at any time. In each case the page shows what IT staff would be told under the question "Pass this to IT staff?", with "Yes, pass it on" and "No, keep trying". Nothing is sent by choosing Yes: it opens a short form where the student adds a reply address, chooses whether to include the conversation, and presses Send. A ticket is stored and they are given a reference such as `IT-7K3F-Q9XD`. The form says, before the address is asked for, that in this pilot no real IT Help Desk reads the tickets.

Staff read and close tickets with a command, not a web page: a staff web page would need staff sign-in, which the proof of concept does not have. A live conversation between student and staff in the same window is not built; it is noted as a future development.

**What is kept, in full**
- Help-page passages, which are public and the same for everyone.
- Hand-over tickets, as in the table, and only by the student's choice.
- One line in the service's log per question: what kind of reply it was and how long it took. No message text, no address.
- (The issue memory, had it been built, would have added anonymous counts.)

**What this choice gives up, stated honestly**
- A student cannot come back later and see an earlier conversation, or a list of their tickets. They keep the ticket reference number.
- Without login, anyone who can reach the page can use it, and anyone can send a ticket. For a service that gives general IT help and stores nothing about the person asking, that is acceptable. The entry point refuses requests that arrive too fast, but it cannot yet tell one visitor from another, so that limit protects the service as a whole and not each person's share.
- SHU might want login anyway, to restrict the service to its own students. The design leaves room: a sign-in step could be put in front of the page without changing how the chatbot works.

**The alternative that was considered:** student login with stored conversations, protected by ownership rules in the service and the database. It would allow history and "my tickets", at the cost of a sign-in service to run, about two more days of work, and a store of personal conversations to protect. Rejected as more than this service needs.

## How we know it works: where the results are

The plan set out questions to measure. This is where each answer is now, in `08-test-results.md`.

| Question | Result in brief | Section |
|---|---|---|
| Does the conversational chatbot do the right thing? (design since 2026-11-29) | On 51 scripted conversations: staff offered in 11 of 11 that needed them and 0 of 7 that did not; every library answer checked was in the cited page; label right in 48 of 51 | 19 |
| Does search find the right page in the new library? | Right page kept for 16 of 17 covered questions; nothing kept for 9 of 10 uncovered ones | 19 |
| The earlier design: did the model choose the right action? | About 90% on cases it had not seen; the 95% target was not met | 4 |
| The earlier design: right on unseen conversations? | 57 to 59 of 70 on the first set, then 67 and 63 to 65 on two later sets after fixes | 6, 13 |
| Are sessions private? | By design nothing of a conversation is stored unless a student sends a ticket and ticks the box; the ticket tests are in section 10. The planned test with two simulated students and secret phrases was not run | 10 |
| Does it cope with several students at once? | Up to 16 at once all got answers, each waiting longer; indications only, see the caveats there | 15 |
| Does it survive failures? | A copy, a database copy and a whole Proxmox node were each removed while it was in use | 14, 15 |

## The help library (since 2026-11-29)

39 pages, cut into 859 passages, from three sources. Each was loaded only after its terms of reuse had been read, and every answer that uses a page shows the page and a link to its licence.

| Source | What it covers | Pages | Terms |
|---|---|---|---|
| UK National Cyber Security Centre | Guidance for individuals: phishing, hacked accounts and devices, passwords, two-step verification, scams, second-hand devices, backups | 27 | Open Government Licence v3.0 |
| Microsoft | Troubleshooting for Windows 10 and 11: Wi-Fi and 802.1X (what eduroam uses), blue screens, freezes, start-up, black screen after sign-in | 11 | Creative Commons Attribution 4.0 |
| NIST (US standards body) | SP 800-63B, the guideline on passwords and sign-in, used internationally | 1 long document | Public information |

- **Why these:** we wanted open sources on IT support, networks, security, phishing, compromised accounts, lost devices, Windows and standards, in the project's own library and not by searching the live web. A live web search would send students' questions to an outside service and bring back pages nobody had checked.
- **What was looked at and left out, and why:** Sheffield Hallam's own IT help pages (the university's website terms forbid copying them); IEEE and ISO standards (sold, not open); Wikipedia (its terms allow it, but it refused our loader, which gave no contact details and asked too fast); CISA (no statement of reuse terms found). The first content the chatbot was built on, 166 pages of help for Linux desktops, was removed: its steps were for a system few students use.
- **Where it is thin:** nothing on Mac, iPhone, Android, printers, Office, or any university's own systems. Those answers come from the model's general knowledge and are labelled so. One formal standard makes up nearly half the passages.
- **A real deployment** would load the university's own help pages, with its permission. Adding a source is a few lines naming its pages and its licence.

Decision D-038 has the full list, with the date each set of terms was read.

## Who may do what in the database (since 2026-11-29)

Until now every program used one database login that could do anything, including read every ticket and delete every table. Each program now has its own login with only what its job needs. This is the principle of least privilege.

| Program | May | May not |
|---|---|---|
| The chat service (the part facing the internet) | Read help pages. Add a ticket | Read a ticket back, change or delete one, alter help pages, create or remove anything |
| The staff tool and the nightly clean-up | Read, close and delete tickets | Touch help pages, or rewrite a ticket's text or date |
| The nightly backup | Read the three tables | Change anything |
| A short job at install time | Create the tables | (it runs for a few seconds and stops) |

- **Why it matters most for the first row:** tickets hold students' addresses and, if they agreed, their conversations. If the chat service were ever taken over, the attacker could add tickets but not read the ones already stored.
- **What it does not do:** a taken-over service still sees each new ticket as it passes through.
- **A limit moved into the database:** at most 2,000 open tickets. The service used to be the only thing enforcing that; now the database refuses the 2,001st whoever sends it.
- **Shown by trying:** two test scripts log in as each program and attempt what it should not be able to do (`08-test-results.md` section 18). Decision D-036.

## The backup that leaves the PC (since 2026-11-29)

The database already exists three times inside the cluster. That protects against a machine failing. It does not protect against the PC being lost, or against a mistake, because a deleted table is deleted in all three copies at once. A backup is a separate copy from an earlier moment, kept somewhere else.

```
 03:15  old tickets deleted (90-day rule)
 03:30  a job writes a full copy of the database to a small encrypted volume     [in the cluster]
 04:30  Longhorn uploads that volume, still encrypted, keeping the last seven    [to Amazon S3, Stockholm]
```

- **What is sent:** the database only (help pages, their search data, tickets). Everything else is rebuilt by the build scripts.
- **Who can read it:** not Amazon. The volume is encrypted on our own machine before upload, with a key Amazon never sees.
- **Who can write to the bucket:** one login that can touch that bucket and nothing else in the account.
- **Cost:** a few cents a month from $100 of free credit. Nothing in the cloud is running, so there is nothing to forget to switch off.
- **Proved by:** a test that makes a backup, restores it from Amazon into a throwaway copy, and compares it with the live database (`08-test-results.md` section 17).
- **Choices and the alternatives:** decision D-035.

## Known weaknesses of this design

- One graphics card runs the model, so the model is a single point of failure and the limit on how many students can be answered at once. It also sits outside the cluster, on the PC itself, so none of the cluster's protections cover it. A production service needs several, or a hosted model as overflow.
- All of it runs on one PC, which is close to its memory limit with everything running (see `08-test-results.md` section 15).
- One storage machine holds the disks of all three Kubernetes machines (see "Where it runs").
- No login, so use cannot be limited to SHU students, and a ticket's contact address is whatever the student types.
- There is one backup, and it has conditions. Since 2026-11-29 a nightly copy of the database goes, encrypted, to Amazon S3, and a restore from it has been tested, both inside the running cluster (`08-test-results.md` section 17) and onto a cluster rebuilt from nothing (sections 24 and 26). It runs only on nights the cluster is on, and reading it needs an encryption key that today exists only on the PC.
- The full list is in `09-limitations-and-future.md`.
