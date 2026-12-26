// "Tell me when this is done": looks at a page and says whether it is still working. It never changes anything there.

// Runs in the page, in a world of the extension's own that lasts as long as the page does.
function readPage() {
  const kept = globalThis.jarvis ??= {};
  if (!kept.ended) {      // when a long request last ended, such as the one a chat's reply comes in through
    kept.ended = 1;
    new PerformanceObserver(list => {
      for (const e of list.getEntries()) if (e.duration > 1500) kept.ended = performance.timeOrigin + e.responseEnd;
    }).observe({ type: "resource" });
  }
  const stop = /^(stop|interrupt|abort)\b(?!.*\b(shar|record|video|music|play|listen|audio|mic|camera|follow|watch|notif|dictat|voice|speak|read|track|sync|kernel|timer|alarm))/i;
  const cancel = /^cancel (the |this |current )*(upload|export|download|render|import|generat|request|run\b|workflow|deploy|build|job|process|conver|transcri|task|scan|reply|response)/i;
  const allow = /^(always allow|allow( once| always| for (this|the) \w+)?|approve|deny)$/i;
  const named = [...document.querySelectorAll('button, [role="button"]')]
    .filter(b => !b.disabled && b.ariaDisabled !== "true")
    .map(b => ({ b, name: (b.ariaLabel || b.title || b.textContent).trim().slice(0, 60) }));
  const shown = ({ b }) => b.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  return {
    stop: named.some(x => (stop.test(x.name) || cancel.test(x.name) || /^stop[-_]?button$/i.test(x.b.dataset.testid)) && shown(x)),
    streaming: !!document.querySelector('[data-is-streaming="true"], .result-streaming'),    // marks Claude and ChatGPT put on a reply
    asks: named.some(x => allow.test(x.name) && shown(x)),
    size: document.body.textContent.length,
    ended: kept.ended, hidden: document.hidden, path: location.pathname,
  };
}

// Runs in the page. Takes the box you dragged, in screen pixels from the page's top left corner, and keeps the largest
// parts of the page whose text is mostly inside it. A canvas, video or embedded page has no text to read: that takes a picture.
function takeSpot([left, top, width, height]) {
  const view = visualViewport, scale = devicePixelRatio * view.scale;
  const x = left / scale + view.offsetLeft, y = top / scale + view.offsetTop, w = width / scale, h = height / scale;
  const box = { left: x, top: y, right: x + w, bottom: y + h };
  const both = (a, b) => ({ left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom) });
  const area = r => Math.max(0, r.right - r.left) * Math.max(0, r.bottom - r.top);
  const range = document.createRange(), clips = new Map(), known = new Map();
  const clip = el => {        // what a part that scrolls, or the window, lets you see
    if (!el) return { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
    if (!clips.has(el)) clips.set(el, getComputedStyle(el).overflow === "visible" ? clip(el.parentElement) : both(clip(el.parentElement), el.getBoundingClientRect()));
    return clips.get(el);
  };
  // Where its text and bars are. The part itself is often as wide as the page.
  const written = el => {
    if (known.has(el)) return known.get(el);
    const rects = [], words = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) if (words.currentNode.data.trim()) {
      range.selectNodeContents(words.currentNode);
      rects.push(both(range.getBoundingClientRect(), clip(words.currentNode.parentElement)));
    }
    for (const bar of [el, ...el.querySelectorAll("*")]) if (bar.matches('progress, [role="progressbar"]')) rects.push(both(bar.getBoundingClientRect(), clip(bar.parentElement)));
    known.set(el, rects.filter(area));
    return known.get(el);
  };
  const total = rects => rects.reduce((sum, r) => sum + area(r), 0);
  const inside = el => total(written(el).map(r => both(r, box)));
  const mostlyIn = el => inside(el) > 0 && inside(el) >= 0.6 * total(written(el));
  const allIn = el => written(el).every(r => area(both(r, box)) >= 0.5 * area(r));
  const found = new Set(), near = new Set();
  let unreadable = 0;
  for (let i = 0; i < 12; i++) for (let j = 0; j < 12; j++) {
    const point = [x + w * (i + 0.5) / 12, y + h * (j + 0.5) / 12];
    let el = document.elementFromPoint(...point);
    for (let inner; (inner = el?.shadowRoot?.elementFromPoint(...point)) && inner !== el;) el = inner;
    if (el?.matches("canvas, video, iframe, embed, object")) unreadable++;
    else if (el && mostlyIn(el)) {
      while (el.parentElement && allIn(el.parentElement)) el = el.parentElement;
      found.add(el);
    } else if (el && inside(el)) near.add(el);
  }
  if (unreadable > 72) return { picture: true };
  if (!found.size) {        // a box round one word of a line: take the line
    const [line] = [...near].filter(el => total(written(el)) <= 12 * w * h).sort((a, b) => total(written(a)) - total(written(b)));
    if (!line) return { picture: true };
    found.add(line);
  }
  const spots = [...found].filter(el => ![...found].some(other => other !== el && other.contains(el)));
  spots.sort((a, b) => a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
  (globalThis.jarvis ??= {}).spots = spots.map(el => {
    const above = [];       // a page that swaps the whole part for another one leaves what was around it
    for (let up = el.parentElement; up && up !== document.body && above.length < 3; up = up.parentElement) above.push(up);
    return { el, above };
  });
  return { taken: true };
}

// Runs in the page. What the parts kept by takeSpot say now.
function readSpot() {
  const spots = globalThis.jarvis?.spots;
  if (!spots) return { lost: true };      // the page was loaded again
  const parts = new Set();
  for (const { el, above } of spots) {
    const now = el.isConnected ? el : above.find(up => up.isConnected);
    if (now?.checkVisibility()) parts.add(now);
  }
  const said = [...parts].map(el => {
    const text = el.innerText ?? el.textContent;
    const bars = [el, ...el.querySelectorAll("*")].filter(b => b.matches('progress, [role="progressbar"]'));
    const shares = /\d\s?%/.test(text) ? [] : bars.map(b =>
      b.matches("progress") ? b.position : b.ariaValueNow ? b.ariaValueNow / (b.ariaValueMax || 100) : -1);     // -1: it doesn't say
    return [text, ...shares.filter(share => share >= 0).map(share => Math.floor(share * 100) + "%")].join("\n");
  });
  return { text: said.join("\n").slice(-4000), gone: !parts.size };
}

// For a page that only draws while you can see it: let it, for a moment. Brave shows its debugging bar meanwhile.
async function awake(tab, read) {
  const target = { tabId: tab.id };
  await chrome.debugger.attach(target, "1.3");
  try {
    await chrome.debugger.sendCommand(target, "Emulation.setFocusEmulationEnabled", { enabled: true });
    await new Promise(resolve => setTimeout(resolve, 1200));
    return await read();
  } finally {
    chrome.debugger.detach(target).catch(() => {});
  }
}

async function look(tab, { box, spot, wake }) {
  const about = { tab: tab.id, title: tab.title, site: tab.url && new URL(tab.url).hostname };
  if (tab.discarded) {
    await chrome.tabs.reload(tab.id);       // Brave unloaded it to save memory
    return { ...about, asleep: true };
  }
  if (tab.frozen && !wake) return { ...about, asleep: true };
  const read = async () => {
    if (box) {
      const taken = await inject(tab, takeSpot, [box]);
      if (!taken?.taken) return taken;
    }
    const page = await inject(tab, readPage);
    return page && (box || spot) ? { ...page, ...await inject(tab, readSpot) } : page;
  };
  const seen = await (wake ? awake(tab, read) : read());
  return seen ? { ...about, ...seen } : { ...about, error: "The page didn't answer." };
}

// title: the window you are in, to find its tab. sites: every tab open on them. tab: one found earlier.
async function watch({ title, sites, tab: id, show, over, ...how }) {
  if (sites) {
    const tabs = await chrome.tabs.query({ url: sites });
    return { tabs: await Promise.all(tabs.filter(t => !t.discarded && !t.frozen).map(t =>
      within(1500, look(t, {}), null).catch(() => null))).then(all => all.filter(Boolean)) };
  }
  let tab;
  if (title !== undefined) {
    const plain = text => text.replace(/\s+/g, " ").trim();
    const last = (await chrome.windows.getLastFocused().catch(() => null))?.id;       // two windows can have the same title
    const here = (await chrome.tabs.query({ active: true })).filter(t => t.title && plain(title).startsWith(plain(t.title)));
    [tab] = here.sort((a, b) => b.title.length - a.title.length || (b.windowId === last) - (a.windowId === last));
    if (!tab) return { error: "No tab matches that window." };
  } else {
    tab = await chrome.tabs.get(id).catch(() => null);
    if (!tab) return { closed: true };
  }
  if (show) {
    await chrome.tabs.update(tab.id, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
    return { tab: tab.id, title: tab.title };
  }
  // While it is being watched, Brave mustn't unload it to save memory
  if (tab.autoDiscardable === !over) await chrome.tabs.update(tab.id, { autoDiscardable: !!over }).catch(() => {});
  return over ? {} : look(tab, how);
}
