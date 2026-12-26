importScripts("chat.js", "watch.js");

let port;
let busy = false;

function status(text, title) {
  chrome.action.setBadgeText({ text });
  chrome.action.setTitle({ title });
}

const inject = (tab, func, args = []) =>
  chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args }).then(([{ result }]) => result);

function within(ms, promise, late) {
  let timer;
  const timeout = new Promise(resolve => { timer = setTimeout(resolve, ms, late); });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

// Muse can hold a message until its page is visible, and a covered window or one on another
// desktop counts as hidden. Brave can treat the page as visible without moving any window.
async function runAwake(tab, args, late) {
  const target = { tabId: tab.id };
  const hidden = () => within(2000, inject(tab, () => document.hidden), true);
  const asleep = tab.frozen || await hidden();
  try {
    if (asleep) {
      const wake = async () => {
        await chrome.debugger.attach(target, "1.3");
        await chrome.debugger.sendCommand(target, "Emulation.setFocusEmulationEnabled", { enabled: true });
        return true;
      };
      const woke = await within(3000, wake().catch(() => false), false);
      if (!woke || await hidden()) {
        return { error: "Muse is asleep in the background, so nothing was sent. Open it and ask again." };
      }
    }
    // Answer before the Windows host's 70-second limit, so the card can offer Check reply.
    const result = await within(60000 + 4500, inject(tab, askInChat, [...args, Date.now() + 5000]), late);
    if (!result) throw Error("Chat unavailable");
    return result;
  } finally {
    if (asleep) chrome.debugger.detach(target).catch(() => {});
  }
}

// Runs in every frame of a page, in the page's own world so YouTube's player functions are there.
// Says whether this frame has the title, and which video or sound in it is the main one. With a rate, sets its speed.
function mediaSpeed(title, rate) {
  const named = navigator.mediaSession?.metadata?.title === title || document.title.includes(title);
  const all = [];
  (function look(root) {      // players can hide their video inside a component
    all.push(...root.querySelectorAll("video, audio"));
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) look(el.shadowRoot);
  })(document);
  const score = m => (m.paused ? 0 : 4) + (m.muted ? 0 : 2) + (m.duration > 30 ? 1 : 0);     // over silent previews
  const [main] = all.filter(m => m.readyState).sort((x, y) => score(y) - score(x));
  if (!main) return { named };
  if (rate) {
    main.closest(".html5-video-player")?.setPlaybackRate?.(rate);    // so YouTube's own menu agrees
    main.playbackRate = rate;
  }
  return { named, score: score(main), rate: main.playbackRate };
}

const inFrames = (tabId, args, frameIds) => within(1500, chrome.scripting.executeScript({
  target: frameIds ? { tabId, frameIds } : { tabId, allFrames: true }, world: "MAIN", func: mediaSpeed, args,
}).catch(() => []), []);

// Reads the speed of whatever plays with this title, on any site, or sets it when there is a rate.
async function speed({ title, rate }) {
  if (!title) return { error: "It has no title to look for." };
  const tabs = (await chrome.tabs.query({ url: "*://*/*" })).filter(t => !t.discarded && !t.frozen);
  const titled = tabs.filter(t => t.title?.includes(title));
  // A page can name what it plays without putting that in its own title. Only look into ones that may be playing.
  const others = tabs.filter(t => !titled.includes(t) && (t.audible || t.active));
  for (const group of [titled, others]) {
    const found = (await Promise.all(group.map(async tab => {
      const frames = await inFrames(tab.id, [title, null]);
      if (!frames.some(f => f.result?.named)) return [];
      return frames.filter(f => f.result?.rate).map(f => ({ ...f.result, tab, frame: f.frameId }));
    }))).flat().sort((x, y) => y.score - x.score);
    if (!found.length) continue;
    const [best] = found;
    if (!rate) return { rate: best.rate };
    const ask = async to => (await inFrames(best.tab.id, [title, to], [best.frame]))[0]?.result?.rate;
    let now;
    for (let tries = 0; tries < 2 && now !== rate; tries++) {   // some players put theirs back once
      await ask(rate);
      await new Promise(resolve => setTimeout(resolve, 120));   // here, as a background page's timers are slow
      now = await ask(null);
    }
    return now ? { rate: now } : { error: "The page didn't answer." };
  }
  return { error: "Couldn't find it in a tab." };
}

async function dispatch(request) {
  const tabs = await chrome.tabs.query({ url: "https://muse.ai/*" });
  if (request.openTab !== undefined) {
    const tab = tabs.find(t => t.id === request.openTab);
    if (!tab) return { error: "The original Muse tab closed." };
    await chrome.tabs.update(tab.id, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
    return {};
  }
  if (request.checkTab !== undefined) {
    const tab = tabs.find(t => t.id === request.checkTab);
    if (!tab) return { error: "The original Muse tab closed." };
    const late = { tag: request.tag, error: "Muse isn't responding. Open the chat to check." };
    return { ...await runAwake(tab, [null, tab.url, request.tag], late), tab: tab.id };
  }
  if (tabs.length !== 1) return { error: "Keep exactly one signed-in Muse tab open in Brave." };
  const [tab] = tabs;
  if (tab.discarded || tab.status !== "complete") {
    return { tab: tab.id, error: "Open the Muse tab and let it finish loading, then ask again." };
  }
  const tag = crypto.randomUUID().slice(0, 8);
  const late = { tag, error: "Muse stopped responding. Check the chat before asking again." };
  return { ...await runAwake(tab, [request.question, tab.url, tag], late), tab: tab.id };
}

async function handle(connection, request) {
  if (request.speed || request.watch) {    // nothing to do with Muse, so its badge stays as it is
    const late = { error: "The page didn't answer." };
    const answer = await (request.speed ? speed(request.speed) : within(4000, watch(request.watch), late)).catch(() => late);
    if (port === connection) connection.postMessage({ ...answer, id: request.id });
    return;
  }
  if (busy) {
    connection.postMessage({ id: request.id, error: "Muse is busy." });
    return;
  }
  busy = true;
  status("...", "Waiting for Muse");
  let answer;
  try {
    answer = await dispatch(request);
  } catch {
    answer = { error: "Lost the Muse tab. Check the chat before asking again." };
  } finally {
    busy = false;
  }
  if (port !== connection) return;
  status(answer.error ? "!" : "", answer.error || "Jarvis connected to Muse");
  connection.postMessage({ ...answer, id: request.id });
}

function connect() {
  if (port) return;
  port = chrome.runtime.connectNative("com.jarvis.muse");
  port.onMessage.addListener(handle.bind(null, port));
  port.onDisconnect.addListener(() => {
    port = null;
    status("OFF", chrome.runtime.lastError?.message || "Click to reconnect Jarvis");
  });
  status("", "Jarvis connected to Muse");
}

chrome.action.onClicked.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
connect();
