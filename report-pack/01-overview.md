# What we are building

**Status:** the topic was settled on 2026-11-23 (decision D-006) and the system described here is built. "How it works" was rewritten on 2026-11-29 for the redesigned chatbot; other parts date from 2026-11-23.

## In one paragraph

We are building a proof of concept of an AI chatbot service for Sheffield Hallam University. The point of the project, for this module, is less the chatbot itself and more the **platform that keeps it running**: it is built so that if part of the system fails, the chatbot stays available, and so that it can cope with more users by adding capacity.

## The topic

Our tutor directed us to build an AI chatbot. It has to be specific, and different from other groups' projects (Student Support, SHU Library, Assessment Support).

Chosen on 2026-11-23: an **IT service desk chatbot for students**. It helps with IT problems such as Wi-Fi, signing in, a laptop that will not start, a suspicious email or a lost device. It talks the problem through with the student, answers from a library of IT and security guidance where it can and from the AI model's own knowledge where it cannot, and says which it is. When a person is needed it writes down the details and asks the student whether to pass them to the IT service desk.

It is deliberately limited to IT. Wellbeing, finance, library and assessment questions are out of scope, which keeps it distinct from the other groups. Demand for IT help surges at the start of term and around deadlines, which is a real reason to need a system that scales and stays up.

## How it works, without the jargon

1. Someone types a problem into a web page.
2. The system searches a library of IT help that we loaded in advance and finds the most relevant passages. The library is 39 pages from three public sources that allow reuse: the UK's National Cyber Security Centre, Microsoft's Windows troubleshooting articles, and the US standards body NIST. (The university's own help pages are not in it: its website terms forbid copying them.)
3. An AI language model replies in its own words, the way a person on a help desk would: it asks what it needs to know, gives a step or two, and asks what happened.
4. Under each answer the page says where it came from: the library, with the pages listed, or the model's general knowledge, marked as not checked.
5. When only staff can fix the problem, or nothing has worked, the chatbot asks "Pass this to IT staff?" and the student answers Yes or No. A button to ask for staff is always there.

*Steps 3 to 5 changed on 2026-11-29. The first version could answer only from a help page and otherwise handed over; we tried it and found it too rigid to be useful. Both versions were measured (`08-test-results.md`).*

Finding passages first (step 2) is what ties an answer to a real, named source. Saying so under the answer (step 4) is what lets a student tell a sourced answer from the model's best guess.

## What it runs on

| Layer | Plain description | Module topic |
|---|---|---|
| One powerful PC | The physical hardware, owned by a team member. It has a high-end graphics card, which is what runs the AI model quickly. | — |
| Virtual machines, in two layers | Three Proxmox nodes and a storage machine run inside that one PC; the Proxmox nodes form a cluster, and each runs one of the three machines Kubernetes uses. If a Proxmox node fails, its machine is restarted on another. | Virtualisation |
| Kubernetes | Software that runs the chatbot's parts across those virtual machines and automatically restarts them elsewhere if one machine fails. | Containers and orchestration |
| The chatbot | The web page and the service behind it, packaged as one container and run as three copies; the database runs beside it as three copies of its own. | Containers |
| Amazon Web Services | A nightly encrypted copy of the database, off-site, so its data survives if the PC itself is lost. | Cloud |

## Why this design fits the assignment

- It uses all three of the module's subject areas: virtualisation, containers and cloud.
- It goes beyond the lab exercises, which the marking scheme rewards.
- It can demonstrate **resilience** (learning outcome 2) with a simple test: switch off one virtual machine and measure how long the chatbot is affected.
- The AI model runs on our own hardware, so questions are not sent to an outside company. That matters for a university handling enquiries.

## Known weakness, stated honestly

Everything on site runs on a single PC. If that PC fails, so does the on-site system. A real SHU deployment would use several physical servers. The cloud copy is our answer to this within a proof of concept, and it belongs in the critical evaluation.
