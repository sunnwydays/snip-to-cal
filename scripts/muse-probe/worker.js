importScripts("chat.js");

let port;
let busy = false;

function status(text, title) {
  chrome.action.setBadgeText({ text });
  chrome.action.setTitle({ title });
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
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: askInChat, args: [null, tab.url, request.tag]
    });
    return { ...result, tab: tab.id };
  }
  if (tabs.length !== 1) return { error: "Keep exactly one signed-in Muse tab open in Brave." };
  const [tab] = tabs;
  if (tab.discarded || tab.frozen || tab.status !== "complete") {
    return { tab: tab.id, error: "Open the Muse tab and let it finish loading, then ask again." };
  }
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id }, func: askInChat, args: [request.question, tab.url]
  });
  if (!result) throw Error("Chat unavailable");
  return { ...result, tab: tab.id };
}

async function handle(connection, request) {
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
