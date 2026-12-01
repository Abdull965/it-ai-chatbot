// The hand-over card: a Yes / No choice, what would be passed to IT staff, and the form to send it.
//
// The assistant can offer staff; only the student can accept. "No" closes the card and the chat carries
// on. "Yes" opens the form, and still nothing is sent until the student presses Send. The conversation
// goes with it only if they tick the box, and the box starts unticked.

import { ChatError, sendToStaff } from "./api.js";
import { element, notice, textBlock } from "./dom.js";

// A first check that saves a round trip for the commonest slips. The service has the final say and is
// stricter (tickets/ticket.py); what it refuses comes back as the same message.
const LOOKS_LIKE_AN_ADDRESS = /^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$/;

// Announced on the card while a ticket is on its way, so the rest of the page can avoid throwing the
// card away (with "New chat") before the reference has come back. See main.js.
export const SENDING = "handover-sending";

// Counts the cards made, so each form's labels can point at its own fields.
let cardsMade = 0;

export function handoverCard(handover, conversationNow) {
  cardsMade += 1;
  const id = `handover-${cardsMade}`;
  const card = element("section", "", "handover");
  card.setAttribute("aria-labelledby", `${id}-title`);
  const title = element("h3", "Pass this to IT staff?");
  title.id = `${id}-title`;
  card.append(title);
  card.append(element("p", "What IT staff would be told:", "hint"));
  card.append(textBlock("p", handover.problem_summary));
  if (handover.steps_tried.length > 0) {
    card.append(element("p", "Already tried:", "hint"));
    const tried = document.createElement("ul");
    tried.append(...handover.steps_tried.map((step) => textBlock("li", step)));
    card.append(tried);
  }
  // Said by the page, every time, because the assistant has been seen promising a call back
  // (2026-11-29) and its wording cannot be relied on. The form that follows asks for an email address.
  card.append(element("div", "IT staff reply by email. A phone call cannot be arranged from this chat.", "staff-reply"));

  const yes = element("button", "Yes, pass it on");
  yes.type = "button";
  const no = element("button", "No, keep trying", "quiet");
  no.type = "button";
  const choice = element("div", "", "send-row choice");
  choice.append(no, yes);
  card.append(choice);

  yes.addEventListener("click", () => {
    const form = sendForm(handover, conversationNow, id);
    choice.replaceWith(form);
    form.querySelector("input[type=email]").focus();
  });
  no.addEventListener("click", () => {
    // Said where the buttons were, and given keyboard focus so it is not left on a button that has gone.
    const declined = element("p", "Not passed to IT staff. Carry on with your question below.");
    declined.setAttribute("role", "status");
    declined.tabIndex = -1;
    choice.replaceWith(declined);
    declined.focus();
  });
  return card;
}

function sendForm(handover, conversationNow, id) {
  const form = document.createElement("form");
  form.noValidate = true;

  // Said before anything is asked for, not after it has been given.
  const pilot = notice("This is a pilot: requests sent here are not yet read by the university's IT Help Desk.");

  // Where this form says what happened. Announced by screen readers, and given keyboard focus when the
  // form goes away so that focus is not left on a button that no longer exists.
  const outcome = element("div");
  outcome.id = `${id}-outcome`;
  outcome.setAttribute("role", "status");
  outcome.tabIndex = -1;

  const email = document.createElement("input");
  email.type = "email";
  email.id = `${id}-email`;
  email.required = true;
  email.maxLength = 254;
  email.autocomplete = "email";
  const emailLabel = element("label", "Email address for IT staff to reply to");
  emailLabel.htmlFor = email.id;
  const emailNote = element("p", "Kept with this request and deleted when the request is closed.", "hint");
  emailNote.id = `${id}-email-note`;
  email.setAttribute("aria-describedby", `${emailNote.id} ${outcome.id}`);

  const include = document.createElement("input");
  include.type = "checkbox";
  include.id = `${id}-include`;
  const includeLabel = element("label", " Include this conversation, so I do not have to explain again", "tick");
  includeLabel.htmlFor = include.id;
  includeLabel.prepend(include);
  const includeNote = element("p", "If ticked, the conversation is stored with the request and deleted when the request is closed.", "hint");
  includeNote.id = `${id}-include-note`;
  include.setAttribute("aria-describedby", includeNote.id);

  const send = element("button", "Send to IT staff");
  send.type = "submit";
  const decline = element("button", "Cancel", "quiet");
  decline.type = "button";
  const buttons = element("div", "", "send-row");
  buttons.append(decline, send);

  form.append(pilot, emailLabel, email, emailNote, includeLabel, includeNote, buttons);
  const whole = element("div");
  whole.append(form, outcome);

  function finish(...said) {
    form.remove();
    outcome.replaceChildren(...said);
    outcome.focus();
  }

  decline.addEventListener("click", () => finish(element("p", "Not sent to IT staff.")));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (send.disabled) {
      return;
    }
    if (!LOOKS_LIKE_AN_ADDRESS.test(email.value.trim())) {
      refuseAddress("Please enter a valid email address.");
      return;
    }
    email.removeAttribute("aria-invalid");
    setSending(true);
    outcome.replaceChildren(element("p", "Sending…"));
    try {
      const ticket = await sendToStaff({
        handover,
        contact_email: email.value.trim(),
        include_conversation: include.checked,
        // Not sent at all unless the student asked for it to be.
        messages: include.checked ? conversationNow() : [],
      });
      setSending(false);
      finish(element("p", `Sent to IT staff. Your reference is ${ticket.reference}.`, "sent"));
    } catch (problem) {
      setSending(false);
      const message = problem instanceof ChatError ? problem.message : "Something went wrong. Please try again.";
      if (message.includes("email address")) {
        refuseAddress(message);
      } else {
        outcome.replaceChildren(notice(message));
        // The button was switched off while sending, which drops keyboard focus; put it back.
        send.focus();
      }
    }
  });

  function refuseAddress(message) {
    outcome.replaceChildren(notice(message));
    email.setAttribute("aria-invalid", "true");
    email.focus();
  }

  function setSending(isSending) {
    send.disabled = isSending;
    decline.disabled = isSending;
    whole.dispatchEvent(new CustomEvent(SENDING, { bubbles: true, detail: isSending }));
  }

  return whole;
}
