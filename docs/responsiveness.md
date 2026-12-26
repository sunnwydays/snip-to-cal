# Making answers feel instant

Since 2026-12-26, most cards that don't need Haiku open straight from the bar. This page explains how, what must keep working when you change it, and how to make another card fast. [bar.md](bar.md#using-it) covers what you see as a user.

## The idea

Three things made cards feel slow, and each has its own fix.

| Cause | Fix |
|---|---|
| A loading card flashed even when the answer took a few milliseconds | The bar waits a moment, then turns into the finished card |
| The answer had to be fetched or measured after you asked | Do that before you ask, and show what is already there |
| The first request after a break did setup work | Do the setup in the background when the bar opens |

```text
bar opens ──► 150 ms later, in the background:
              first CPU and GPU reading · Dash lists that are missing or old · connect to Anthropic

you press Enter
  ├─ the card is nearly ready ──► the bar holds still for up to 150 ms
  │                                ├─ answer came ──► the bar turns into the card
  │                                └─ not yet ──────► loading card, then the answer
  ├─ another request without Haiku ► loading card where the bar was, then the answer
  └─ Haiku has to work it out ─────► loading card in the corner, then the answer
```

Requests that need no card, such as opening an app or setting the volume, work as they did before.

## The parts

### Holding the bar

`nearly_ready()` in `router.py` says whether a request only shows a card and should have its answer at once. If so, `Bar.send()` leaves the bar frozen while the request runs. `done()` turns it into the card, or after `HOLD_MS` `give_up()` shows the loading card.

- `nearly_ready()` runs on the thread that draws, so it may only look at things already in memory, or a tiny file once. A network call there freezes the bar.
- Never add a tool that acts on a window. The bar still has the keyboard focus while it holds.

### Dash lists from memory

Dash takes over a second to answer, and only about 0.07 s of that is connecting. So `actions.py` keeps its last answers in `_lists`.

1. `warm_lists()` fetches Todo, Buy and today's schedule at startup, and when the bar opens if they are over 5 minutes old.
2. The card opens from memory. Its `Result` carries `stale_refresh`, a function that asks Dash again.
3. `Bar._silent_refresh()` runs that in the background. It compares `signature`, which stands for what the card shows, and swaps the card's contents only if it differs.

What keeps this correct:

- **Dash's raw answer is saved, not the card.** The card is built each time, so "what's left today" follows the clock.
- **The date is part of the key.** After midnight, "today" is a different list.
- **Any change to a note clears everything.** `_lists_changed` also goes up, so an answer that was already on its way can't bring the old list back.
- **A card you've ticked something on is left alone** (`Result.touched`).
- **Ticking off by voice reads live.** `complete_note` changes things, so it never trusts memory. Searches read live too.
- **Several results on one card are read live** by `_now()`, because that card can't update one part later.
- **Nothing is written to disk**, since it is the text of your notes.

If Dash can't be reached, the card keeps the old list and says what time it is from.

AI usage works the same way with two differences. It also saves to `ai_cache.json`, which holds the tools' percentages, reset times and any error, so it is instant right after a restart. And it is refreshed every 5 minutes, so an open card only asks again if its numbers are over a minute old.

### CPU and GPU use

A percentage needs two readings with time between them. Before, both were taken after you asked, 0.7 s apart. Now `pcstats.prepare()` takes the first when the bar opens, so asking only needs the second.

- The number is the average since the bar opened. Refresh and the buttons on the card measure the next 0.7 s instead.
- A first reading is used once, and dropped after 30 s.
- If you ask sooner than 0.7 s, it waits for the rest.

### Haiku

- **Connecting.** The Anthropic library drops its connection after 5 idle seconds, so nearly every request connected again. `router.connect()` now opens it when the bar opens, and it is kept for 60 s. It sends no key and none of your words, and uses no tokens. A connection kept much longer could be dead after a Wi-Fi change and stall a request.
- **Dash categories.** Haiku gets these with every request. Once an hour, a request used to wait while they were fetched. `categories()` now returns the list it has and refreshes it in the background. Requests never wait for it, even right after startup; until it arrives they use the short list in `actions.py`.
- **A second try.** About 1 request in 25 hung for 10 s or more. The cause isn't known: Dash's 10 s timeout explains some, but not two in a row. If Haiku is quiet for `SECOND_TRY_S`, `_first_answer()` asks again on another connection and takes whichever answers first. Asking runs no tool, so nothing can happen twice. Rows in `bar.jsonl` where the second one won have `second_try`.

## Measurements

Before, from 575 requests in `bar.jsonl` between 22 and 26 December. After, from tests with stand-ins for Dash, so the first real numbers are still to come.

| | Before (median) | After (test) |
|---|---|---|
| Todo and buy lists | 1.6 s | Card starts to appear after 0.05 s |
| Today's schedule | 1.9 s | 0.07 s |
| PC usage | 0.7 s | 0.08 s |
| One tiny Haiku request, 8 each way | 0.67 s | 0.53 s |

Getting ready doesn't slow the bar down: the drawing thread was never held up for more than 3 ms, against 2 ms with nothing running. The very first GPU reading takes about 0.3 s, which is why it also runs at startup.

Haiku's wait also grew with the time since it was last used:

| Last used | Requests | Median wait |
|---|---|---|
| Under 5 minutes ago | 97 | 1.3 s |
| 5 to 60 minutes | 55 | 2.0 s |
| Over an hour | 10 | 3.0 s |

Connecting and the categories explain part of that. After an hour the [prompt cache](caching.md) has expired too. How much each adds wasn't measured separately, and 10 requests is few.

**To check it in real use**, compare `s` in `bar.jsonl` for `read_notes`, `read_schedule` and `pc_info` rows without `haiku`, before and after 26 December. `s` is the time the request took, without the animation. A list from memory should be close to 0.

## Making another card fast

Look in `bar.jsonl` first. A slow card you open twice a month isn't worth it.

1. **It already takes under 150 ms.** Add it to `LOOKS` or `nearly_ready()`, and to `card_size()` so a loading card starts at the right width.
2. **It reads something slow that is usually the same.** Keep the last answer in memory, by its inputs. Return a `Result` with `signature` and `stale_refresh`, and let `nearly_ready()` say yes only while the answer is there. Decide what clears it before you write it.
3. **It needs setup first.** Add the setup to `Bar.get_ready()`. It runs every time the bar opens, so it has to be quick, silent when it fails, and send nothing you said.

## Known limits

- A list you asked for earlier in the day opens as it was then, and corrects itself when Dash answers.
- After you change a note, the next list is slow unless the bar has been open for a second or two first.
- Asking right after Jarvis starts can still show a loading card.

## Settings

| What | Where |
|---|---|
| How long the bar waits for a card | `HOLD_MS` in `bar.py` |
| How soon after opening it gets ready | `READY_MS` in `bar.py` |
| Which lists are fetched ahead, and how old they can get | `WARM` and `WARM_S` in `actions.py` |
| How long CPU and GPU are measured, and how old the first reading can be | `SAMPLE_S` and `START_MAX_S` in `pcstats.py` |
| How long an idle connection to Anthropic is kept | `KEEP_OPEN_S` in `router.py` |
| How long Haiku gets before it is asked again | `SECOND_TRY_S` in `router.py` |

## Checking a change

Use a stand-in for `_ask_dash` in `actions.py`, so nothing reaches the real Dash, and temporary files for the logs and saved lists.

- **Holding:** answers after 0, 100, 200 and 1000 ms, Esc during the wait, and opening the bar again before the answer.
- **Lists:** unchanged, changed, Dash offline, after midnight, a tick during the refresh, and a note added while a fetch is on its way.
- **Drawing thread:** run a 1 ms timer beside `get_ready()` and look for gaps.
