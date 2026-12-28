// What is typed in this app is a formula, a name or a number, which no browser should underline or put right; a box for a sentence
// says data-words. It is done to the element because Preact sets properties: there is a text, and so true
function asCode(box) {
  if (!box.matches("input, textarea") || "words" in box.dataset) return;
  box.spellcheck = false;
  box.setAttribute("autocorrect", "off");
  box.setAttribute("autocapitalize", "off");
}
new MutationObserver((changes) => {
  for (const node of changes.flatMap((c) => [...c.addedNodes])) if (node.querySelectorAll) [node, ...node.querySelectorAll("input, textarea")].forEach(asCode);
}).observe(document.body, { childList: true, subtree: true });
addEventListener("focusin", (e) => asCode(e.target), true);  // one that gets the keyboard as it is made
