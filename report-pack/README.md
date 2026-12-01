# Report pack — start here

For the three team members writing the report and slides. You do not need to read anything else in this project folder unless you want to.

This pack gives you facts, evidence and explanations in plain language. It is source material, not report text: the wording of the report is yours.

**Status on 2026-12-01:** the platform (Kubernetes inside a Proxmox cluster), the chatbot, its web page, hand-over tickets and the off-site backup are built, run in the cluster, and have been tested, including a full rebuild from nothing with the data restored. Every file below exists. What this pack cannot supply is listed below under "Things this pack cannot give you": above all, evidence of how the team worked, contact with SHU staff, and checked references.

## What is in here

| File | What it gives you | Status |
|---|---|---|
| [01-overview.md](01-overview.md) | What we are building and why, in plain language | Topic settled; "How it works" rewritten 2026-11-29 for the redesigned chatbot. Other parts date from 2026-11-23 |
| [02-glossary.md](02-glossary.md) | Every technical term you will meet, explained | Ready; extended 2026-11-24 with the products and terms from the build |
| [03-requirements-and-risks.md](03-requirements-and-risks.md) | What SHU needs, the risks, how the design answers them | Written 2026-11-24. **No SHU staff have been asked yet**; the questions to ask are in its section 6; brought up to date 2026-11-25 (hypervisor layer, chatbot in the cluster, new risks for memory and the storage machine) |
| [04-alternatives.md](04-alternatives.md) | Each major choice, what else was considered, why we chose it | Written 2026-11-24. Section 3b added 2026-11-29: how strictly to hold the AI model, and where its knowledge comes from. **Contains no checked references**: its section 4 says what you need to find |
| [05-architecture.md](05-architecture.md) | How the chatbot is put together, where it runs (two layers of virtual machines), the main choices and why, and how each student's session is kept private | Brought up to date 2026-11-25 with what was actually built; **chatbot sections rewritten 2026-11-29** for the redesign (how a reply is made, the help library, who may do what in the database, the backup) |
| [06-build-log.md](06-build-log.md) | What was installed and configured, in order | Started 2026-11-23; entry for 2026-11-29 added (eight pieces of work, one table); entry for 2026-11-30 and 2026-12-01 added |
| [07-troubleshooting.md](07-troubleshooting.md) | Problems hit, how they were diagnosed and fixed | Written 2026-11-24: 17 faults, with a one-page summary table. Faults 18 to 26 added 2026-11-25 (the Proxmox layer, and putting the chatbot into the cluster); 27 to 36 added 2026-11-29 (night tests, the database operator, the backup, database logins, the chatbot redesign and its library); 37 to 41 the same day (replies shown as they are written, a nightly job, and an attempt to fix the model's wording that was measured and undone); 42 to 45 from the night of 2026-11-29 (the start script, two stops in the rebuild, and what Proxmox could not see after a storage power cut); 46 to 49 from checking that night's work (a restore that would have picked the wrong backup, a wrong figure, a start-script fault, and a security setting that stopped the database healing after a takeover) |
| [08-test-results.md](08-test-results.md) | Failover, scaling, speed and answer-accuracy results with the method used | Platform, node loss, power-off recovery, tool calling, search, three unseen accuracy sets, response time of the web service, the chat page in a browser, hand-over tickets, a second review, recovery from a host crash, and a second check on search results measured on two new unseen sets (2026-11-24); section 14 added 2026-11-25: the Proxmox layer, two power cuts to a Proxmox node and a full restart; section 15: the chatbot running inside the cluster (its protections, restarts, a database takeover, answers, one to eight students at once, and a node lost while it was answering); section 16: night tests with the PC to itself (load to 16 students, power cuts under use, and the retest after the database operator fix); section 17 (2026-11-29): the off-site backup and a restore from it; section 18: what each database login can and cannot do, and 33 attempts to get round it; section 19: the redesigned, conversational chatbot and its new library, measured on 51 scripted conversations; section 20: replies shown as they are written (how much sooner the first words appear, and whether the safety check still holds); section 21: a second measurement on 52 unseen conversations written for independent testing, and what happened when its faults were tackled by rewording the instructions; sections 22 to 24 (night of 2026-11-29): each conversation set run five more times, a power cut to the storage machine, and every machine deleted, rebuilt and restored from Amazon; section 25: a third unseen set of conversations; section 26 (2026-12-01): the rebuild again in one uninterrupted run of 35 minutes, shorter storage power cuts, and the first night's open items closed. **Sections 4 to 6 and 13 describe the earlier chatbot and are marked so** |
| [09-limitations-and-future.md](09-limitations-and-future.md) | What the proof of concept does not do; what SHU would need for real use | Written 2026-11-24; limit 1.2 rewritten 2026-11-25 now that Proxmox is in place; limit 1.3 (load), limits 1.4 and 1.5 (unchecked advice; a small generic library) and the resilience and security rows rewritten 2026-11-29. "The project itself", "Could still be done" and the points for the conclusion brought up to date 2026-12-01 |
| [11-ft-ha-lb.md](11-ft-ha-lb.md) | Which layer provides fault tolerance, high availability and load balancing, with the evidence and the gaps. The tutor asked for exactly this | Written 2026-11-26. One claim about Proxmox is marked as unchecked |
| [10-questions-and-answers.md](10-questions-and-answers.md) | Questions the panel may ask, with answers, for all four presenters | Written 2026-11-24. **Section E (the chatbot and the AI) rewritten 2026-11-29**; section G has a new answer on a break-in. Section F (hosting) may change; section J (teamwork) is yours to fill |
| `screenshots/` | Pictures for slides, with a caption for each in its own README | Chosen and captioned 2026-12-01: five current pictures of the chat page; platform pictures from 2026-11-23 (before Proxmox); older page designs kept in `earlier-design/`. Proxmox, Grafana and Amazon pictures still need taking by someone signed in |

## Which file feeds which part of the report

The report is about 2,000 words (1,800 to 2,200). The word counts below are a suggested split, not a rule.

| Report section | Suggested words | Marking criterion | Use |
|---|---|---|---|
| Executive summary | 150 | Presentation and report (15%) | 01 |
| Introduction | 150 | — | 01 |
| Team process | 400 | Teambuilding (25%) | **Your own records**: meetings, minutes, roles, plan, Gantt chart, critical path |
| Requirements, risks, alternatives | 350 | Requirements analysis (15%) | 03, 04 |
| Implementation | 450 | Implementation (30%) | 05, 06, 07 |
| Evaluation and conclusion | 300 | Conclusions (15%) | 08, 09 |
| Recommendations | 150 | Conclusions (15%) | 09 |
| Bibliography | not counted | Presentation and report | 04 section 4 says what kinds of source to find; none are supplied or checked |

The brief also requires a table of contents, and every opinion or decision backed by a reference.

## Things this pack cannot give you

- **Team process evidence.** A quarter of the marks. Meeting agendas and minutes, role allocation, the task plan and how progress was tracked must come from the whole group and must be real. Start recording now if this has not been happening.
- **Contact with SHU staff.** The top band for requirements asks for it. Someone needs to ask a member of SHU staff about the need this chatbot addresses and note what they said.
- **Your peer and self assessment.** Individual and confidential.

## Deadlines

- Report, slides and peer assessment uploaded: **Tue 15 Dec 2026, 15:00**.
- Target for the build being finished and this pack complete: about **8 Dec 2026**.
- Presentation delivered: week of 11 Jan 2027. All four of us speak and take questions.

## If something here is unclear

Tell the group. If a term is not in the glossary or an explanation does not make sense, that is a gap in this pack, and fixing it also prepares everyone for the Q&A.
