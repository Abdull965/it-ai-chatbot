// The chat page: keeps the conversation, sends it, and shows what comes back.

import { askAssistant, ChatError } from "./api.js";
import { notice } from "./dom.js";
import { SENDING } from "./handover.js";
import { assistantDraft, assistantMessage, studentMessage, writeDraft } from "./render.js";

// The same limit as MAX_MESSAGES in conversation.py. The service enforces it; the page only saves a
// student from typing a message that would be refused.
const MAX_MESSAGES = 20;
const TOO_LONG_A_CHAT = "This chat has become very long. Please start a new chat to carry on.";
const ASK_FOR_STAFF = "I would like to pass this to a member of IT staff, please.";
const WORKING = "Working on it…";
// What the service says it is doing while a reply is made (answer.py), in words for the student.
const STEPS = {
  searching: "Searching the help library…",
  writing: "Writing a reply…",
  checking: "Checking the reply…",
  note: "Writing a note for IT staff…",
};

const form = document.querySelector("#ask");
const input = document.querySelector("#message");
const sendButton = document.querySelector("#send");
const counter = document.querySelector("#count");
const log = document.querySelector("#messages");
const status = document.querySelector("#status");
const newChatButton = document.querySelector("#new-chat");
const staffButton = document.querySelector("#ask-staff");
const welcome = log.querySelector(".welcome");

// The conversation lives only in this variable. It is never written to the browser's storage, so
// closing or reloading the page really does clear it, as the page tells the student.
let conversation = [];
let waiting = false;
// How many hand-overs are on their way to IT staff. While any is, "New chat" is held back: it would
// remove the card the reference is about to appear on, and the student would never see it.
let ticketsOnTheirWay = 0;

log.addEventListener(SENDING, (event) => {
  ticketsOnTheirWay += event.detail ? 1 : -1;
  holdNewChatWhileBusy();
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  send();
});

input.addEventListener("keydown", (event) => {
  // Enter sends, Shift+Enter starts a new line. isComposing: Enter is also how text typed with an
  // input method (Chinese, Japanese, Korean) is confirmed, and that must not send the message.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    send();
  }
});

input.addEventListener("input", showCount);
newChatButton.addEventListener("click", startNewChat);
// Always there, so a student is never left waiting for the assistant to think of offering staff. It
// says so in the chat, as the student, and tells the service, which makes the offer itself.
staffButton.addEventListener("click", () => send(ASK_FOR_STAFF));

async function send(prepared) {
  const text = typeof prepared === "string" ? prepared : input.value.trim();
  if (waiting || text === "") {
    return;
  }
  clearNotices();
  if (conversation.length + 1 > MAX_MESSAGES) {
    show(notice(TOO_LONG_A_CHAT));
    return;
  }

  const asked = [...conversation, { role: "student", text }];
  const shown = studentMessage(text);
  show(shown);
  // A message sent by a button leaves whatever the student was typing where it is.
  const typed = typeof prepared === "string" ? input.value : "";
  input.value = typed;
  showCount();
  setWaiting(true);
  const draft = assistantDraft();
  let readingAbove = false;
  try {
    const answer = await askAssistant(asked, prepared === ASK_FOR_STAFF, replyBeingMade(draft));
    // Drawn first, saved second: if the reply cannot be drawn, it must not join the conversation
    // and be sent back next time as something the student never saw.
    const reply = assistantMessage(answer, () => conversation);
    conversation = [...asked, { role: "assistant", text: answer.reply }];
    if (draft.isConnected) {
      // The finished reply takes the draft's place: the same words, now with what they rest on.
      readingAbove = !keepingUp(() => draft.replaceWith(reply), reply);
    } else {
      show(reply);
    }
  } catch (problem) {
    // The message is taken off the page and put back in the box, ready to be sent again, ahead of
    // anything the student typed while waiting. Nothing is cut off to make the two fit: if together
    // they are over the limit the counter shows it, and the student decides what to trim.
    draft.remove();
    shown.remove();
    if (typeof prepared !== "string") {
      input.value = [text, input.value].filter((part) => part.trim() !== "").join("\n");
    }
    showCount();
    show(notice(problem instanceof ChatError ? problem.message : "Something went wrong. Please try again."));
  } finally {
    setWaiting(false);
    // Putting the cursor back in the box normally brings the box into view. Not for a student who
    // scrolled up to read while the reply arrived: they are left where they are.
    input.focus({ preventScroll: readingAbove });
  }
}

// Follows a reply while the service makes it: says which step it is on, and shows the words so far
// in `draft`. The draft is only ever a preview. It can be withdrawn, and the reply that is kept and
// sent back next time is the finished one the service returns.
function replyBeingMade(draft) {
  let written = "";
  return (event) => {
    if (event.event === "stage") {
      status.textContent = Object.hasOwn(STEPS, event.stage) ? STEPS[event.stage] : WORKING;
    } else if (event.event === "text" && typeof event.text === "string") {
      written += event.text;
      keepingUp(() => {
        writeDraft(draft, written);
        if (!draft.isConnected) {
          log.append(draft);
        }
      }, draft);
    } else if (event.event === "retract") {
      written = "";
      draft.remove();
    }
  };
}

// Changes the page, and keeps the end of `node` in view if the student was at the bottom of the
// page before. A student who has scrolled up to read is left where they are. Returns which it was.
function keepingUp(change, node) {
  // "At the bottom" is the end of the conversation being on screen or just below it, not the end of
  // the page: the box for typing comes after the conversation, and may itself be below the screen.
  const atTheBottom = log.getBoundingClientRect().bottom <= window.innerHeight + 100;
  change();
  if (atTheBottom) {
    node.scrollIntoView({ block: "end" });
  }
  return atTheBottom;
}

function startNewChat() {
  if (waiting || ticketsOnTheirWay > 0) {
    return;
  }
  conversation = [];
  log.replaceChildren(welcome);
  input.value = "";
  showCount();
  input.focus();
}

function show(node) {
  welcome.remove();
  log.append(node);
  node.scrollIntoView({ block: "end" });
}

function clearNotices() {
  for (const old of log.querySelectorAll(":scope > .notice")) {
    old.remove();
  }
}

function setWaiting(isWaiting) {
  waiting = isWaiting;
  sendButton.disabled = isWaiting;
  staffButton.disabled = isWaiting;
  holdNewChatWhileBusy();
  status.textContent = isWaiting ? WORKING : "";
}

function holdNewChatWhileBusy() {
  newChatButton.disabled = waiting || ticketsOnTheirWay > 0;
}

function showCount() {
  counter.textContent = `${input.value.length} / ${input.maxLength}`;
}

// Coming back to the page with the browser's Back button can bring the page back as it was left,
// draft included. The page promises nothing is kept, so it starts clean then too.
window.addEventListener("pageshow", (event) => {
  if (event.persisted) {
    startNewChat();
  }
});

showCount();
input.focus();
