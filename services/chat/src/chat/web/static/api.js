// Talks to the chat service. The only place in the page that knows the addresses and shapes of the API.

const NO_CONNECTION = "Could not reach the IT help assistant. Check your connection and try again.";
const TOOK_TOO_LONG = "The IT help assistant took too long to answer. Please try again.";
const BUSY = "The IT help assistant is very busy at the moment. Please try again in a few seconds.";
const UNEXPECTED = "Something went wrong. Please try again.";
const CUT_OFF = "The reply was cut off before it finished. Please try again.";
// Longer than the service's own time limit for the model, so the service's clear message arrives first.
const GIVE_UP_AFTER_MS = 90_000;

// A failure with a message that is safe and useful to show the student as it is.
export class ChatError extends Error {}

// Sends the whole conversation and returns { reply, basis, sources, handover }. `wantsStaff` is true
// when the student pressed "Ask IT staff": the service then makes the offer itself.
//
// The reply is asked for as a stream, and `onProgress` is given each event on the way to it:
// { event: "stage", stage }, { event: "text", text } and { event: "retract" } (see web/stream.py).
// Those are a preview. What is returned is the reply itself, and is the one to keep.
export async function askAssistant(messages, wantsStaff = false, onProgress = () => {}) {
  const response = await send("/api/chat", wantsStaff ? { messages, wants_staff: true } : { messages }, "text/event-stream");
  // Whatever answers may not stream: an error from the service is plain JSON, and so is anything
  // that stands in front of it.
  const streamed = response.ok && (response.headers.get("Content-Type") || "").startsWith("text/event-stream");
  const body = streamed ? await lastEvent(response, onProgress) : await whole(response);
  if (typeof body.reply === "string" && Array.isArray(body.sources)) {
    return body;
  }
  throw new ChatError(UNEXPECTED);
}

// Sends an accepted hand-over and returns { reference }.
export async function sendToStaff(ticket) {
  const body = await whole(await send("/api/tickets", ticket, "application/json"));
  if (typeof body.reference === "string") {
    return body;
  }
  throw new ChatError(UNEXPECTED);
}

async function send(address, content, accept) {
  try {
    return await fetch(address, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: accept },
      body: JSON.stringify(content),
      // Covers the whole answer, a stream to its last event included.
      signal: AbortSignal.timeout(GIVE_UP_AFTER_MS),
    });
  } catch (problem) {
    throw unreachable(problem);
  }
}

function unreachable(problem) {
  return new ChatError(problem.name === "TimeoutError" ? TOOK_TOO_LONG : NO_CONNECTION);
}

// Returns the JSON the service answered with, or throws a ChatError that says what went wrong.
async function whole(response) {
  // Anything in between (a proxy, a captive Wi-Fi sign-in page) can answer instead of the service,
  // so the body is not assumed to be JSON or to have the agreed fields.
  const body = await response.json().catch(() => null);
  if (response.ok && body) {
    return body;
  }
  if (body && typeof body.message === "string") {
    throw new ChatError(body.message);
  }
  // 503 with no message of ours: something in front of the service (the cluster's entry point) turned
  // the request away, which it does when there are too many at once.
  throw new ChatError(response.status === 503 ? BUSY : UNEXPECTED);
}

// Follows a stream to the event that ends it and returns that event if it is the reply. Every event
// before it goes to `onProgress`. Throws a ChatError if the stream ends in an error, or just ends.
async function lastEvent(response, onProgress) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let unread = "";
  try {
    for (;;) {
      const { value, done } = await reader.read().catch((problem) => {
        throw unreachable(problem);
      });
      if (done) {
        throw new ChatError(CUT_OFF);
      }
      unread += value;
      // An event is complete once the blank line after it has arrived.
      for (let end = unread.indexOf("\n\n"); end !== -1; end = unread.indexOf("\n\n")) {
        const event = eventIn(unread.slice(0, end));
        unread = unread.slice(end + 2);
        if (event.event === "reply") {
          return event;
        }
        if (event.event === "error") {
          throw new ChatError(typeof event.message === "string" ? event.message : UNEXPECTED);
        }
        onProgress(event);
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

// One event of the stream as an object; an empty one for anything that is not ours to read.
function eventIn(lines) {
  if (!lines.startsWith("data: ")) {
    return {};
  }
  try {
    const event = JSON.parse(lines.slice("data: ".length));
    return event !== null && typeof event === "object" ? event : {};
  } catch {
    return {};
  }
}
