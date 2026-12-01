// Turns messages into page elements.
//
// Everything shown here came from somewhere untrusted: the student, the language model, or a help page.
// So text is only ever added as text (see dom.js), never as HTML, and a link is only made from an
// address that starts with https://.

import { element, textBlock } from "./dom.js";
import { handoverCard } from "./handover.js";

const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/;
const BULLETED = /^\s*[-*•]\s+(.*)$/;
// **bold** and `code`, the two marks the model uses in steps.
const MARKS = /\*\*([^*]+)\*\*|`([^`]+)`/g;
// Every kind of line ending a reply might use, not only "\n". Zl and Zp are Unicode's own line and
// paragraph separators, written by name so no invisible character has to sit in this file.
const LINE_BREAK = /\r\n|[\n\r\v\f\x85\p{Zl}\p{Zp}]/u;

// What a reply rests on, as the service judged it (second_reading.py), in words for the student.
// A reply that gives no advice (a question, a greeting) has no entry and shows no line.
const BASIS = {
  library: "Judged to be from the help library. The pages are listed below, so you can check.",
  mixed: "Partly from the help library, partly from general IT knowledge that was not checked against it.",
  general: "From general IT knowledge, not checked against the help library. Treat it as a suggestion.",
};

export function studentMessage(text) {
  const message = bubble("student", "You");
  const paragraph = textBlock("p", text);
  paragraph.classList.add("as-typed");
  message.append(paragraph);
  return message;
}

// `conversationNow` gives the conversation as it stands when asked. A hand-over form needs it at the
// moment the student presses Send, which may be several messages after the offer was made.
export function assistantMessage(answer, conversationNow) {
  const message = bubble("assistant", "IT Help Assistant");
  message.append(...replyBlocks(answer.reply));
  // hasOwn: a plain object also answers to names such as "constructor", which are not ours.
  if (Object.hasOwn(BASIS, answer.basis)) {
    message.append(element("p", BASIS[answer.basis], `basis ${answer.basis}`));
  }
  if (answer.sources.length > 0) {
    message.append(sourceList(answer.sources));
  }
  if (answer.handover) {
    message.append(handoverCard(answer.handover, conversationNow));
  }
  return message;
}

// A reply while it is still being written: the same bubble, holding only the words so far. Screen
// readers are not told about it. They are given the finished reply once, when it replaces this,
// instead of the same sentence again every few words.
export function assistantDraft() {
  const message = bubble("assistant", "IT Help Assistant");
  message.classList.add("draft");
  message.setAttribute("aria-hidden", "true");
  return message;
}

export function writeDraft(draft, text) {
  draft.replaceChildren(draft.firstElementChild, ...replyBlocks(text));
}

function bubble(kind, speaker) {
  const article = element("article", "", `message ${kind}`);
  article.append(element("h2", speaker, "speaker"));
  return article;
}

// The reply as paragraphs and lists. Numbered lines become one numbered list each time they appear;
// a list that resumes after a note carries on from its own number instead of starting again at 1.
function replyBlocks(reply) {
  const blocks = [];
  let list = null;
  for (const line of reply.split(LINE_BREAK)) {
    const numbered = line.match(NUMBERED);
    const bulleted = line.match(BULLETED);
    if (numbered || bulleted) {
      const kind = numbered ? "ol" : "ul";
      if (!list || list.localName !== kind) {
        list = document.createElement(kind);
        if (numbered) {
          list.start = Number(numbered[1]);
        }
        blocks.push(list);
      }
      list.append(withMarks("li", numbered ? numbered[2] : bulleted[1]));
    } else if (line.trim() !== "") {
      list = null;
      blocks.push(withMarks("p", line.trim()));
    }
  }
  return blocks;
}

function withMarks(tag, text) {
  const parent = textBlock(tag);
  let position = 0;
  for (const match of text.matchAll(MARKS)) {
    parent.append(text.slice(position, match.index));
    parent.append(match[1] !== undefined ? element("strong", match[1]) : element("code", match[2]));
    position = match.index + match[0].length;
  }
  parent.append(text.slice(position));
  return parent;
}

function sourceList(sources) {
  const section = element("section", "", "sources");
  // "Summarised": the words above are the assistant's, not the page's. The licences these pages are
  // shared under ask that a changed version says it was changed, and is not passed off as the original.
  section.append(element("h3", "Summarised by the assistant from"));
  const list = document.createElement("ul");
  for (const source of sources) {
    const item = document.createElement("li");
    item.append(sourceLink(source));
    if (source.licence) {
      item.append(" (", ...licenceWithLink(source.licence), ")");
    }
    list.append(item);
  }
  section.append(list);
  return section;
}

// A licence is stored as its name and holder followed by the address of its terms. The address is
// made a link, as the licences ask, only if it is one of ours to trust: it starts with https://.
function licenceWithLink(licence) {
  const at = licence.lastIndexOf(" https://");
  if (at === -1) {
    return [licence];
  }
  const terms = element("a", "licence terms");
  terms.href = licence.slice(at + 1);
  terms.target = "_blank";
  terms.rel = "noopener noreferrer";
  terms.append(element("span", " (opens in a new tab)", "visually-hidden"));
  return [licence.slice(0, at).replace(/,\s*$/, ""), ", ", terms];
}

function sourceLink(source) {
  const title = source.title || source.url;
  if (typeof source.url !== "string" || !source.url.startsWith("https://")) {
    return document.createTextNode(title);
  }
  const link = element("a", title);
  link.href = source.url;
  // A new tab, so the chat is not lost; the help site learns nothing about the page that sent the student.
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.append(element("span", " (opens in a new tab)", "visually-hidden"));
  return link;
}
