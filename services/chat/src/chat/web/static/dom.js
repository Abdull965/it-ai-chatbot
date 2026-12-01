// The few ways this page makes elements. Text always goes in as text (textContent), never as HTML:
// everything shown came from the student, the language model or a help page, and none of it is trusted.

export function element(tag, text = "", className = "") {
  const created = document.createElement(tag);
  created.textContent = text;
  if (className) {
    created.className = className;
  }
  return created;
}

// A block of message text. dir="auto" lets the browser lay out Arabic, Hebrew and other
// right-to-left writing the right way round, block by block.
export function textBlock(tag, text = "") {
  const block = element(tag, text);
  block.dir = "auto";
  return block;
}

// A message from the page itself: something went wrong, or something the student should know.
export function notice(text) {
  return element("p", text, "notice");
}
