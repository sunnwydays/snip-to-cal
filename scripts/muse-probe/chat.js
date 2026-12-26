// Runs in the existing Muse tab, even on another desktop. No clipboard or focus changes.
async function askInChat(question, url, tag, startBy) {
  const checking = question === null && !!tag;
  tag ||= crypto.randomUUID().slice(0, 8);
  // Only read the response between this request's boundaries, after the outgoing prompt.
  const start = "BEGIN-" + tag;
  const end = "END-" + tag;
  function readReply() {
    const text = document.body.innerText;
    const from = text.lastIndexOf(start);
    const to = text.lastIndexOf(end);
    if (from <= text.indexOf(end) || to <= from) return null;
    const reply = text.slice(from + start.length, to).trim();
    return reply && reply.length <= 32000 ? { reply } : null;
  }
  const unconfirmed = { tag, error: "Reply unconfirmed. Check Muse before asking again." };
  if (checking) return readReply() || unconfirmed;

  const visible = selector => [...document.querySelectorAll(selector)].filter(el => el.checkVisibility());
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  const current = () => location.href === url;
  if (!current()) return { error: "The Muse chat changed. Check the tab." };

  // A script held up by a sleeping tab must not send after the card gave up.
  if (Date.now() > startBy) return { error: "Muse woke up too late, so nothing was sent. Ask again." };
  if (!question) return { error: "Empty question." };
  const stillSending = () => visible('[role="status"]').some(el => /still sending/i.test(el.innerText));
  const pending = { error: "Muse is still sending. Check the chat before asking again." };
  const stillWorking = () => visible('button, [role="button"]').some(el =>
    /^(stop|stop generating)$/i.test((el.ariaLabel || el.title || el.innerText).trim()));
  // The last reply is shown as soon as its end line appears, so Muse may still be finishing it.
  const waitBy = startBy + 10000;
  while ((stillSending() || stillWorking()) && Date.now() < waitBy) await pause(500);
  if (stillSending()) return pending;
  if (stillWorking()) return { error: "Muse is still working on a message." };
  if (!current()) return { error: "The Muse chat changed. Check the tab." };
  if (Date.now() > waitBy + 2000) return { error: "Muse woke up too late, so nothing was sent. Ask again." };

  const boxes = visible('textarea, [contenteditable="true"], [contenteditable="plaintext-only"]');
  if (boxes.length !== 1) return { error: "Check that Muse is signed in and a chat is open." };
  const [box] = boxes;
  const textarea = box instanceof HTMLTextAreaElement;
  const value = () => textarea ? box.value : box.textContent;
  const composer = box.closest("form") || box.parentElement;
  const hasAttachment = () =>
    composer.querySelector('img, video, [aria-label*="remove" i]') ||
    [...document.querySelectorAll('input[type=file]')].some(input => input.files.length);
  if (box.disabled || box.readOnly || value().length || hasAttachment()) {
    return { error: "Clear the draft or attachments in Muse first." };
  }

  const prompt = question + "\n\nFor the Jarvis display, put " + start +
    " on a line by itself before your answer and " + end + " on a line by itself after it.";
  if (textarea) {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, prompt);
  } else {
    box.textContent = prompt;
  }
  box.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: prompt }));

  // A suspended tab must not click Send minutes later when it wakes up.
  const sendBy = Date.now() + 5000;
  for (let i = 0; i < 8; i++) {
    await pause(250);
    if (Date.now() > sendBy || !current() || !box.isConnected || value() !== prompt || hasAttachment()) break;
    const buttons = visible('button, [role="button"]').filter(el =>
      /^(send|send message|send prompt)$/i.test((el.ariaLabel || el.title || el.innerText).trim())
      && !el.disabled && el.ariaDisabled !== "true");
    if (buttons.length !== 1 || (box.form && buttons[0].form !== box.form)) continue;
    buttons[0].click();
    const deadline = startBy + 55000;    // any wait above comes out of this
    while (Date.now() < deadline) {
      await pause(500);
      if (location.href !== url) break;
      const result = readReply();
      if (result) return result;
    }
    return stillSending() ? { ...pending, tag } : unconfirmed;
  }
  return { error: "Could not send. Check for a draft in Muse." };
}
