# AI chatbot — requirements draft

Status: first draft for discussion, 2026-11-23, kept as written. The requirements as they stand are in `report-pack/03-requirements-and-risks.md`. Items marked (?) depend on answers from the team.

## The framing that scores

The module assesses the **infrastructure that delivers an enterprise application**, not the application's cleverness. So the project is best described as "a resilient, containerised platform delivering an AI chatbot service for SHU". The chatbot supplies the organisational need; the platform supplies the implementation marks.

## Open scope decisions

1. **Purpose and audience (?)** — must be specific, and distinct from what other groups have taken (reported by me 2026-11-23): **Student Support AI Chatbot, SHU Library Chatbot, AI Assessment Support Chatbot.** Avoid those and anything that reads as a rename of them.
   **Chosen 2026-11-23 (D-006): IT service desk chatbot for students.** Scope: Wi-Fi and eduroam, account and multi-factor sign-in, university software access, printing. Answers are step-by-step troubleshooting from SHU's public IT help pages. When it cannot help it collects the details and hands over to the human service desk (a simple ticket record in the PoC). Out of scope: wellbeing, finance, academic or library questions, which belong to other groups' topics.
   Candidates that were considered:
   - **Clearing and admissions enquiry chatbot** (recommended): answers applicants' questions on courses, entry requirements and the Clearing process. Demand is a sharp, predictable peak around results day, which gives load balancing, scaling and a cloud overflow or failover site a real job (the L4 ticket-sales scenario). Information only; it never makes or implies an offer.
   - **IT service desk chatbot**: Wi-Fi, multi-factor sign-in, AppsAnywhere, printing. Easiest route to talking with SHU technical staff. Closest to "Student Support", so needs careful scoping.
   - **Placement and careers chatbot**: placement-year process and deadlines.
   - **Accommodation and campus chatbot**: halls, moving in, campus facilities.
   - **IT operations runbook assistant for technicians**: internal documents, which best justifies keeping the model on-premises, but needs sample content written.
2. **Where the language model runs (?)** — the largest technical decision:
   - Self-hosted open model on lab or team hardware: strongest privacy and "beyond the lab" story; slow without a GPU, and nested virtualisation makes it slower.
   - Cloud model API (for example through AWS): fast and cheap per query at PoC volumes; sends queries off-site; may be blocked in a restricted student AWS account.
   - Both, with the self-hosted model as default and the cloud model as a measured comparison: best for the "evaluate alternatives" marks, most work.
3. **Knowledge source** — retrieval over a fixed set of public SHU web pages and documents (retrieval-augmented generation) rather than training or fine-tuning a model. Answers cite their source page.

## Engineering principles (from me, 2026-11-23)

Not final requirements, but the standards the software is built to. In short: modular with no god files; scalable and maintainable; easy to add features; tested at every level including Playwright end-to-end and regression tests; strong security and encryption; edge cases handled deliberately; small, readable, working code; comments and docs in a human voice.

On retrieval (RAG): I describe it as something that may be enabled when the model architecture is upgraded, for accuracy and custom documentation. So retrieval is a **pluggable module behind an interface**, not something wired through the whole application. **Decided 2026-11-23 (D-008): retrieval is in the first working version**, built as that module.

## Requirements added by me on 2026-11-23

- **Private sessions (the main goal):** the chatbot serves many students, and each student's session is exclusive to that student. Design and reasoning in `report-pack/05-architecture.md`; decision D-018.
- **Tool calling with very high accuracy:** measured on a fixed test set, target 95% (D-016).
- **Model:** Qwen 3.5 (D-013).
- **Pilot data:** public IT help content from the internet first, SHU's public IT pages later (D-017).

## Functional requirements (draft)

Must:
- Web chat interface reachable from a browser on the lab network.
- Answers grounded in an indexed set of public SHU content, with the source shown. *(Changed 2026-11-29, D-037 and D-038: answers come from a library of openly licensed pages where it has one, with the source shown, and otherwise from the model's own knowledge, labelled as unchecked. SHU's own content was not used: its terms forbid copying.)*
- Says it does not know when the content does not cover the question, and points to a human contact.
- An ingestion process that loads and re-indexes the content.

Should:
- Sign-in against the lab Active Directory domain (`cantor.shu`).
- Conversation context within a session.
- Admin view of usage and unanswered questions.

Could:
- Feedback buttons on answers.
- Hand-off to a human channel.
- Integration with Microsoft Teams.

Won't (for the PoC):
- Access to personal student records.
- Fine-tuning a model.
- Production-scale load.

## Non-functional requirements (draft)

- **Resilience:** the service survives the loss of one node; recovery time measured and reported. This is the LO2 evidence.
- **Scalability (my requirement, 2026-11-23): designed for a university-sized population, for example 20,000 students.** The PoC on one PC cannot serve that population and must not claim to. It must (a) be built so every tier can grow by adding copies, (b) show automatic scaling under a load test, (c) measure what one node and one GPU can serve, and (d) turn that into a capacity plan for SHU.
  - Working estimate, **assumptions to be replaced with SHU service desk figures**: 20,000 students; on a peak day 10% use it (2,000 sessions) at about 5 questions each, so 10,000 questions a day; 15% of those in the busiest hour is 1,500 an hour, about 0.4 a second, with bursts of perhaps three times that (about 1.2 a second). If an answer takes 5 to 10 seconds to generate, that is roughly 4 to 12 answers being generated at once at peak.
  - So 20,000 students does not mean 20,000 simultaneous users. The web and API tiers are cheap to scale; the limiting resource is the language model on the GPU.
  - Design responses: autoscaling of the web and API tiers; a model gateway so more model servers (or a cloud model) can be added behind one address; caching of repeated questions, since IT questions repeat heavily; queueing and rate limits so overload degrades gracefully; AWS as overflow capacity as well as backup.
- **Performance:** a stated response-time target, measured. Realistic targets depend on the model hosting choice.
- **Security:** TLS, least-privilege access, network segmentation between components, secrets not stored in plain text, container images from trusted sources. Addresses the risks raised in L10.
- **Data protection:** no personal data in the knowledge base; a stated position on what chat content is stored and for how long; UK GDPR considered.
- **Accuracy and safety:** a small test set of questions with expected answers, scored before and after changes.
- **Tolerance of a slow start (found in platform testing, 2026-11-23):** the first connection to a service created moments ago can hang for many seconds. Every call between the chatbot's services uses a short connection timeout and retries, and a service only reports itself ready once it can reach what it depends on.
- **Observability:** metrics, dashboards and at least one alert (counter, threshold, time period, action — the L7 model).
- **Repeatability:** the build is defined in files and can be redeployed.
- **Licensing:** open source, Microsoft evaluation, or trials of 60 days or more.

## Likely components (to be confirmed in stack planning)

Chat web front end; API service that orchestrates retrieval and the model call; vector store; model server or cloud model endpoint; ingestion job; ingress and load balancer; monitoring stack. All containerised on Kubernetes on the Proxmox cluster.

## Alternatives the report should weigh

- Buy rather than build: Microsoft Copilot Studio, AWS managed chatbot services, commercial student-support chatbots.
- Open-source frameworks: Rasa (intent-based), or an off-the-shelf chat interface for local models.
- Hosting: VMs only, Docker on one host, Kubernetes on-premises, managed cloud Kubernetes.
- Model: self-hosted open model against a cloud API.

## Main risks

| Risk | Why | Mitigation idea |
|---|---|---|
| ~~Model too slow~~ (resolved 2026-11-23) | Build host has an RTX 5090 with 32 GB VRAM | Self-host the model on the GPU |
| Single physical host | Whole PoC on one PC | State it; test node failure at VM level; cloud backup or standby as the off-site element |
| One person holds all technical knowledge | Team split: one person building, three writing | Report pack, walkthrough sessions, Q&A prep for all four |
| Time | 22 days from 2026-11-23 | Fix scope early; platform first, features after |
| Shared lab machines | Limited guaranteed access | Do what can be done off-lab on team hardware |
| Wrong or invented answers | Language models do this | Retrieval with citations, refusal behaviour, test set |
| Cloud credit runs out | $50 per member | Cloud for one small job only; shut down after use |
| Evidence gaps | 70% of marks are process and analysis | Capture minutes, decisions and faults as they happen |

## Questions for SHU staff (the distinction-band item)

- How do students currently get answers to IT or support questions, and where are the bottlenecks?
- What would SHU require before a chatbot could be put in front of students (data protection, accessibility, approval)?
- Where would such a service be hosted in SHU's real infrastructure?
- How would it authenticate users?
