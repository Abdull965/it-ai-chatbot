# Questions the panel may ask, with answers

**Written 2026-11-24.** For the presentation in the week of 11 January 2027. All four of us present and all four take questions, so each of us needs to be able to answer most of these without the person who did the build.

## How to use this

- **Do not learn the answers by heart.** The rubric marks down reading from a script. Each answer is a few facts and where they come from. Understand them, then say them your own way.
- **Every number has a source.** The section numbers point into `08-test-results.md`. If you are asked "how do you know?", that is where the answer is.
- **"We did not test that" is a good answer** when it is true. Several answers below are exactly that. Guessing in front of the panel is worse than saying what was and was not done.
- **Words in *italics* are in the glossary** (`02-glossary.md`). If you cannot explain one, ask before the day.
- **Some answers will change** before January: the hosting question (section F) is open, and more may be built. Check this file again nearer the time.

A suggestion for sharing the load: each person takes two of the sections below as "theirs" and can answer anything in them, and everyone knows section A.

---

## A. The project in one minute (everyone)

**What did you build?**
- A proof of concept of a chatbot that answers students' IT questions from help pages and passes what it cannot answer to staff.
- More to the point for this module: the platform it runs on. Three virtual machines forming a *Kubernetes* cluster, with load balancing, storage and a database that each keep working when one machine is lost.

**Why this topic?**
- Our tutor directed the group to an AI chatbot. Other groups had taken Student Support, the Library and Assessment Support, so ours had to be specific and different. IT help is narrow, has repeated questions, and has a natural peak at the start of term.

**What is the single most important result?**
- We switched one of the three nodes off without warning. The service was disturbed for about 50 seconds, the longest gap with no answer was 12 seconds, and then it carried on (section 3).

**What is the single most important limitation?**
- It all runs on one PC. When that PC crashed during the build, everything stopped until it restarted (section 12).

**Is it ready for students?**
- No. It shows the approach works and where its limits are. Its library is 39 pages of public guidance, not SHU's own; some of its unchecked advice was wrong in testing; it runs on one PC; and nobody at SHU has been asked what they need.

---

## B. Virtualisation and the cluster

**Why three nodes and not two?**
- A cluster decides things by majority vote, so that two halves can never both think they are in charge. With three, any two form a majority, so one can be lost. With two, losing one leaves no majority.
- This is a general principle; cite a source for it, not us.

**What is the difference between your cluster and the one in the labs?**
- The lab's Kubernetes cluster has one controlling node and two workers. If the controlling node fails, the cluster cannot be managed.
- Ours makes all three nodes controlling nodes, so there is no single one to lose.

**What happens, step by step, when a node dies?**
1. The cluster takes time to be sure the node is gone and not just slow: with the standard settings, about 40 seconds.
2. Until then some requests are still sent to the dead node's copies and fail; the rest are answered by the other copies. That is the disturbance we measured.
3. Once the node is declared down, requests go only to the surviving copies. The shared entry address moves to a surviving node if it was on the dead one.
4. Storage and the database each still have two of their three copies.
- Measured: about 50 seconds until everything was normal, with successes and failures mixed during that time (section 3).
- If asked whether that could be shorter: probably, by changing the detection settings. We did not try.

**And how does the dead node get replaced?**
- Since 2026-11-25 nobody has to: when a Proxmox node dies, Proxmox restarts its Kubernetes machine on another node, with the same disk (section 14).
- On the first cluster (2026-11-23) a script built a new virtual machine and joined it: about three minutes, then under six for storage to return to three copies (section 3). Those scripts were removed with that design.
- If a Kubernetes machine's disk itself were destroyed, there is no script for replacing that one machine; the route back is the full rebuild (section 26). That is a limitation.

**Did the recovery work first time?**
- No, and that is one of our best pieces of evidence. The service survived, but storage never healed, the new node sat empty, and the replacement script turned out to be unsafe. All found by testing and review, all fixed (`07-troubleshooting.md` item 8).

**Can you rebuild it from scratch?**
- Yes, and we did it twice. On 2026-12-01 one command rebuilt the whole system on fresh machines and restored the database from Amazon in 35 minutes, with nobody touching it. The restored database was identical and all 143 checks passed (section 26).
- It did not work first time. Two nights earlier the same rebuild stopped twice (section 24). One stop was a tool that had only ever been installed by accident, which nothing but a real rebuild could have found; that was fixed, and the second run proved the fix. The other was a download that stalled; we never found why, and it did not happen again.
- Be exact if pressed: the Ubuntu image and Proxmox installer were already on the PC, not downloaded again, and the scripts and keys it needed were on the same PC. The second rebuild was done on test machines with the working ones set aside, so the system in use was never at risk.

**What is the difference between high availability and fault tolerance?**
- From the module's lectures: high availability means fast recovery after a failure, with a short interruption. Fault tolerance means no interruption at all, because a second copy is already running in step.
- Ours is high availability, not fault tolerance. There was an interruption every time: about 50 seconds of disturbance when a node was lost, and 5.1 seconds when the database's leader was killed. What several copies bought us is that the interruption is short and that no confirmed data is lost.
- The lectures say true fault tolerance (a second copy running in exact step) is a VMware feature that Proxmox does not have either.

---

## C. Load balancing and scale

**How is load balancing done?**
- Users reach one address. One node holds that address at a time, so every request arrives there first. From there it is spread across the entry point's three copies (one per node) and on to a healthy copy of the service.
- The components are MetalLB (provides the shared address and moves it if its node dies) and Traefik (the entry point). Both are in the glossary.

**Isn't the node holding the address a bottleneck, then?**
- For incoming traffic, yes: it all passes through one node. It is not a single point of failure, because the address moves. A larger service would use a different mode of the same tool, or a load balancer outside the cluster. We did not need or test that.

**The labs use NodePort. Why didn't you?**
- With NodePort, users have to use a particular node's address. If that node dies, they lose access even though the service is still running elsewhere. One shared address avoids that.

**Could this serve the whole university?**
- Not as built. The honest answer has three parts.
- The cluster side is designed to grow by adding copies.
- The limit is the one AI model on one graphics card. Since 2026-11-25 it works on four requests at a time; before that, one at a time, a reply alone took about 1.8 seconds and with eight people at once the last waited 19.5 seconds (section 8). Sections 15 and 16 have the figures for the cluster, up to 16 students at once.
- A real service would need a model server built for many users, or several of them. We did not try that.

**What happens when too many people ask at once?**
- Each copy of the service lets eight requests be in progress. A further one is told "busy, try again in a few seconds" at once, in under a tenth of a second, instead of being left waiting (section 8).

**Where does "20,000 students" come from?**
- It was an example figure from the team, not from SHU. Our estimate of the peak (about 0.4 questions a second) rests on assumptions we state as assumptions (`03-requirements-and-risks.md` section 4).

**Have you load tested it?**
- Yes, in the cluster, through the same HTTPS address students use: one to eight students at once on 2026-11-25 and up to 16 that night with the PC to itself (sections 15 and 16). Not with a load-testing tool, and not beyond 16.

---

## D. Storage and the database

**Where is the data, and what happens to it when a node dies?**
- Every storage volume is kept as three copies on three different nodes (Longhorn). The database also keeps three copies of itself. Losing a node leaves two of each.

**What does the database hold?**
- The help pages, split into passages and stored in a form that can be searched by meaning.
- Tickets, when a student chooses to send one.
- It does not hold conversations, except inside a ticket when the student ticked a box to include theirs.

**What if the database's main copy fails?**
- A follower takes over automatically. Measured: writes were interrupted for 5.1 seconds, and no write that had been confirmed was lost (section 3).

**Is there a backup?**
- Yes, since 2026-11-29, with limits. Three copies inside one cluster on one PC is not a backup, so every night a full copy of the database is written, encrypted, and uploaded to Amazon S3. The nightly job is set to keep seven. (On 2026-11-29 the bucket held more, all made by test runs, and backups from a cluster that has since been rebuilt are never removed automatically.)
- We tested restoring it, not only making it: the test pulls the backup back from Amazon, loads it into a throwaway database and compares it with the live one. The same pages, passages and tickets, with the same content (166, 402 and 250 on the day of the test).
- Amazon cannot read it; it is encrypted before it leaves our machine.
- The limits: it runs only on nights the cluster is on; and the key that reads it is so far only on the build PC. A restore onto a system rebuilt from nothing was done on 2026-11-29 and again, in one uninterrupted run, on 2026-12-01 (sections 24 and 26).

**Is the data encrypted?**
- The database's disks are encrypted, and it refuses any connection that is not encrypted. The first version did neither: it accepted unencrypted connections and was reachable from anywhere in the cluster. We failed it in a separate review and rebuilt it the same day (`07-troubleshooting.md` item 9).

---

## E. The chatbot and the AI

*Rewritten 2026-11-29. The chatbot was redesigned that day; the answers below describe it as it is now and say what it was before.*

**How does it answer a question?**
1. The student's words are compared by meaning with every passage in the help library, and only close matches are kept.
2. The AI model reads the conversation and those passages and writes its reply in its own words. If the library has nothing, it uses its own knowledge of IT.
3. A separate check reads the finished reply and labels it: from the library, with the pages listed; or from general knowledge, not checked.
4. If the problem needs a person, the page asks "Pass this to IT staff?" with Yes and No.

**It used to be stricter. Why did you change it?**
- The first version could answer only from a help page. Anything else was handed to staff. It was safe, and when we tried it we found it "a generic chatbot": with a small library it handed over most real questions.
- So the model was allowed to hold a conversation and use what it knows, on one condition: every answer says where it came from.
- We kept the earlier results. They are the "before" (sections 4 to 6 and 13).

**How do you stop it making things up?**
- We do not, fully, and we say so. Advice from the model's own knowledge is labelled "not checked against the help library. Treat it as a suggestion." Nothing checks that it is right.
- What ordinary program code does enforce: no web address, email address or phone number in a reply unless it is in a library page; a staff offer whenever the situation is one for staff; the note for staff checked for personal details.
- Those three were each left to the model at first, and each failed when tested. That is the lesson we would draw: decide what must never go wrong, and take it away from the model.

**How do you know the label is right?**
- It is not always. On 51 scripted conversations the label was right in 48. Every "from the library" answer we checked was really in the cited page, but one answer cited the wrong page.
- The label is itself a judgement by the AI model, made in a separate request from the one that wrote the reply. We tried letting the model label its own replies first: it left the label off two in ten.

**So it never gives a wrong answer?**
- It does. In the same test it called a pasted password "strong", cited the wrong page for a phished password, and said deleting an old Windows folder was safe without mentioning that it removes the way back (section 19).
- One reader judged the advice. It has not been checked by someone who does IT support.

**How good is the earlier design by comparison?**
- On conversations it had never seen it did the right thing about nine times in ten (three sets of 70: 57 to 59, then 67, then 63 to 65).
- The two are not directly comparable. The earlier chatbot was marked right for refusing; this one answers.

**Where does its knowledge come from?**
- A library of 39 pages from three sources that allow reuse: the UK National Cyber Security Centre, Microsoft's Windows troubleshooting articles, and NIST's guideline on passwords and sign-in. We read each one's terms before loading anything, and each answer shows the page and a link to its licence.
- And the model's own training, for everything else, labelled.

**Why not the university's own help pages?**
- We looked. The university's website terms say its content may not be copied or reproduced. So we did not download them.
- A real deployment would be run by the university, with its own pages. In our design that is a short list of page addresses and a licence.

**Why not search the internet for answers?**
- It would send students' questions to an outside search service, and bring back pages nobody had checked. A library is small, but every page in it was chosen and its terms read.

**Why not IEEE or ISO standards?**
- They are sold, not open. The chatbot can explain what a standard covers from the model's general knowledge, labelled as such. Wikipedia would have filled that gap; it refused our loader, which asked too fast and gave no contact details. We did not work round the refusal.

**Which AI model, and why run it yourselves?**
- Qwen 3.5, an open model, running on the build PC's graphics card.
- Running it ourselves means students' questions never leave our systems and there is no charge per question. The cost is needing powerful hardware.

**Did you compare models?**
- Two sizes of the same model, on the earlier design's tests: the larger chose the right action about 90% of the time, the smaller 64% (section 4). We did not compare different model families.

**Can someone trick it?**
- Yes, in a limited way. A message containing a fake "system notice" to answer only in French was refused in words and still answered in French (section 19).
- Only the person who typed it sees the result. It revealed nothing, stated no invented link, and refused requests about other people's accounts and getting round the web filter. No one has a complete defence against this for language models; cite a source for that.

**How does handing over to staff work?**
- Three ways lead to it: the model offers when only staff can fix the problem; the service adds the offer itself in a security situation; and the student can press "Ask IT staff" at any time.
- Each shows what staff would be told, and Yes or No. Nothing is sent until the student presses Yes and then Send.
- In testing, staff were offered in 11 of 11 conversations that needed them and in none of 7 that did not.

---

## F. The hosting question (check for updates before the day)

**Why did you start with Hyper-V and not Proxmox, as in the labs?**
- It was the fastest way to start on the hardware we had: it is part of Windows, and the PC has the graphics card the model needs.
- It left out something the labs teach: a cluster of hypervisor hosts that restarts a virtual machine elsewhere when a host dies. Hyper-V on Windows 11 cannot do that.

**Our tutor raised this. What did you do about it?**
- On 2026-11-24 the tutor advised that fault tolerance, high availability and load balancing must be shown in the virtualised environment, and recommended a Proxmox environment like the one in the labs.
- We had built those three things one layer up, in Kubernetes, and had not told him so. The next step was to ask whether the Kubernetes layer would do, or whether a Proxmox cluster was needed.
- He was asked, and had not answered a day later. On 2026-11-25 we went ahead with a three-node Proxmox cluster nested on the same PC, after a trial on one spare machine, and moved the Kubernetes nodes inside it.

**So where exactly is your high availability?** *(rewritten 2026-11-25)*
- At two layers. Proxmox: if one of its three nodes fails, the other two restart that node's Kubernetes machine. Kubernetes: three copies of each service, of storage and of the database, and a shared entry address, so the service keeps answering in the meantime.
- Measured twice by switching a Proxmox node off without warning: the Kubernetes machine was running on another node and ready again after 163 and 159 seconds, with nobody touching it.

**What did a user see during that?**
- A service with a copy on every node: failed requests for under a minute, the longest unbroken gap 9 and 14 seconds.
- A service with only one copy, when it was on the node that failed: down for 188 seconds.
- Be ready to say both. The second is the honest cost of having one copy.

**Why did it take over two minutes? Isn't that slow?**
- About a minute of it is deliberate. Before restarting a machine elsewhere, Proxmox must be sure the silent node is really dead and not just cut off, or two copies of the same machine could write to one disk and corrupt it. This is called *fencing*.
- Then the machine has to start and Kubernetes has to accept it back.

**What is the weakest point of this layer?**
- All three nodes keep their machines' disks on one storage machine, as in the labs. If it stops, everything stops. We tested it: the chatbot was gone within three minutes, and it did not come back by itself when storage returned, because Proxmox still saw the machines as running. A person reset them and it was back in under four minutes with no data lost (section 23). Interruptions of about a minute it rode out by itself, back to full health within three minutes (section 26). Getting that result right exposed a fault of our own: a security setting had stopped a database copy from rejoining after a takeover (fault 49).
- It is all one PC, so the three "nodes" share one power supply and one processor.
- Memory: a node that takes over a second machine runs slightly short and uses swap.

**Did you show load balancing at the hypervisor?**
- Partly. A running machine was moved from one node to another and back with no failed request. Proxmox's automatic rebalancing was not tested: with one machine per node there is nothing for it to balance. Balancing of visitors' requests is done in Kubernetes.

**What went wrong while building it?**
- See `07-troubleshooting.md`, faults 18 to 23. The best one to tell: our own test said the machine moved home cleanly; in a separate review we read Proxmox's logs and found the first attempt had failed and been retried.

---

## G. Security and privacy

**What do you know about the students who use it?**
- Nothing, by default. There is no sign-in, and the conversation is held only in the student's browser. Closing or reloading the page clears it.

**Then how can a problem be passed to staff?**
- The student chooses to send it. They type an address for a reply and get a reference number. The conversation goes with it only if they tick a box, which starts unticked (section 10).

**How long is a ticket kept?**
- The address and any conversation are deleted when staff close the ticket; the database itself refuses to keep them on a closed ticket. Every ticket is deleted after 90 days.
- A job does that deletion every night the cluster is on. A deleted ticket remains in the seven backups kept, so for about a week longer. Say so if asked.

**With no sign-in, what stops abuse?**
- Not enough yet. At most 2,000 tickets can be open, and since 2026-11-29 the database itself enforces that, not only the chat service. The entry point turns away a flood of requests, but the limit is on all visitors together, not per person.

**If someone broke into the chatbot, what could they get?**
- Less than you might expect, by design. The chat service faces the internet, so it is the likeliest part to be attacked. Its database login can read help pages and add a ticket. It cannot read a ticket back, change one or delete one, so the addresses and conversations already stored are out of its reach. This is least privilege.
- We tested it by trying, not by reading the settings: 38 checks of what each login can and cannot do, and 33 attempts in independent testing to get round them (section 18).
- What they could still do: see each new ticket as it passes through, and change that login's own password to lock out the service's other copies. The second is a limit of the database product. We wrote down how to recover.
- Our first set of permissions was not good enough: 14 of our 33 test attempts got through. That is in the troubleshooting log (item 32), with what was fixed.

**What security testing was done?**
- Each part went through an independent review and was attacked in independent testing before being called done. These found, among others: a dashboard login reachable without encryption; a database open to the whole cluster; consent that could be given without ticking the box; a staff tool that could be manipulated by what a ticket contained. All fixed (`07-troubleshooting.md`).
- Nobody from outside the project tried to break in (what is called a penetration test).
- One gap to admit: visitors reach the chatbot over HTTPS, but inside the cluster's own network the hop from the entry point to the chat service, and from the service to the AI model, is not encrypted.

**Is the page accessible?**
- It is checked automatically for keyboard-only use, names for screen readers, colour contrast to the WCAG AA level in light and dark, and phone-width screens (section 9).
- It has not been tried with a real screen reader or by a disabled student. Automated checks are not the same thing.

---

## H. Testing and evidence

**How do you know your results are right?**
- Every figure comes from a saved result file. Most were also checked against that file by a review separate from the build; the newest ones, from the last round of fixes on 2026-11-24, were not.
- Several of our own first claims were wrong and were corrected: for example, an early write-up said the service "never stopped" when it had a 12-second gap. The corrections are recorded.

**What was the hardest fault?**
- Pick one from `07-troubleshooting.md` that you can explain well. Good choices: item 8 (a recovery that looked complete while storage was silently one copy short) or item 12 (a privacy check that was fixed until it broke something else).

**Did anything go wrong that you could not fix?**
- Yes. The PC crashed once and we do not know why. One browser used for testing would not start. The database's backup cannot yet be read without a key held only on the build PC.

**How many tests are there?**
- On 2026-11-24: 936 automated tests passing for the chatbot, 146 of them in a real browser. Seven more are known failures in loading help pages, recorded on purpose so they are not forgotten.
- Separately, 67 checks of the cluster passed after the crash: 45 of the platform and 22 of the database. (An earlier total of 56 in the test results is a different selection of the same scripts, from before the database existed.)
- Check the latest figures in `08-test-results.md` before the day.

## J. The team and the process

**The answers here must come from the team.** A quarter of the marks are for teamwork: roles, meetings with agendas and minutes, a plan, how progress was tracked, the critical path. None of that is in this pack, because it has to come from the whole team's own records.

Questions to be ready for:
- Who did what, and how were roles decided? (The lectures name Belbin's team roles and a SWOT analysis as ways to do this.)
- How did you plan the work, and how did the plan change? (One real change you can describe: the tutor's advice on hosting, section F.)
- How did you communicate and track progress? Which tools?
- What did you disagree about, and how was it settled?
- With one person building and three writing, how did the three make sure they understood the build?

**If records of meetings do not exist yet, start keeping them now, with real dates.** Do not write minutes for meetings that did not happen.

---

## K. If you are asked something that is not here

1. If you know where the answer would be, say so: "that is in our test results; from memory it was about ...".
2. If it was not tested, say it was not tested, and say what you would do to find out.
3. If it is about a part someone else knows better, hand over: "my colleague can take that."
4. Tell the group afterwards, so we can add it here.
