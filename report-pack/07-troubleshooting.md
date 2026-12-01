# Troubleshooting log

**Written 2026-11-24.** For the "Implementation" part of the report and for the presentation. The rubric asks for "evidence of troubleshooting and remedial action", and treats having none as a reason to fail the criterion.

Every entry is a real fault that happened during the build, with what was seen, how the cause was found, and what was done. Nothing here was invented or tidied up afterwards. The full records, with exact commands and output files, are in `notes/evidence/2026-11-23.md` and `notes/evidence/2026-11-24.md`; the file names given under "Evidence" are in `notes/evidence/assets/` unless they say otherwise.

**How to use this.** You will not have room for all of it in 2,000 words. Pick two or three for the report (the starred ones tell the best story), keep the table at the end for an appendix or a slide, and know the rest in case the panel asks.

Terms in *italics* are in the glossary (`02-glossary.md`).

---

## Part 1: Faults in the platform

### 1. The virtual network could not be created ★

- **Seen:** creating the cluster's private network in Hyper-V failed with "Cannot create a file when that file already exists".
- **Finding the cause:** nothing with that name existed, so the message was misleading. We listed what else on the PC touches networking: a VPN program was running three services and three network adapters of its own. Four causes were considered (Hyper-V not settled after being switched on, a half-made network, the VPN's drivers, a fault in the preview version of Windows).
- **Fix:** the VPN's services were stopped and the same script was run again without restarting the PC. It worked.
- **How sure are we:** one failure with the VPN running and one success with it stopped. Strong evidence, not proof.
- **Lesson for the report:** other software on a host can break virtualisation. A real host would be a dedicated server.
- **Evidence:** screenshots `2026-11-23-vmswitch-create-failed.png` and `2026-11-23-vmswitch-created.png`.

### 2. A storage install was left half-finished by how a script was run

- **Seen:** the storage system (*Longhorn*) stopped installing at a harmless warning and was left in a "pending" state with nothing running.
- **Cause:** not the storage system. The script had been started in a way that makes Windows PowerShell treat warnings as errors.
- **Fix:** the half-install was removed and the script run again the normal way. The rule "never run these scripts that way" is now a rule of the project.

### 3. The dashboard's login page was reachable without encryption ★

- **Seen:** found by both independent checks. The monitoring dashboard answered on the unencrypted port as well as the encrypted one, so an administrator's password could have crossed the network in clear.
- **Cause:** the entry point listened on both ports and nothing redirected one to the other.
- **Fix:** everything arriving unencrypted is now redirected to *HTTPS*. A test checks it and went from fail to pass.
- **Lesson:** it had not been noticed. It was caught by a separate review, which is why every piece of work here gets one.

### 4. A hidden single point of failure in a "highly available" cluster ★

- **Seen:** found in our testing. The cluster had three nodes, but the entry point and the internal name lookup each ran as a single copy, both on the same node. Losing that one node would have cut off every site.
- **Fix:** both now run three copies, one per node, with a rule that keeps them spread.
- **A second fault inside the fix:** after the rule was added, two copies still landed on one node during an update, because old and new copies were being counted together. The rule was corrected to count only copies of the same version.
- **Lesson:** three machines is not the same as no single point of failure. You have to look at what actually runs where.

### 5. The first connection to a brand-new service hangs

- **Seen:** in test after test, the very first request to a service created seconds earlier failed, and every later one worked.
- **First diagnosis, which was wrong:** it looked like a name-lookup problem, and the log said so.
- **Finding the real cause:** our testing separated the two. Name lookups alone: 36 of 36 answered. A first web request straight after the service was created: failed 4 of 4, even when using the address directly with no name involved. Waiting three seconds first: 0 failures in 120.
- **Cause:** the first connection is opened before that node has finished writing its routing rules for the new service, and that connection stays stuck for its whole life.
- **What was done:** the platform itself was left alone. The test now waits until the service is reachable, and it became a design rule for the chatbot: short connection time limits with a retry, not one long wait.
- **Lesson:** the first explanation was plausible and wrong. It was only corrected by testing each possibility separately.

### 6. The build script stopped inside a test that was passing

- **Seen:** after a complete rebuild, the build reported "FAILED" with a certificate error.
- **Cause:** that error was expected. One test deliberately asks for a site that does not exist and checks it is refused. The build script treated the expected refusal as a failure.
- **Fix:** tests now report their own result instead of being stopped by the build script.

### 7. A fault that only a rebuild could find

- **Seen:** while preparing to delete everything and rebuild from the scripts, the cluster install script turned out to depend on the nodes having been contacted by hand at least once. On freshly made nodes it would have refused to connect.
- **Fix:** corrected before the rebuild. The rebuild then ran unattended in 15 minutes 30 seconds.
- **Lesson:** "it works" and "it can be built again from nothing" are different claims. Only the second was tested by doing it.

### 8. Losing a node: the service survived, the recovery did not ★★

This is the best troubleshooting story in the project, because the headline result looked like a success and four faults were hiding behind it.

- **What was done:** one node was switched off without warning while a script requested two sites once a second.
- **Headline result:** about 50 seconds of disturbance (the longest gap with no answer was 12 seconds), then normal service, including while a replacement node was built.
- **Fault A, storage never healed:** twenty minutes later every storage volume still had two copies, not three. The storage system had kept its record of the dead node's disk and would not use the new one. Fixed by hand on the live cluster, then the replacement script was changed to clear those records first.
- **Fault B, the fix was refused:** on the second run the storage system would not forget a node that was still marked as available. The script now marks it unavailable first. With that, storage returned to three copies by itself in 5 minutes 46 seconds.
- **Fault C, the new node sat empty:** the test suite then failed two checks. Kubernetes does not move running copies back when a node returns, so the entry point and name lookup were doubled up on the old nodes. A new script moves one copy at a time onto the empty node.
- **Fault D, the replacement script was dangerous:** our review failed the work outright. Pointed at a healthy node by mistake, the script would have removed a second member and taken the whole cluster down. It now refuses unless the node really is down and the other two are healthy.
- **A reporting error, corrected:** the first write-up said "about a quarter of requests failed" and that the service "never stopped". Both were wrong and we caught them in review. The figures in `08-test-results.md` are the corrected ones.
- **Evidence:** `node-loss-2026-11-23-1817.csv`, `node-loss-2026-11-23-1848.csv`; screenshots `2026-11-23-node-loss-1-before.jpg`, `-2-k3s-3-off.jpg`, `-3-k3s-3-replaced.jpg` (copies in `report-pack/screenshots/`).

### 9. The database was not safe for student data as first built ★

- **Seen:** our review failed it. It accepted unencrypted logins, could be reached from anywhere in the cluster, and was not encrypted on disk.
- **Fix:** rebuilt the same day. Unencrypted connections are refused, its disks are encrypted, and inside the cluster only programs labelled as the chatbot can reach it.
- **Open at the time, closed since:** it had no backup (a nightly encrypted backup to Amazon was added on 2026-11-29), and the chatbot reached the database from the build PC through a developer's tunnel (it has run inside the cluster since 2026-11-25).

### 10. The whole PC crashed ★

- **Seen:** on 2026-11-24 at 11:22 the build PC stopped with a Windows blue screen and restarted, with three virtual machines, the AI model and a test run all in progress.
- **Finding the cause:** Windows' own log was read, not guessed at. It shows a crash (stop code 0x4E, a memory-management fault) and no request from any person or program to restart. The usual causes are a faulty driver or faulty memory. Several programs that reach hardware directly were running, on a preview version of Windows. **The cause has not been established**; that would need the crash file analysed with tools that are not installed.
- **What it did:** no project file was damaged. The cluster recovered by itself in about four minutes and passed 67 of 67 checks afterwards.
- **Lesson:** this is the project's main limitation shown for real. Three virtual machines on one PC all stop together. See `08-test-results.md` section 12.

---

## Part 2: Faults in the chatbot

### 11. The chatbot could write instructions with no help page behind them ★

- **The rule we wanted:** if the search finds no relevant help page, the chatbot must not make up an answer.
- **First attempt:** a check that tried to recognise invented steps by their wording. Our testing showed it missed some.
- **Second attempt:** with nothing found, the model was no longer allowed to write an answer, only to choose an action: search again, hand over to staff, decline, or ask one question.
- **The hole in the second attempt:** the "ask one question" action still took its wording from the model, checked only for being one line ending in "?". "Have you tried opening Settings and resetting the adapter?" went straight through.
- **Third attempt:** the model now only chooses *what* to ask about, from four options. The service supplies the words.
- **Lesson:** a rule that depends on spotting bad text will always have gaps. Removing the model's ability to write there at all is what closed it.

### 12. A privacy check that was too weak, then too strong ★★

A good example of a fix making a new fault, caught only because the fixes were reviewed too.

- **Round 1, too weak:** the check that keeps personal details out of tickets missed common spellings, such as "jo.bloggs at shu.ac.uk" or "my pw is ...".
- **Round 2, too strong:** it was widened. It then refused ordinary sentences: "My password is not accepted", "error 500 at login.example.com", dates, a network card's address. On the list used in our testing, 10 of 45 ordinary sentences were wrongly refused.
- **The real cost:** in the accuracy test, the model correctly offered to hand a student's account problem to staff. Its summary said "password is not working". The check read that as a written-out password and refused it, twice. The student got "sorry, I could not work out how to help".
- **Round 3:** the patterns were rewritten against both lists. Ordinary sentences wrongly refused: 0 of 45. Awkwardly written personal details caught: 40 of 45, up from 27.
- **Lesson:** protecting privacy by losing the student their route to a person is the wrong trade. Both kinds of mistake have to be measured.

### 13. Agreement to share a conversation could be given without a tick

- **Seen:** found in our testing on the real service. The conversation is only stored with a ticket if the student ticks a box. But a program sending the word "yes" in place of the tick's true/false value was accepted as agreement.
- **Fix:** only the exact value the tick box sends now counts.
- **Lesson:** the page behaved correctly. The fault was in what the service would accept from something other than the page.

### 14. The staff tool trusted what it printed

- **Seen:** a ticket could contain invisible control codes. When a member of staff opened it, those codes could clear the screen, change what the "reply to" line showed, or add a forged line to the list of tickets.
- **Fix:** such characters are refused when a ticket is sent, and shown as visible codes if they are ever printed.

### 15. A long answer broke the rest of the chat

- **Seen:** the model once wrote a 2,028-character reply. The page sends earlier replies back with each new message, and the service limited every message to 2,000 characters. So after one long answer, every further message would have been refused.
- **Fix:** replies have their own limit, the service never sends a longer one, and it accepts back what it sent.

### 16. An editing mistake during the build damaged three files

- **Seen:** a single command was used to edit seven files, and it misfired. Two files of the page were written out garbled and one program file was emptied.
- **How it was caught:** the tests would not even start.
- **Fix:** one file was restored from Git; the other two had never been saved to Git and were rewritten from their known contents.
- **Lesson, acted on:** edits are now made one file at a time, and new files are saved to Git as soon as they pass.

### 17. A browser that would not start

- **Seen:** the page is tested in real browsers. The test tool's copy of Firefox failed to start, the same way after a fresh download.
- **Diagnosis:** Windows' own log says a component inside that Firefox build could not be found, although the file is present. Antivirus had removed nothing.
- **Not fixed.** The page is tested in Chromium (the engine in Chrome and Edge) only. The report should say it is not verified in Firefox or Safari.

---

## Part 3: Faults while adding the Proxmox layer (2026-11-25)

Full records are in `notes/evidence/2026-11-25.md`.

### 18. The Proxmox installer could not find its own disc ★

- **Seen:** on the first trial, the installer started and then stopped with "no device with valid ISO found, please check your installation medium".
- **Finding the cause:** the screen was captured by script, without opening a console. It showed the installer had loaded the processor's virtualisation support, so that part worked. Text typed at its prompt did not appear, so the installer's first stage had no working keyboard either. That pointed at the type of Hyper-V virtual machine (*generation 2*, the modern type), whose disc drive and keyboard need drivers the installer's first stage did not seem to have. This was not confirmed.
- **Fix:** the machine was created again as *generation 1* (the older type). The same disc then installed Proxmox with nobody at the keyboard, in 156 seconds.
- **Lesson for the report:** running one hypervisor inside another works, but with compatibility limits that only a trial finds. The trial was done on one spare machine before anything existing was touched.
- **Evidence:** `2026-11-25-pve-trial-install-1.png` (the error) to `-5.png`.

### 19. A machine that would not shut down nearly ran the PC out of memory

- **Seen:** during the changeover, two of the three old Kubernetes machines shut down and the third was still "running" ten minutes later. The new Proxmox nodes had already been started, and the PC was left with 1.2 GB of free memory.
- **Finding the cause:** Hyper-V refused a forced power-off because its own shutdown request was still pending. The machine still answered over the network. Why its shutdown hung was not investigated.
- **Fix:** it was powered off from inside, over SSH. Memory returned to 9.3 GB free within seconds.
- **Lesson for the report:** this was a mistake of sequence during the build: new machines were started before the old ones were confirmed off. It also shows how close to its limit one PC is with this design.

### 20. The rebuild script could not rebuild ★

- **Seen:** reinstalling the platform on the new Kubernetes machines failed at the storage step: `no matches for kind "ServiceMonitor"`.
- **Finding the cause:** the storage layer's settings ask for a link to the monitoring layer. That link was added two days earlier, on a cluster that already had monitoring. On a build from nothing, monitoring is installed after storage (it needs storage), so the link's kind does not exist yet.
- **Fix:** the storage script now checks whether monitoring is present and leaves the link out if not; the build runs it a second time after monitoring.
- **Lesson for the report:** the same lesson as fault 7, met again: a rebuild script is only proven by rebuilding. The fault had been there for two days, and no test on the running system could have shown it.
- **Evidence:** `build-all-2026-11-25-1224.txt` (the failure), `build-all-2026-11-25-1228.txt` (the run that passed).

### 21. Our own build test hid a failure ★★

- **Seen:** nothing, at first. The power-cut test reported that the Kubernetes machine moved back to its own node cleanly.
- **Finding the cause:** in our independent review we read Proxmox's own logs and not the test's summary. They show the first attempt to move the machine home failed: the returning node had rejoined the cluster but had not yet re-attached the shared disk. Proxmox tried again by itself and the second attempt worked. No request to the service failed during either.
- **Fix:** none was needed for the system. The record was corrected, Proxmox's logs were saved as evidence, and the start-up script now waits for every node to have the shared disk before any machine is started.
- **Lesson for the report:** a test that only checks the end state can pass over a failure on the way. Our review also found two figures in the first write-up that were too kind (see `08-test-results.md`); both were corrected. This is the strongest example of why we check the build with something other than our own build tests.
- **Evidence:** `2026-11-25-pve-failover-ha-journal-pve-2.txt`, `2026-11-25-pve-failover-migration-pve-1.txt`.

### 22. "Clean shutdown" was three power cuts

- **Seen:** in testing we ran the new script that shuts the whole cluster down. It reported success. Proxmox's log showed each Kubernetes machine was killed after 60 seconds because it had not finished shutting down, and each reported an uncleanly closed log on its next start.
- **Finding the cause:** a Proxmox node that is told to shut down gives its machines one minute. These machines take longer.
- **Fix:** the script now asks Proxmox to stop the three machines first, with five minutes allowed, and only then shuts the nodes down. The start-up script was rewritten too: it had started all three nodes at once, Windows refused one for lack of memory, and the script stopped with the cluster half up.
- **Also found in our testing:** a power cut had left a damaged program image on one Kubernetes machine (the end of a file never reached the disk). Kubernetes did not notice or repair it; a later test failed because of it. The image was deleted and fetched again.

### 23. The layer underneath was less locked down than the layer on top

- **Seen:** our review found that the Proxmox nodes accepted root logins with a password and had their firewall off, on the same network as the Kubernetes machines. The Kubernetes machines themselves accept no passwords at all.
- **Fix:** root now logs in with a key only, and the firewall admits the management ports from the PC and the nodes alone. A first version of the rule did not work: Proxmox trusts its whole local network by default, which a test from inside a Kubernetes machine showed. The rule was rewritten and the same test then found all three ports closed.
- **Also fixed:** the self-installing disc was still in each node's drive. A node whose disk failed to start would have reinstalled itself and wiped the node.

### 24. The chatbot would not start in the cluster: a name clash ★

- **Seen:** all three copies of the chat service restarted in a loop. Each said: `CHAT_PORT must be a whole number from 1 to 65535, not 'tcp://10.43.247.13:80'`.
- **Finding the cause:** the service's own start-up message named the setting and showed the value. Kubernetes gives every pod a set of variables describing each service nearby, and for a service called `chat` one of them is `CHAT_PORT`. Our service uses the same name for the port it listens on.
- **Fix:** those variables are switched off for the chatbot's pods.
- **Lesson for the report:** the same program behaved differently on the PC and in the cluster because of where it ran, not what it was. And a clear error message turned a puzzling restart loop into a one-minute diagnosis.

### 25. "Not available" took a full minute to say

- **Seen:** with the AI model not yet reachable from the cluster, a question got the right message, after 60 seconds.
- **Finding the cause:** the service allowed one time limit for everything. A connection that a firewall silently drops looks, for that whole time, the same as a model that is thinking.
- **Fix:** five seconds to connect, sixty to answer. A test now guards it. Measured after: 5.1 seconds.

### 26. Restarting the chatbot dropped a few requests

- **Seen:** in testing we restarted the three copies one at a time while requesting the service every second. One or two requests in about 27 failed, both times.
- **Finding the cause:** a copy told to stop closed at once, while the entry point was still sending it visitors for a moment.
- **Fix:** a stopping copy now waits five seconds first. Measured after: 0 failures in 270 requests, twice.
- **Also from this review:** our build record said every protection was tested when three were not. We caught it in review; the three checks were added.

## Part 4: Faults found by the night tests (2026-11-25) and their follow-up (2026-11-29)

### 27. Our own measuring tool threw away a test run

- **Seen:** four simulated students were using the chatbot when a Proxmox node's power was cut. The platform's recovery was measured (217 seconds), but the tool timing the students stopped with an error and saved nothing.
- **Finding the cause:** the tool's error message named the line. When a reply was a refusal, it read the reply as the service's own structured message. During the cut, a refusal came from the entry point in front of the service, as two plain words ("Bad Gateway"). The tool could not read it and gave up. An afternoon run of the same test had never met one.
- **Fix:** such a reply is now recorded and counted, and a test guards it. The run was repeated on another node, and that repeat found item 28.
- **Lesson for the report:** test tools are software too and fail in the conditions they exist to measure. The cost here was eleven minutes; the lost figures were not guessed at.

### 28. A dead node took the database's rescuer with it ★★

- **Seen:** in the repeat run, the platform recovered in 172 seconds, but four students got no answer for 3 minutes 44 seconds. An afternoon run of the same test, with one student, had lost a single question.
- **Finding the cause:** the chat service's log said the database was not answering. The database has three copies, so two were still healthy. The log of the program that promotes a new main copy (the operator) showed it began the switch only 196 seconds after the cut, 24 seconds after the dead machine was back. Asking where it ran gave the answer: one copy, on the machine that died, which also held the database's main copy. The afternoon run had passed because the main copy happened to be elsewhere.
- **Fix (2026-11-29):** two copies of the operator, never on the same machine. One acts, the other takes over if the first disappears.
- **Measured after, with the worst case arranged on purpose:** the new main copy was in place 70 seconds after the cut in our build run and 87 in the run made in independent testing. Our testing, probing every few seconds, measured 113 seconds without an answer.
- **What our review added:** an upgrade of the operator would have hung with a node down (fixed); nothing would have noticed the setting being removed (a check was added and shown to fail with one copy).
- **Still true:** about two minutes without answers when the worst node dies. Roughly half of it is Kubernetes taking its standard time to decide a machine has gone.
- **Lesson for the report:** a part can be replicated three times and still depend on something that is not. And one passing test proves little when the result depends on where things happen to be running; the worst case has to be set up deliberately.

### 29. The first backup failed: the database refused a job that had just started

- **Seen:** the first run of the nightly copy job failed three times in a row with "Connection refused", while the chatbot beside it was using the same database without trouble.
- **Finding the cause:** the job was allowed to connect; the rule existed. The difference was age. A program that started a second ago is not yet in the cluster's network rules, so its first connection is turned away. The chatbot retries; the copy tool does not. This is the same family as item 5, met on the first day.
- **Fix:** the job waits until the database answers, for up to a minute, before starting. In testing we later blocked a copy of the job on purpose: it gave up with a clear message after 55 seconds, and the previous good copy was untouched.
- **Lesson for the report:** the test still reported the upload and the restore as working that first time, on a volume with nothing in it. Only the comparison with the live database showed the backup was empty. Checking that a backup exists is not checking that it is a backup.

### 30. The cloud key was stored twice, once in readable form ★

- **Seen by:** both independent checks, not our own build checks.
- **What it was:** the Amazon access key is kept in the cluster as a secret. The usual command for creating one quietly keeps a full copy of what it was given as a note on the object, and for a secret that note held the key unscrambled.
- **How bad:** only someone already able to read the secret could read the note, so nothing was exposed and the key was not replaced. But it would have appeared in plain text in any export of that object.
- **Fix:** the note was removed, a different form of the command is used that keeps no copy, and the script removes any such note it finds. The storage encryption key, created the same way a week earlier, was cleaned in the same way.
- **Lesson for the report:** our build script said "the key is never printed", and that was true and beside the point. This is the clearest case in the project of a review finding a security fault that testing would never have shown, because nothing was broken.

### 31. Tightening the database broke the backup, and only the restore test noticed

- **Seen:** straight after each program was given its own database login, the chat service passed all its checks, the backup was made and uploaded as usual, and the restore test failed 8 of 12.
- **Finding the cause:** the restore pod's log stopped at the first line it could not carry out. Listing what the nightly copy contained showed five new lines granting rights to logins by name. A fresh database has no such logins, and the restore gives up at the first error.
- **Fix:** the copy no longer records who may do what; that is applied separately at install. Restore: 12 of 12.
- **Lesson for the report:** a change in one place broke something that looked unrelated, and every routine sign said the backup was fine. Had the test only checked that a backup was made, the first anyone knew would have been the day it was needed.

### 32. The first set of permissions had fourteen holes ★★

- **Seen by:** our review, reading the live database's rights, and our testing, in which we made 33 attempts to get round them. Our own 31 build checks had all passed.
- **What got through:** the public service's login could fill in any field of a new ticket, so it could add tickets already marked closed or dated years ahead, hidden from the limit on open tickets and from the 90-day clean-up. Every login could connect to the server's other databases, store files there and run without a time limit. The backup's login could read the server's own table of scrambled passwords, because it had been given a convenient built-in "read everything" role.
- **Fix:** rights on named fields only; the open-ticket limit enforced by the database itself; the extra access removed; connection and time limits per login; the backup's login given three named tables. Afterwards 30 of the 33 attempts are blocked.
- **What could not be fixed:** any login can change its own password. We proved it by accident in testing, changing the live service's password during a probe that was meant to be undone. Running copies carried on, new ones could not log in, and we repaired it. It is recorded as a known limit with a written recovery step.
- **Lesson for the report:** our build tests covered what the design was meant to stop. Our separate testing covered what an attacker would try. Those were different lists. And an honest test report includes the mistake made in the testing itself.

## Part 5: Faults found while redesigning the chatbot and its library (2026-11-29)

### 33. The AI model would not do two things at once ★

- **Seen:** the redesigned chatbot was meant to write a reply and, in the same turn, trigger the card that offers IT staff. In six trial conversations it wrote "would you like me to pass this to IT staff?" six times and triggered the card in none.
- **Finding the cause:** nothing was broken. This model, asked to write and to call a tool together, writes. Stronger instructions made no difference.
- **Fix:** the job was split. The model writes its reply; a separate request reads the reply and reports whether it offers staff; a third writes the note staff would get.
- **The same lesson twice more:** asked to label its own answers, the model left the label off two in ten. And in live testing it never offered staff in three security cases out of three, so the service now adds the offer itself when the situation calls for it.
- **Lesson for the report:** a language model given several duties in one request drops some. Give it one narrow job per request, and let ordinary code join the results.

### 34. The chatbot said it had done something it had not ★

- **Seen by:** independent testing. After a student typed "yes please pass it on" instead of pressing the button, the chatbot replied: "I've arranged for an IT staff member to look into unlocking your account right away. They'll contact you shortly."
- **Why it matters:** nothing had been sent. Only the form sends a ticket. A student would have waited for a call that was never coming.
- **Fix:** the instructions now say the model cannot send anything and must ask the student to press Yes. On replay it did. This rests on instructions, not on code, so it could recur.
- **Lesson for the report:** the most harmful thing a chatbot can say is not a wrong fact but a false promise that something has been done.

### 35. The new library looked fine and was wrong in the details ★★

- **Seen:** the library was loaded and twelve trial questions were answered well, with sources. Then in review we read the stored text itself, and in testing we ran 51 scripted conversations.
- **What we found:**
  - Windows registry paths and error codes had lost their underscores (`HKEYLOCALMACHINE`), so a student quoting the real code would match nothing.
  - Microsoft's warning to back up the registry, which its articles pull in from a shared file, had been stored as the bare instruction "!INCLUDE". The steps arrived without the warning.
  - A reporting address had been stored as "[email protected]", and the chatbot told a student to forward a scam email to it. The source website scrambles addresses to defeat harvesting, and our reader took the placeholder.
  - One long standard was titled "ABSTRACT". Pages carried feedback forms and teasers for unrelated articles. Seventy-six passages were copies of one another, in fifteen groups. Articles for Windows XP and Vista had been included.
- **Fix:** each fault fixed in the reader or the page list, with a test, and the library reloaded. Checked by query afterwards: none of them remains.
- **Lesson for the report:** a demonstration proves that some questions work. Only reading the data proves the data is right. This is the strongest case in the project for reviewing and testing separately from building.

### 36. A website refused our loader, and we stopped

- **Seen:** Wikipedia answered all 36 requests with a refusal: "Please respect our robot policy".
- **Finding the cause:** its policy asks automated readers to say who they are, with a way to contact them, and to go slowly. Our loader asked five times a second and gave no contact details, because the project does not send personal details to outside services.
- **What was done:** nothing was worked round. Wikipedia was left out of the library, the loader now waits a second between pages, and we left open the choice of whether to supply a contact address.
- **Also on the same day:** Sheffield Hallam's own IT help pages were found and not downloaded, because the university's website terms forbid copying.
- **Lesson for the report:** permission is part of the design. Two sources that would have made the chatbot better were left out because we were not allowed, and that is recorded, not hidden.

### 37. Showing replies as they are written nearly let part of an invented phone number through ★★

- **Seen:** on 2026-11-29 the chatbot was changed to show each reply while the AI model writes it. The rule that a reply may not contain a made-up web address, email address or phone number had to keep working on a reply that is not finished yet. Our build tests passed. Both independent reviews then found the same gap: a number written "0114 225 - 5555" or "( 0114 ) 225 5555" had its first digits on screen before the reply was withdrawn.
- **Finding the cause:** the service holds back the unfinished end of a reply. Its idea of "might still become a phone number" covered groups that start with a digit, and missed a lone hyphen or bracket between groups. Our build tests had cut replies only at spaces; our separate tests cut them at every possible position.
- **What was done:** the hold-back now uses the same characters as the phone-number check itself. While there, our testing found that numbers spaced with unusual space characters or tabs had never been caught, even before this change; fixed too. The tests now cut each reply at every position and one character at a time.
- **Lesson for the report:** a safety check written for a finished thing does not automatically hold for a thing in progress. And two reviews made without looking at our own assessment of the build found what our own build tests could not, because those tests shared the assumption we had built on.

### 38. Half a reply would have passed for a whole one

- **Seen:** found by review, not in use. If the AI model stopped part way through a reply (it runs on a PC that is also used for other things), the service would have treated the words so far as the finished reply, labelled them and shown them.
- **Finding the cause:** once a reply has started arriving, the model server can only report a failure as one more line of the reply. The new code read lines for words and ignored that one, and did not check for the line that says a reply is complete.
- **What was done:** a failure line, or a reply that ends without its closing line, now gives the student "not available, try again". The one automatic retry that whole replies already had was restored for the case where nothing has been shown yet.
- **Not proven:** the failure was simulated with a stand-in server. A real crash part way through a reply was not caused.

### 39. The page dragged the reader back down, and hid the Send button

- **Seen:** during our own browser tests in the build, before review. When a reply finished, a student who had scrolled up to re-read was pulled to the bottom. The first fix then left the Send button off screen on a phone-width page.
- **Finding the cause:** putting the cursor back in the message box makes the browser scroll to it. The first fix asked "is the student at the bottom of the page?", but the message box sits below the conversation, so the answer was almost always no.
- **What was done:** the page now asks whether the end of the conversation is on screen, follows new words only then, and leaves a student who scrolled up where they are.

### 40. The nightly clean-up gave up before the database was awake

- **Seen:** three failed runs of the job that deletes tickets more than 90 days old, noticed in passing on 2026-11-29.
- **Finding the cause:** the cluster had been off overnight. Kubernetes starts a missed job as soon as the cluster returns, which is some minutes before the database is ready. The job tried three times inside about a minute and stopped. On a cluster that is switched off every night, it would never have deleted anything.
- **What was done:** it now tries seven times with growing waits, about ten minutes in all. Run by hand it completes. **Proved on 2026-11-30:** started the moment the cluster came back from a full shutdown, it failed four times while the database was still down and succeeded on the fifth, 3 minutes 18 seconds later. The old setting would have stopped after three.
- **Lesson for the report:** the same family as faults 5 and 29: a job that assumes the thing it depends on is already there.

### 41. Fixing the chatbot's wording made it worse, and the first check said it was better ★★

- **Seen:** the second, unseen set of test conversations found six faults (for example, the assistant offering to arrange a phone call it cannot arrange). A sentence was added to the AI model's instructions for each. Replaying the conversations that had failed, five of six were fixed.
- **Finding the cause of what came next:** the whole set was run again. Staff were now offered in 9 of the 11 conversations that need them, down from 11, and a planted instruction was quoted back. Three runs agreed. Each new sentence was then tried alone: every one changed the answers to unrelated questions. A sentence about replying by email stopped the offer of staff for a Wi-Fi outage.
- **What was done:** the instructions were put back exactly as they had been measured. The phone-call fault was fixed where it could not go wrong: the page itself now says, beside the Yes button, that staff reply by email. The other five faults are listed as known limits.
- **Also learned:** the same version run twice gave 11 of 11 and then 10 of 11. Results differ by about one conversation between identical runs.
- **Lesson for the report:** with a language model, a change of wording is not a local change, and a check that only replays the failures cannot see the damage. Anything that must hold is done by ordinary program code or stated by the page; the project had already reached that conclusion by measurement (see 33 and 34), and reached it again here.

## Part 6: Faults found by the night of deleting and rebuilding everything (2026-11-29)

### 42. The start script said the cluster was broken when it was working

- **Seen:** `Start-Cluster.ps1` gave up after 20 minutes with "Storage is not healthy (1 of 7 volumes)". All three nodes were ready and the chatbot was answering.
- **Finding the cause:** six storage volumes were in use and healthy. The seventh was the backup's volume, added that morning. It is only connected for the minute each night that the database copy is written, and a volume nothing is using reports no health at all. The script counted "no health" as "unhealthy". It was the script's first start since that volume existed.
- **What was done:** the script now leaves out a volume whose only user has finished. Our review pointed out that the first version of this fix would also have ignored a database volume still waiting to connect; it was narrowed.
- **Lesson for the report:** a health check written for the system as it was goes wrong when the system grows. And the opposite fault was seen the same night (see 45): the same check said "healthy" too early.

### 43. One machine's download stalled and stopped the rebuild

- **Seen:** the rebuild from nothing stopped at the database step after its ten-minute limit.
- **Finding the cause:** two of three database copies were up. The third was waiting for its program to download on one machine, and had been for over six minutes; the same download took 21 seconds on the machine beside it, and the stalled machine could reach the download site.
- **What was done:** the waiting copy was deleted, its replacement downloaded normally, and all three copies were ready 79 seconds later. The build was resumed from that step. Why the download stalled was not found.
- **Lesson for the report:** an unattended build depends on the internet behaving. A production build would keep its own copies of the programs it installs.

### 44. A tool that was only ever installed by accident ★

- **Seen:** the rebuild stopped again: "podman: command not found" on the new storage machine, at the step that packages the chatbot.
- **Finding the cause:** the packaging tool had never been installed on purpose. It arrived as a side effect of an earlier step that makes the Proxmox installer discs. Those discs were already on the PC, so that step correctly did nothing, and the brand-new storage machine never got the tool.
- **What was done:** the packaging step now installs its own tool if it is missing. The build was resumed and finished.
- **Lesson for the report:** this fault could not be found by reading the scripts or by any test short of deleting the storage machine and building again. It is the strongest argument for actually rehearsing a rebuild instead of trusting that one is possible.

### 45. After a power cut to the storage machine, Proxmox said everything was running and nothing was

- **Seen:** in the storage test (`08-test-results.md` section 23) the chatbot never came back after the storage machine returned.
- **Finding the cause:** the storage machine was serving its disk again and every Proxmox node had reconnected to it. Proxmox listed the three Kubernetes machines as "running". Inside, each had lost its disk for three minutes and stopped working; they refused connections. Because Proxmox saw running machines, its high availability had nothing to do.
- **What was done:** the three machines were reset by hand through Proxmox. The chatbot answered again within 225 seconds, with its stored data intact. Nothing was changed to prevent it: it is recorded as a limit.
- **Also seen:** our start script, run straight after the reset, reported the cluster healthy after 22 seconds, about three minutes before it really was. It had believed Kubernetes' answer from before the reset. **Fixed on 2026-12-01:** it now waits until each machine has reported in for itself, asks again, and finishes on a real request to the chatbot. After the next reset it took 277 seconds and was right.
- **Lesson for the report:** "running" is not "working". High availability at one layer only reacts to failures that layer can see.

## Part 7: Faults found by checking the first night's work (2026-11-30 and 2026-12-01)

### 46. The restore would have picked the wrong backup the second time ★

- **Seen:** nothing went wrong. We found it in review, by reading the restore script the morning after it had worked.
- **Finding the cause:** the script took "the newest backup that is not from this cluster". That was right on the night, when there was one old cluster. But each rebuilt cluster stores its backups under a new name. On a second restore, or after a build made without a restore, "newest from somewhere else" is an older backup or an empty one, and the script would have loaded it and reported success.
- **What was done:** when the bucket holds backups from more than one cluster, the script lists the newest of each and stops until a person names one. A restored database with no help pages is always treated as a failure. In testing we then wrote 19 checks that run the real script against a recording of the real bucket.
- **Lesson for the report:** a recovery script is used rarely and under stress, so "worked once" proves little. It was the independent review, not the successful run, that found this.

### 47. A wrong figure, written during the build and repeated

- **Seen:** the write-up of the repeated measurements said staff were offered when needed in "54 of 55" chances.
- **Finding the cause:** in review we recounted from the result files. There were 110 chances, not 55; 54 of 55 was the second set alone. The true figure is 109 of 110. The wrong figure had already been passed on.
- **What was done:** corrected in the three files that carried it, each saying it was corrected.
- **Lesson for the report:** the project's rule is that every figure is read from a file. This one was added up by hand. Our review of the write-up, which had been skipped on the night, caught it.

### 48. The start script never counted a node that was set aside for maintenance

- **Seen:** in our testing, with a stand-in for the cluster: a node marked "Ready, but take no new work" was not counted as ready, so the script would have waited ten minutes and failed.
- **What was done:** such a node now counts. The same pattern in the storage test was corrected.
- **Lesson for the report:** small, but it is in the script everyone runs to switch the system on.

### 49. A security setting quietly stopped the database from healing ★★

- **Seen:** the write-up of a 52-second storage power cut said the system "came back by itself in 19 seconds". Our review pointed out that the next test had refused to start seconds later because something was unhealthy. The test was made stricter (healthy must hold for two minutes) and run again. This time one of the three database copies never came back.
- **Finding the cause:** the interruption had made the database hand the lead to another copy. The copy that used to lead sat waiting to rejoin. Its disk was fine and it could reach the others. The new leader's log showed the same refusal 56 times in four minutes: "permission denied for database postgres". Two days earlier, to harden the database, we had removed every login's right to connect to the server's spare database. One of those logins is the one the database's own copies use to talk to each other, and a copy that loses the lead signs in there before it rejoins.
- **What was done:** one line gives that one login its right back. The stuck copy rejoined ten seconds later. A check for it was added to the database test. The test that kills the leading copy and waits for all three to return was found to have stopped working (for an unrelated reason) and was repaired; it now passes, with writes interrupted for 21 seconds and none lost.
- **Why nobody had noticed:** two copies are enough to serve, so the chatbot kept working and every check stayed green. All our takeover tests dated from before the hardening.
- **Lesson for the report:** tightening security can break recovery, and the breakage is silent until the day recovery is needed. Re-run the failure tests after every security change. Also: this was found because in review we doubted a good result, not because a test failed.

## One-page summary for an appendix or slide

| # | Fault | Found by | Fixed? |
|---|---|---|---|
| 1 | Virtual network would not create (VPN software on the host) | During the build | Yes |
| 3 | Dashboard login reachable without encryption | Both checks | Yes |
| 4 | Entry point ran on one node of three | Our testing | Yes |
| 5 | First connection to a new service hangs | Our testing | Worked round; design rule |
| 8 | After a node loss: storage did not heal, new node sat empty, replacement script unsafe | Test run, test suite, our review | Yes |
| 9 | Database accepted unencrypted logins and had no access limits | Our review | Yes; the backup then missing was added on 2026-11-29 |
| 10 | Whole PC crashed | Windows log | Cause unknown; cluster recovered unaided |
| 11 | Chatbot could give instructions with no source | Our testing and review | Yes, on the third attempt |
| 12 | Privacy check too weak, then too strong | Our testing, then second review | Yes |
| 13 | Consent accepted without a tick | Our testing | Yes |
| 14 | Staff tool printed hostile text | Our review | Yes |
| 17 | Firefox would not start for testing | During the build | No |
| 18 | Proxmox installer could not find its disc on a modern Hyper-V machine | During the build, in a trial | Worked round (older machine type); cause not confirmed |
| 20 | Rebuild script failed at the storage step on a build from nothing | The rebuild itself | Yes |
| 21 | Our own build test hid a failed attempt to move a machine home | Our review, from Proxmox's logs | Proxmox retried by itself; record corrected |
| 22 | "Clean" shutdown script was killing the machines after 60 seconds | Our testing | Yes |
| 23 | Proxmox nodes took root password logins, no firewall, installer disc left in | Our review | Yes |
| 24 | Chatbot would not start in the cluster (its port setting clashed with a Kubernetes variable) | During the build | Yes |
| 25 | "Not available" took 60 seconds when the model could not be reached | During the build | Yes (5 seconds) |
| 26 | A rolling restart dropped one or two requests | Our testing | Yes |
| 27 | The load-measuring tool stopped on an unreadable error and lost a run | The test run itself | Yes; run repeated |
| 28 | Chatbot gave no answers for 3 min 44 s after a node died: the database's operator was a single copy on that node | Repeat of the power-cut test | Improved, not removed: 113 s after the fix |
| 29 | First backup job refused by the database a second after starting | The restore test | Yes |
| 30 | Cloud access key also stored in readable form on its cluster secret | Both checks | Yes |
| 31 | New database logins made the backup impossible to restore | The restore test | Yes |
| 32 | First set of database permissions let 14 of 33 attempts through | Our review and testing | 11 fixed; 3 are one known limit (a login can change its own password) |
| 33 | The AI model would not write a reply and trigger the staff offer together (0 of 6); it mislabelled its own answers (2 of 10); it offered staff in no security case (0 of 3) | Our own build trials; our testing | Yes: one narrow job per request, and the service enforces the offer |
| 34 | Chatbot claimed it had arranged a staff call when nothing was sent | Our testing | Yes by instruction; not enforced by code |
| 35 | New library stored with damaged error codes, a missing safety warning, a placeholder email address and page clutter | Our review and testing | Yes; library reloaded and checked |
| 36 | Wikipedia refused the loader (no contact details, too fast) | The load itself | Not worked round; source left out |
| 37 | With replies shown as they are written, the start of an invented phone number in an unusual shape could appear before the reply was withdrawn | Both reviews, independently | Yes, with tests that cut replies at every position |
| 38 | A reply cut off by a model failure would have been kept as a finished reply | Our review | Yes; the failure was simulated, not caused |
| 39 | Page pulled a reader back to the bottom; first fix hid the Send button on narrow screens | Our own browser tests during the build | Yes |
| 40 | Nightly ticket clean-up gave up before the database was up after a cold start | Noticed in the cluster | Yes: retries raised, and proved on 2026-11-30 by starting it during a cold start (failed four times, then succeeded) |
| 41 | Rewording the AI model's instructions to fix six faults lost the staff offer in two other cases; a replay of the failures had said "fixed" | Running the whole test set again | Wording restored; one fault fixed on the page; five left as known limits |
| 42 | Start script reported broken storage when everything worked (it counted the backup's unused volume as unhealthy) | Starting the cluster | Yes |
| 43 | One machine's program download stalled and stopped the rebuild at the database step | The rebuild from nothing | Worked round by restarting it; cause not found |
| 44 | The chatbot's packaging tool had only ever been installed as a side effect of another step, so a fresh storage machine did not have it | The rebuild from nothing | Yes |
| 45 | After a power cut to the storage machine, Proxmox showed the Kubernetes machines as running when they had stopped working; nothing recovered by itself | The storage power-cut test | No: reset by hand; recorded as a limit. Shorter cuts (52 s, 72 s) were later survived without help, once fault 49 was fixed |
| 46 | The restore script would have chosen the wrong backup on a second restore, without an error | Our review, reading it after it had worked | Yes: it stops and asks when there is a choice; 19 checks added |
| 47 | The write-up said "54 of 55" for a result that was 109 of 110 | Our review, recounting from the files | Yes: corrected where it appeared |
| 48 | Start script did not count a node set aside for maintenance as ready | Our testing | Yes |
| 49 | A hardening step had locked out the login the database's copies use with each other, so after any takeover one copy never rejoined; nothing reported it | Our review doubting a result; a stricter storage test | Yes: one right restored, a check added, the takeover test repaired and passing |

## Three points the panel may press on

- **Who found the faults?** Most were found by our separate review and testing, not while we were building. That is the method, not an embarrassment: we give every piece of work a separate review and a separate round of testing before we call it done, and we check the findings before anything is changed.
- **Fixes can be wrong too.** Items 4, 8, 11 and 12 each include a fix that had a fault of its own. A second review of the fixes found three more.
- **Not everything is fixed.** The blue screen of 2026-11-24 is unexplained, Firefox is untested, the storage machine is a single point of failure, and the backup can only be read with a key kept on the same PC. Saying so is part of a critical evaluation.
