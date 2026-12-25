/**
 * @name JarvisLink
 * @author sunny
 * @version 1.0.0
 * @description Lets Jarvis on this PC look up chats, send a message you asked for, and show recent ones.
 */

// Keeps one request open to Jarvis (discord_link.py). Its answer is the next job, and the job's result goes in the
// next request. A job is never done twice, and a result that can't be delivered is dropped.

const RETRY_MS = 2000;
const TIMEOUT_MS = 60000; // must be a number: "no limit" falls back to Node's 5 seconds
const DM = 1;
const GROUP = 3;
const EPOCH = 1420070400000; // Discord ids hold the time they were made, counted from 2015

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

module.exports = class JarvisLink {
  start() {
    this.running = { on: true, abort: null };
    this.loop(this.running);
  }

  stop() {
    this.running.on = false;
    this.running.abort?.abort();
  }

  async loop(run) {
    let result = null;
    while (run.on) {
      try {
        const job = await this.next(run, result);
        result = null;
        if (run.on && job.id) result = await this.work(job);
      } catch {
        result = null;
        if (run.on) await sleep(RETRY_MS); // Jarvis is closed
      }
    }
  }

  async next(run, result) {
    // Read each time: the port and key change whenever Jarvis starts.
    const file = require('path').join(process.env.LOCALAPPDATA, 'Jarvis', 'Discord', 'link.json');
    const { port, key } = JSON.parse(require('fs').readFileSync(file, 'utf8'));
    const body = JSON.stringify(result);
    run.abort = new AbortController();
    const res = await BdApi.Net.fetch(`http://127.0.0.1:${port}/`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Content-Length': String(new TextEncoder().encode(body).length), // without it the body is sent in chunks
        'X-Jarvis-Key': key,
      },
      body,
      timeout: TIMEOUT_MS,
      redirect: 'error',
      signal: run.abort.signal,
    });
    if (res.status !== 200) throw new Error(`Jarvis said ${res.status}`);
    return res.json();
  }

  async work(job) {
    const jobs = { chats: this.chats, open: this.open, send: this.send, delete: this.remove, read: this.read, unread: this.unread };
    try {
      if (!Object.hasOwn(jobs, job.do)) throw new Error(`JarvisLink can't do "${job.do}"`);
      return { id: job.id, value: await jobs[job.do].call(this, job) };
    } catch (err) {
      return { id: job.id, error: err?.body?.message || err?.message || String(err) };
    }
  }

  // ---------- Discord ----------
  store(name) {
    const store = BdApi.Webpack.getStore(name);
    if (!store) throw new Error(`Discord has changed: no ${name}`);
    return store;
  }

  module(...keys) {
    const found = BdApi.Webpack.getByKeys(...keys);
    if (!found) throw new Error(`Discord has changed: no ${keys[0]}`);
    return found;
  }

  // How a person or a chat is shown: { id: channel id or null, user, kind, title, handle, names }.
  person(userId, channelId) {
    const u = this.store('UserStore').getUser(userId);
    if (!u) return null;
    const nick = this.store('RelationshipStore').getNickname(userId);
    return {
      id: channelId || null, user: userId, kind: 'dm', title: nick || u.globalName || u.username,
      handle: `@${u.username}`, names: [nick, u.globalName, u.username].filter(Boolean), bot: !!(u.bot || u.system),
    };
  }

  describe(channel) {
    if (channel.type === DM) return this.person(channel.recipients[0], channel.id);
    if (channel.type === GROUP) {
      const people = channel.recipients.map((id) => this.person(id)?.title).filter(Boolean);
      return {
        id: channel.id, user: null, kind: 'group', title: channel.name || people.join(', '),
        handle: `group of ${channel.recipients.length + 1}`, names: channel.name ? [channel.name] : [],
      };
    }
    const guild = this.store('GuildStore').getGuild(channel.guild_id);
    return {
      id: channel.id, user: null, kind: 'channel', title: `#${channel.name}`, handle: guild?.name || 'server', names: [],
      guild: channel.guild_id,
    };
  }

  // Friends, open DMs and group chats, newest first, plus the server channels Jarvis has a short name for.
  chats({ channels = [] }) {
    const ChannelStore = this.store('ChannelStore');
    const out = [];
    const seen = new Set();
    for (const c of ChannelStore.getSortedPrivateChannels()) {
      if (c.type !== DM && c.type !== GROUP) continue;
      if (c.type === DM) seen.add(c.recipients[0]);
      out.push(this.describe(c));
    }
    for (const id of this.store('RelationshipStore').getFriendIDs()) if (!seen.has(id)) out.push(this.person(id));
    for (const id of channels) {
      const c = ChannelStore.getChannel(id);
      if (c && c.type !== DM && c.type !== GROUP) out.push(this.describe(c));
    }
    return out.filter(Boolean);
  }

  // Your chat with a friend, made if there is none yet. Returns its channel id.
  async open({ user }) {
    const existing = this.store('ChannelStore').getDMFromUserId(user);
    if (existing) return existing;
    const opener = this.module('ensurePrivateChannel', 'openPrivateChannel');
    const got = await opener.ensurePrivateChannel(user);
    const id = typeof got === 'string' ? got : got?.id;
    if (!id) throw new Error("Discord couldn't open that chat");
    return id;
  }

  async send({ channel, text }) {
    if (!this.store('ChannelStore').getChannel(channel)) throw new Error('That chat is gone');
    const actions = this.module('sendMessage', 'editMessage');
    const message = { content: text, tts: false, invalidEmojis: [], validNonShortcutEmojis: [] };
    try {
      // false: send now. Otherwise Discord waits until the chat has been opened, which could be hours later.
      const res = await actions.sendMessage(channel, message, false, {});
      return { message: res?.body?.id || null };
    } catch (err) {
      if (err?.status >= 400 && err.status < 500) throw err; // Discord refused it
      return { message: null }; // it may have arrived
    }
  }

  async remove({ channel, message }) {
    await this.module('deleteMessage', 'sendMessage').deleteMessage(channel, message);
    return true;
  }

  // ---------- reading: none of this opens a chat or marks anything as read ----------

  // Without a connection the unread counts are old, and "nothing new" would be a guess.
  online() {
    if (!this.store('GatewayConnectionStore').isConnected()) throw new Error("Discord isn't connected right now");
  }

  unreadIn(channel) {
    const reads = this.store('ReadStateStore');
    // In a DM or group every new message counts as a mention, which is the badge Discord shows. Old chats can still be
    // flagged as unread with no badge, so the flag only matters in a server channel.
    const count = reads.getMentionCount(channel);
    if (count || [DM, GROUP].includes(this.store('ChannelStore').getChannel(channel)?.type)) return count;
    if (this.store('UserGuildSettingsStore').isChannelMuted(null, channel)) return 0;
    return reads.hasUnread(channel) ? Math.max(1, reads.getUnreadCount(channel)) : 0;
  }

  // The latest messages, newest first, straight from Discord's server.
  async latest(channel, limit) {
    // The general web library Discord includes has these names too, but not your sign-in. It also has getXHR.
    const http = BdApi.Webpack.getAllByKeys('get', 'post', 'put', 'patch', 'del', { searchExports: true }).find((h) => !h.getXHR);
    if (!http) throw new Error('Discord has changed: no web requests');
    const res = await http.get({ url: `/channels/${channel}/messages`, query: { limit } });
    if (!Array.isArray(res?.body)) throw new Error("Discord didn't return the messages");
    const me = this.store('UserStore').getCurrentUser().id;
    return res.body.map((m) => ({
      author: this.person(m.author.id)?.title || m.author.global_name || m.author.username,
      mine: m.author.id === me, at: Date.parse(m.timestamp), text: this.words(m),
    }));
  }

  // A message as plain text: names instead of ids, and a word for what isn't text.
  words(m) {
    if (m.type === 3) return '[call]';
    const names = Object.fromEntries((m.mentions || []).map((u) => [u.id, u.global_name || u.username]));
    const text = (m.content || '')
      .replace(/<@!?(\d+)>/g, (_, id) => `@${names[id] || 'someone'}`)
      .replace(/<#(\d+)>/g, (_, id) => `#${this.store('ChannelStore').getChannel(id)?.name || 'channel'}`)
      .replace(/<a?(:\w+:)\d+>/g, '$1');
    const extras = (m.attachments || []).map((a) => (/^image/.test(a.content_type || '') ? '[picture]' : `[${a.filename || 'file'}]`));
    if (m.sticker_items?.length) extras.push('[sticker]');
    if (m.poll) extras.push('[poll]');
    if (!text && !extras.length) extras.push(m.message_snapshots ? '[forwarded message]' : m.embeds?.length ? '[link]' : '[no text]');
    return [text, ...extras].filter(Boolean).join(' ');
  }

  async read({ channel, limit }) {
    this.online();
    return { unread: this.unreadIn(channel), messages: await this.latest(channel, limit) };
  }

  // DMs and groups with something new, the latest first, and the last message of the first few. "limit" is how many.
  // Bots are left out: their DMs are mostly news from servers.
  async unread({ limit }) {
    this.online();
    const all = this.chats({}).filter((c) => c.id && !c.bot).map((c) => ({ ...c, unread: this.unreadIn(c.id) })).filter((c) => c.unread);
    const at = (id) => Number(BigInt(this.store('ReadStateStore').lastMessageId(id) || 0) >> 22n) + EPOCH;
    all.sort((a, b) => at(b.id) - at(a.id));
    const shown = await Promise.all(all.slice(0, limit).map(async (c) => {
      try {
        return { ...c, last: (await this.latest(c.id, 1))[0] || null };
      } catch {
        return { ...c, last: null }; // still say that it is unread
      }
    }));
    return { total: all.length, chats: shown };
  }
};
