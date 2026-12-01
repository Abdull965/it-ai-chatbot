# Pictures for the report and slides

Chosen and captioned on 2026-12-01. Every picture here was taken from the running system, not drawn.

## The chat page as it is now (taken 2026-12-01 from `https://chat.eam.test`, the copies running in the cluster)

Taken by a script driving a real browser (Chromium); what was typed and what came back is saved in `notes/evidence/assets/2026-12-01-chat-page-pictures.json`. No request was sent to IT staff.

| File | What it shows | Good for |
|---|---|---|
| `2026-12-01-chat-1-library-answer-then-a-question.png` | A scam-text question answered from the help library: the blue label "Judged to be from the help library", and the page it came from with its licence. The next reply asks one question back before giving advice, so it carries no label. | How a reply is labelled and sourced; that the assistant asks before guessing |
| `2026-12-01-chat-2-staff-offer-yes-no.png` | A student says they typed their password into a phishing page. The reply gives the urgent step and offers IT staff; the page adds the Yes / No card, what staff would be told, and the line "IT staff reply by email". | The hand-over design: the assistant offers, only the student accepts |
| `2026-12-01-chat-3-staff-form.png` | The same card after "Yes, pass it on": the pilot notice, the email field, the unticked "include this conversation" box. Nothing is sent until "Send to IT staff" is pressed. | Privacy by default; the pilot notice |
| `2026-12-01-chat-4-reply-being-written-phone-dark.png` | A reply part-way through being written, with the writing mark and "Writing a reply…", at phone width in dark mode. | Replies shown as they are written; phone and dark-mode support |
| `2026-12-01-chat-5-finished-reply-phone-dark.png` | The same reply finished, with its label. | The pair to the picture above |

Worth knowing before using picture 2 or 3: the page credited under that reply is NCSC's "Sextortion emails" page. The advice shown (change the password from a trusted device) is sound, but that is not the page a reader would expect. It is a real example of a known limit: the label says where the advice was found, and the search does not always find the most fitting page. The reply also shows a second known fault: it says "do not share your new password with anyone, including me" although the student typed no password.

In `drafts/`: six more of a reply arriving and finished (light and dark, 390 and 900 wide), taken 2026-11-29 with the same page look. Use them if a different size is wanted.

## The platform

| File | What it shows | Good for |
|---|---|---|
| `01-three-vms-and-cluster-nodes.webp` | The first cluster, 2026-11-23: three virtual machines in Hyper-V and the three Kubernetes nodes they form. | The starting point. **It predates the Proxmox layer** added on 2026-11-25, so it does not show the current design |
| `2026-11-23-node-loss-1-before.jpg`, `-2-k3s-3-off.jpg`, `-3-k3s-3-replaced.jpg` | A node switched off and replaced on the first cluster. | The first failure test (section 3 of `08-test-results.md`). Also before Proxmox |

## Earlier design, kept for the "how it changed" story

`earlier-design/` holds pictures of the chat page before 2026-11-29: the strict chatbot of 2026-11-24 (answer from a page or hand over), and the first conversational version of 2026-11-29 with the older page look (boxed replies); some of those still cite the GNOME help pages that were replaced the same day. Do not present these as the current system. They are useful side by side with the pictures above to show the redesign (D-037, D-038, D-039).

## Pictures that do not exist yet

These need someone signed in at the PC, and we have not taken them yet:

- The Proxmox web page showing the three nodes and the three Kubernetes machines (`https://10.50.0.21:8006`, user `root`, password in `%USERPROFILE%\.eam\pve-root-password`).
- A Grafana dashboard (`https://grafana.eam.test`, password in `%USERPROFILE%\.eam\grafana-admin-password`).
- The Amazon S3 bucket listing its backups.
- A photo or screen recording of a power-cut test.

The cluster must be running for the first two (`infra\proxmox\Start-Cluster.ps1`).
