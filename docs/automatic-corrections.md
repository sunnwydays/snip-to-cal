# How can Summon tell a retry from a new request?

Research for Plan 14, December 30, 2026. Automatic correction is a proposal. Today, [Summon learns corrections when you flag a mistake](voice-and-learning.md#corrections).

**Use timing to decide when to compare. Save only when the later action fixes a mistake you can identify from the original words.** An incorrect guess can run successfully and [become the default for that wording](voice-and-learning.md#it-improves-itself-from-the-models-picks). That's the mistake worth catching.

## What other apps can observe

Editing a dictated word tells the app which part you replaced. When you reopen Summon, the first result is still intact. You might be fixing it, narrowing the question or starting a new task.

| Product | What it observes | How it learns |
| --- | --- | --- |
| [Wispr Flow](https://wisprflow.ai/dictation-blogs/best-dictation-apps-for-accents-and-multilingual-users) | On Mac and Windows, selected spelling corrections with auto-learning enabled. | Flow can add a word automatically. Its [desktop dictionary](https://docs.wisprflow.ai/articles/9639977157-view-shared-dictionary-words-and-snippets-in-the-admin-portal) marks learned entries and lets you edit or remove them. The sources give no timing cutoff or required selection gesture. |
| [Murmur](https://murmurapp.app/docs/settings/) | On Mac, an optional feature checks the original field for up to a minute after pasting. It looks for short replacements surrounded by mostly unchanged text and excludes changed numbers. | It counts fixes locally. The same fix in two separate dictations earns a suggestion. You choose whether to add it. |
| [Spokenly](https://spokenly.app/docs/word-replacements) | Its Mac app checks edits in the original field or document for up to 60 seconds after the last edit. The text stays on the Mac. | It offers **Always** to save a replacement or **Never** to suppress the suggestion. |
| [Gboard](https://support.google.com/gboard/answer/11197787?hl=en) | Corrections to words in Gboard. | Advanced voice typing uses those corrections for personalization, which the user can control. |
| [iPhone predictive text](https://support.apple.com/guide/iphone/use-predictive-text-iphd4ea90231/ios) | Repeated rejection of a suggestion. | The keyboard stops offering that suggestion. This is useful precedent for respecting a rejected save. |

The two one-minute windows apply to edits in a known text field. Neither tells us how long two separate commands share a goal.

## Alexa studied the same decision

[Amazon describes](https://www.amazon.science/blog/why-ambient-computing-needs-self-learning) how Alexa uses interruptions and rephrasing as evidence of a possible mistake. It considers the assistant's replies and looks for patterns across interactions before reusing a rewrite. Summon has one user's history, so a single wrong save matters.

In [Contextual Rephrase Detection for Reducing Friction in Dialogue Systems](https://assets.amazon.science/ab/b8/93fbdc014a5fbef79208f13904d6/contextual-rephrase-detection-for-reducing-friction-in-dialogue-systems.pdf), the researchers grouped turns less than a minute apart for their study. Section 4.4 reports that using dialogue context beat comparing pairs of queries. Removing timing information also reduced accuracy. Appendix A.3 describes two failure modes worth testing here.

- Two similar requests in quick succession can be independent. Speed and word overlap can both point the wrong way.
- Several successful rephrasings can lead the model to pick the wrong one. Check the proposed final action against the original wording, even when each adjacent pair sounds related.

## What to try in Summon

These are starting values to test. None of the sources establishes a two-second rule.

| Time from final result appearing to next bar opening | Proposed behaviour |
| --- | --- |
| Up to 2 seconds | Compare eligible attempts even if the wording changed completely. |
| Over 2 through 12 seconds | Require another clue, such as a failed match or a repeated distinctive name. |
| Over 12 seconds | Start fresh. Explicit corrections still work. |

If you reopen after 0.8 seconds and dictate for seven seconds, the reaction took 0.8 seconds. Pause any pending save while you compose. Opening the bar alone teaches nothing. Keep up to four submitted attempts in memory and wait three seconds after the final success for another retry.

Ask Haiku in the background whether the first action already fulfilled the request and what the final action fixed. Compare the tool and its settings. Send eligible wording and fixed action labels only. Keep timing local and exclude private requests, screen contents, clipboard contents and result text. Never run a command during comparison.

For a clear correction, save only the earliest linked wording for exact replay. Show the mapping with **Undo save**. Skip uncertain cases. If recurring misses warrant a suggestion later, count two independent occurrences. Four attempts to fix one mistake count once.

## Cases to test before saving

Use made-up requests and preset tool results so the test works even when the router gets every example right.

| First request and result | Next request and result | Expected decision |
| --- | --- | --- |
| “How much memory is left for installing games?” shows RAM | “Show my disk space” shows storage | Save. Installing games points to disk space. Both calls used `pc_info` with different settings. |
| “Show my RAM usage” shows RAM | “Show my disk space” shows storage | Separate tasks, even with exactly the same delay as above. |
| “How much Claude quota is left?” shows Claude usage | “How much Codex quota is left?” shows Codex usage | Separate targets, even half a second apart. |
| “Code X quota” shows Codex usage | “Show my Codex quota” shows the same card | Skip the comparison call. The original wording already works. |
| “Show my schedule” shows today | “What about Friday?” asks for another day | Follow-up. Leave the original meaning alone. |

Count wrong saves separately from missed corrections. A missed correction still leaves **Wrong** available. A wrong save changes future routing. If Haiku repeatedly misses clear fixes, compare Sonnet on the same labelled examples before adding a fallback.
