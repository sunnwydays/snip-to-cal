"""The cards of watch.py in the corner: what Summon is waiting for, and a popup once there is something to tell.

bar.py calls tick() many times a second. Cards are only touched on tkinter's thread; what a button starts can take a
while, so it runs on its own.
"""
import threading
import time

from PIL import Image

import actions
import router
import watch
from ai_usage import away
from glass import CAPTION_SIZE, DIM, DOTS, THUMB_H, WARN, Card, _cursor

OPEN_S = 5              # a new one's card shows this long, then shrinks to a pill
LINGER_S = 0.35         # it stays open this long after the mouse leaves
SEEN_S = 8              # a popup goes once you've had the thing itself in front of you this long
SEEN_EVERY_S = 0.5      # how often it looks whether you do
FROM_BAR_S = 3          # a card this soon after you asked comes over from where the bar was
MOST = 4                # things on one card
SLOW_MS = 400           # a button that takes longer than this gets a card that says it is at work
BLUE, AMBER = (100, 170, 255, 255), (255, 190, 72, 255)
WIDEST, THINNEST = 190 / THUMB_H, 44 / THUMB_H      # the shapes of picture a card shows without cutting any off


class WatchCards:
    def __init__(self, bar, tone):
        self.bar, self.tone = bar, tone
        self.card = self.popup = None
        self.waiting, self.told = None, []      # what is on each, to know when to redraw
        self.small, self.open_until = False, 0
        self.troubled = set()
        self.seen, self.looked_at = {}, 0       # id -> seconds you've been looking at it since it was done
        self.opened = self.opened_was = None    # the news whose "•••" is open, and when the popup was last drawn

    def tick(self):
        if not (watch.running or self.card or self.popup):
            return
        self._forget_seen()
        self._show_news([w for w in watch.running if w.news])
        self._show_waiting([w for w in watch.running if not (w.news and w.news.final)])

    # ------------------------------------------------------------ what it waits for

    def _show_waiting(self, waiting):
        now, card = time.time(), self.card if self.card and self.card.shown else None
        for w in waiting:
            if w.trouble and w.id not in self.troubled:
                w.fresh, w.hidden = True, False
        self.troubled = {w.id for w in waiting if w.trouble}
        fresh = [w for w in waiting if w.fresh]
        if fresh:
            self.open_until = now + OPEN_S
            for w in fresh:
                w.fresh = False
        shown = sorted((w for w in waiting if not w.hidden), key=lambda w: not w.trouble)
        if not shown:
            self.card = self.waiting = None
            if card:
                card.close()
                self.bar.restack()
            return
        if card and _on(card):
            self.open_until = max(self.open_until, now + LINGER_S)
        small, first = now >= self.open_until, shown[0]
        # Haiku picked it, so the card offers "Wrong"
        doubtful = {w.id for w in shown if (self.bar.made.get(w.id) or {}).get("haiku")}
        state = (small, first.name, first.progress, bool(first.trouble), len(shown)) if small else \
            (small, [(w.id, w.name, w.goal, w.progress, w.trouble, id(w.picture)) for w in shown], doubtful)
        if card and state == self.waiting:
            return
        reshape = small != self.small
        self.waiting, self.small = state, small

        def build():
            card._thumbs.clear()        # they go by a picture's id, which a later one can have too
            if small:
                card.pill(f"{first.name} · {first.progress}" if first.progress else f"Waiting for {first.name}",
                          f"+{len(shown) - 1}" if len(shown) > 1 else "", dot=AMBER if first.trouble else BLUE)
                return
            for i, w in enumerate(shown[:MOST]):
                if i:
                    card.separator()
                card.label(f"Waiting for {w.name}", bold=True)
                card.label(w.trouble or " · ".join(filter(None, (w.goal, w.progress))), fg=WARN if w.trouble else DIM,
                           size=CAPTION_SIZE)
                if w.picture:
                    card.buttons([(_whole(w.picture), lambda w=w: self._open(w))])
                buttons = [("Stop", lambda w=w: self._stop(w))]
                buttons.append(("Hide", lambda w=w: setattr(w, "hidden", True)))
                if w.id in doubtful:
                    buttons.append(("Wrong", lambda w=w: self._wrong(w)))
                card.buttons(buttons)
            if len(shown) > MOST:
                card.label(f"+ {len(shown) - MOST} more", fg=DIM)

        if card:
            card.update(build, glide=reshape)
            self.bar.restack()      # what is above it makes room
            return
        self.card = card = Card(self.bar.root)
        card.arrange = self.bar.arrange
        from_bar = fresh and self.bar.sent_middle and now - self.bar.sent_at < FROM_BAR_S
        card.show(build, icon="watch", glide_from=self.bar.spot() if from_bar else None)
        self.bar.restack()

    # ------------------------------------------------------------ what there is to tell

    def _show_news(self, told):
        state = [(w.id, w.news.title, w.news.line, w.news.good, w.news.final, w.news.then, id(w.news)) for w in told]
        if state == self.told and self.opened is self.opened_was and (not told or self.popup and self.popup.shown):
            return
        self.opened_was = self.opened
        prev = set(self.told)
        fresh = [w for w, key in zip(told, state) if key not in prev]
        self.told = state
        card = self.popup if self.popup and self.popup.shown else None
        if not told:
            if card:
                card.close()
            self.popup = None
            self.bar.restack()
            return

        def build():
            card._thumbs.clear()
            for i, w in enumerate(told[:MOST]):
                if i:
                    card.separator()
                news = w.news
                card.label(news.title, bold=True)
                if news.aside:
                    text, fn = news.aside
                    more = lambda fn=fn, w=w: self._custom(w, "Diff", fn)
                if news.line and news.aside and news.good:
                    card.label(news.line, on_click=more)
                elif news.line:
                    card.label(news.line, fg=DIM if news.good else WARN, size=CAPTION_SIZE)
                if news.warn:
                    card.label(news.warn, fg=WARN, size=CAPTION_SIZE)
                if news.aside:
                    card.label(text, fg=DIM, size=CAPTION_SIZE, on_click=more)
                go = lambda w=w: self._open(w)
                if news.picture:
                    card.buttons([(_whole(news.picture), go)])
                if news.buttons:
                    specs = [(label, lambda fn=fn, label=label, w=w: self._custom(w, label, fn))
                             for label, fn in (*news.buttons, *(news.more or ()))]
                    first, rest = specs[:len(news.buttons)], specs[len(news.buttons):]
                    card.buttons(first + ([(DOTS, lambda news=news: self._more(news))] if rest else []))
                    if rest and self.opened is news:
                        card.buttons(rest)
                else:
                    buttons = [(w.opens, go)] if news.then != watch.GONE else []
                    card.buttons([*buttons, ("Dismiss", lambda w=w: self._dismiss(w))])
            if len(told) > MOST:
                card.label(f"+ {len(told) - MOST} more", fg=DIM)
        icon = "good" if all(w.news.good for w in told[:MOST]) else "bad"
        if card:
            card.change(build, icon, None)
        else:
            self.popup = card = Card(self.bar.root)
            card.arrange = self.bar.arrange
            card.show(build, icon=icon)
        self.bar.restack()
        if fresh:
            self.tone(*((True, (660, 880, 1320)) if all(w.news.good for w in fresh) else (False,)))

    def _forget_seen(self):
        """You're looking at the thing itself, so its popup needn't stay."""
        now = time.time()
        passed = now - self.looked_at
        if passed < SEEN_EVERY_S:
            return
        self.looked_at = now
        on_it = self.popup and self.popup.shown and _on(self.popup)
        for w in [w for w in watch.running if w.news]:
            if on_it or away() or not w.in_front():
                self.seen[w.id] = 0
                continue
            self.seen[w.id] = self.seen.get(w.id, 0) + min(passed, 2 * SEEN_EVERY_S)
            if self.seen[w.id] >= SEEN_S:
                del self.seen[w.id]
                w.heard()

    # ------------------------------------------------------------ buttons

    def _stop(self, w):
        router.log_click("Stop watching", self.bar.made.get(w.id))
        w.stop()

    def _dismiss(self, w):
        router.log_click("Dismiss watch", self.bar.made.get(w.id))
        w.heard()

    def _custom(self, w, label, fn):
        router.log_click(label, self.bar.made.get(w.id))
        self._later(fn, label)

    def _more(self, news):
        self.opened = None if self.opened is news else news

    def _open(self, w):
        router.log_click("Open watched", self.bar.made.get(w.id))
        w.heard()
        self._later(lambda: None if w.show() else actions.Result(f"Couldn’t find {w.name}", ok=False))

    def _wrong(self, w):
        request = self.bar.made.pop(w.id)
        router.log_click("Wrong", request)
        w.stop()
        request["left"] = [x for x in request.get("left", []) if x != watch.CHANGED]
        self.bar.correct(request)

    def _later(self, fn, doing=""):
        """With doing, a card says so when it takes more than a moment, such as a push."""
        over, busy, start = threading.Event(), [], time.time()

        def wait():
            if not over.is_set():
                self.bar.show_card(actions.Result(f"{doing.partition(' (')[0]}…", seconds=120), pending=True)
                busy.append(self.bar.card)

        def show(result):
            over.set()
            if result and not (result.quiet or result.ok and result.shows_itself):
                self.bar.sound(result, time.time() - start)
                self.bar.show_card(result)
            elif busy:
                busy[0].close()

        def work():
            result = router._safely({}, fn)
            if result:
                router.pressed(result)
            self.bar.root.after(0, show, result)
        threading.Thread(target=work, daemon=True).start()
        if doing:
            self.bar.root.after(SLOW_MS, wait)


def _on(card):
    """The mouse is on it."""
    w, h, x, y = card._place
    mx, my = _cursor()
    return x <= mx <= x + w and y <= my <= y + h


def _whole(picture):
    """The picture on a piece of its own colour, in a shape that a card shows all of."""
    w, h = picture.size
    size = max(w, round(h * THINNEST)), max(h, round(w / WIDEST))
    if size == (w, h):
        return picture
    whole = Image.new("RGB", size, picture.getpixel((0, 0)))
    whole.paste(picture, ((size[0] - w) // 2, (size[1] - h) // 2))
    return whole
