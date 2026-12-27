importScripts("chat.js");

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

const MUSIC = ["youtubemusic", "spotify", "soundcloud"];
const SITES = [...MUSIC, "youtube", "netflix", "twitch"];
const plain = text => (text || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
let lastPaused;     // the tab we paused last, so "resume" goes back to that one

function siteOf(tab) {
  const host = new URL(tab.url).hostname;
  return host === "music.youtube.com" ? "youtubemusic" : host.split(".").at(-2) || host;
}

// Runs in every frame, like mediaSpeed. Says what the frame's main video or sound is, and plays or pauses it if asked.
async function mediaPlay(action) {
  const about = navigator.mediaSession?.metadata;
  const all = [];
  (function look(root) {
    all.push(...root.querySelectorAll("video, audio"));
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) look(el.shadowRoot);
  })(document);
  const score = m => (m.paused ? 0 : 4) + (m.muted ? 0 : 2) + (m.duration > 30 ? 1 : 0);
  const [main] = all.filter(m => m.readyState).sort((x, y) => score(y) - score(x));
  if (main && action === "pause") main.pause();
  if (main && action === "play") await main.play().catch(() => {});
  return { title: about?.title, artist: about?.artist, found: !!main, score: main && score(main),
           playing: !!main && !main.paused };
}

// Plays or pauses one tab: by its id, its site ("YouTube Music"), "music", "video", or words in its title.
async function playPause({ name, action, tab: id }) {
  const inTab = (tab, act, frameIds) => within(1500, chrome.scripting.executeScript({
    target: frameIds ? { tabId: tab.id, frameIds } : { tabId: tab.id, allFrames: true },
    world: "MAIN", func: mediaPlay, args: [act],
  }).catch(() => []), []);
  const key = plain(name), pausing = action === "pause";
  const every = (await chrome.tabs.query({ url: "*://*/*" })).filter(t => !t.discarded && !t.frozen);
  const bySite = id !== undefined && id !== null ? t => t.id === id
    : key === "music" ? t => MUSIC.includes(siteOf(t))
    : key === "video" ? t => !MUSIC.includes(siteOf(t))
    : t => siteOf(t) === key;
  let tabs = every.filter(bySite), words = [];
  if (!tabs.length && !SITES.includes(key) && key !== "music" && key !== "video" && (id ?? null) === null) {
    tabs = every;
    words = name.toLowerCase().split(/\s+/).map(plain).filter(Boolean);
    if (!words.length) return { error: "Nothing to look for." };
  }
  const matched = tabs;
  if (key === "video" || words.length) {      // don't look into every open page
    const titled = t => words.length && words.every(w => plain(t.title).includes(w));
    tabs = tabs.filter(t => t.audible || t.active || titled(t) || (!pausing && !words.length));
  }
  tabs.sort((x, y) => (y.id === lastPaused) - (x.id === lastPaused) || (y.lastAccessed || 0) - (x.lastAccessed || 0));
  const found = (await Promise.all(tabs.slice(0, 12).map(async tab => {
    const frames = (await inTab(tab, null)).filter(f => f.result);
    const about = frames.find(f => f.result.title)?.result;
    const text = plain([tab.title, about?.title, about?.artist].join(" "));
    if (!words.every(w => text.includes(w))) return [];
    return frames.filter(f => f.result.found)
      .map(f => ({ ...f.result, title: about?.title || tab.title, tab, frame: f.frameId }));
  }))).flat();
  if (!found.length) {
    // Some players keep their sound out of the page. If no other tab makes sound, Windows' own control is safe to use
    const alone = !words.length && matched.length > 0
      && !every.some(t => t.audible && !matched.includes(t));
    return { error: "Couldn't find it in a Brave tab.", alone };
  }
  const able = found.filter(f => f.playing === pausing);
  if (!able.length) return { already: true, title: found[0].title };
  if (pausing) able.sort((x, y) => y.score - x.score);     // sorting keeps the latest tab first among equals
  const [best] = able;
  const after = (await inTab(best.tab, action, [best.frame]))[0]?.result;
  if (!after || after.playing === pausing) return { error: "The page didn't take that." };
  if (pausing) lastPaused = best.tab.id;
  return { done: true, title: best.title, tab: best.tab.id };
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
  if (request.speed) {    // nothing to do with Muse, so its badge stays as it is
    const answer = await speed(request.speed).catch(() => ({ error: "The page didn't answer." }));
    if (port === connection) connection.postMessage({ ...answer, id: request.id });
    return;
  }
  if (request.media) {
    const answer = await playPause(request.media).catch(() => ({ error: "The page didn't answer." }));
    if (port === connection) connection.postMessage({ ...answer, media: true, id: request.id });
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
  status(answer.error ? "!" : "", answer.error || "Summon connected to Muse");
  connection.postMessage({ ...answer, id: request.id });
}

function connect() {
  if (port) return;
  port = chrome.runtime.connectNative("com.summon.muse");
  port.onMessage.addListener(handle.bind(null, port));
  port.onDisconnect.addListener(() => {
    port = null;
    status("OFF", chrome.runtime.lastError?.message || "Click to reconnect Summon");
  });
  status("", "Summon connected to Muse");
}

chrome.action.onClicked.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
connect();
