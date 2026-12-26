# Prompt caching

Since 2026-12-23 the router caches the start of its Haiku request. Earlier requests were uncached.

In `bar.jsonl`, rows with `haiku_s` and `"caching": true` were sent with caching on. Rows with `haiku_s` and no `caching` field are from before. The running app switches over when it is restarted. `caching` means the request asked for caching, not that it hit the cache.

## What is cached

The request is read in order: tools, system, message.

| Part | Cached |
|---|---|
| Tool list and the fixed rules and examples (`SYSTEM`) | Yes |
| Categories, apps, projects, time, your words, corrections, jokes | No |
| What you said | No |

- A cache entry lasts 1 hour, and each read restarts the hour.
- It is written again after a longer gap, or after `TOOLS` or `SYSTEM` changes.
- A correction adds the `new_request` tool, so it has its own entry.
- Anything that changes between requests has to stay after the marker, or nothing hits.
- Screen questions and adding events are separate calls and are not cached.

## Test before turning it on (2026-12-23)

`claude-haiku-5-5`, made-up apps and requests, 12 requests each way, alternating.

| | Median | Fastest | Slowest |
|---|---|---|---|
| Without cache | 0.99 s | 0.85 s | 3.92 s |
| With cache | 0.96 s | 0.73 s | 1.52 s |

- About 8,470 input tokens per request, of which 7,149 were read from the cache. Real sizes depend on the app list and corrections.
- Every request after the first one hit.

## Cost

Input is $0.10 per million tokens. A cache read costs 0.1x that, a 1-hour write 2x.

| Per request | About |
|---|---|
| Uncached | 0.085 cents |
| Cache hit | 0.02 cents |
| 1-hour write | 0.14 cents, paid back after three hits |

## What to make of it

- The saving is about 6 cents per 100 requests.
- No clear speed gain: the medians are within noise. The cached runs had fewer slow requests, but 12 is too few to tell.

## Before caching: real timings

`haiku_s` from `bar.jsonl`, uncached rows as of 2026-12-23. One stalled request, likely a bug, is left out.

| Requests | From | To | Median | 90th percentile | Fastest | Slowest |
|---|---|---|---|---|---|---|
| 96 | 2026-12-22 | 2026-12-23 | 1.5 s | 3.0 s | 0.8 s | 11.6 s |

68% came within 5 minutes of the one before and 95% within an hour, so most should hit a 1-hour cache.

## Comparing later

Compare `haiku_s` between rows with and without `caching`. It times the whole routing step, not only the API call. Since 2026-12-26 the app also connects to Anthropic ahead of time and no longer waits for Dash's categories, which lowers `haiku_s` by itself ([responsiveness.md](responsiveness.md#haiku)). Network conditions and changes to the tools or rules also move it, so use many requests from both sides.
