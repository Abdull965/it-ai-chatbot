# Research notes — EAM group project

Notes distilled from the module's materials. The materials themselves (the folder `Reference/`) belong to the university and are not in this repository.

| File | What it holds |
|---|---|
| [01-assignment-brief.md](01-assignment-brief.md) | Deliverables, deadlines, rules, licence constraints |
| [02-marking-rubric.md](02-marking-rubric.md) | The five criteria, weightings, and what a distinction needs |
| [03-lecture-notes.md](03-lecture-notes.md) | L1–L10 condensed: concepts and vocabulary the markers expect |
| [04-lab-environment.md](04-lab-environment.md) | Cantor lab topology, cloud credits, hardware constraints |
| [05-project-options.md](05-project-options.md) | Candidate projects and requirement sketches; the choice was settled on 2026-11-23 |
| [06-open-questions.md](06-open-questions.md) | Things only the team or tutors can answer |
| [07-chatbot-requirements.md](07-chatbot-requirements.md) | Requirements draft for the chosen project, an IT service desk chatbot |
| [08-stack-plan.md](08-stack-plan.md) | Proposed software stack with alternatives, and the 22-day schedule |

## Source files and how they were read

Read on 2026-11-23. Text was extracted from the Office files' XML (slide text, tables, speaker notes).

- `Enterprise_Applications_Management-AssignmentBrief-2026-27(1).docx` — full text, including the rubric table.
- `L1`–`L7`, `L9`, `L10` `.pptx` — slide text and speaker notes. **There is no L8** in the folder (L9 says the following week is "Introduction in Azure", so the cloud lecture is probably the missing one).
- `Project Planning & Management and Team Building.ppt` — legacy binary format; text recovered by string extraction, so ordering is approximate.

**Not read:** images and diagrams embedded in the slides (10–33 per deck). Topology diagrams were reconstructed from text labels only. If a diagram matters, open the slide and check.

**Inconsistencies in the sources** (slides are reused across years):
- Proposal deadline: brief says Fri 9 Oct 2026; L1 says Thu 15 Oct 2026. Both have passed.
- Lab hypervisor: L1 lists Hyper-V labs; L3–L7 describe a Proxmox cluster. Decks are still titled "VMware" but say "you will implement this in Proxmox".
- Group size: "4 people" and "strictly 3–4 members".
- Presentation: brief says to teaching staff and tutorial group; L1 notes say via Microsoft Teams to a panel, each presenter scored individually.
