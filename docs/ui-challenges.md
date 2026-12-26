# UI challenges

The **Alt+Space** bar should accept the first keystroke immediately. A result can replace a loading card at any point in its animation. A quick confirmation gets half a second on screen from its first frame.

[bar.py](../bar.py) handles input, suggestions and request timing. [glass.py](../glass.py) draws the windows and runs the animations. See [Using the bar](bar.md) for controls and setup.

## 1. True pill corners and shadows vs. Windows DWM acrylic

- **Problem:** Windows DWM's `SetWindowCompositionAttribute(ACCENT_ENABLE_ACRYLICBLURBEHIND)` caps corner rounding at `8px`, refuses to clip its blur to custom `SetWindowRgn` shapes, leaves opaque rectangular seams behind tkinter child widgets, and draws a harsh wireframe border. It could not produce the semicircular pill (`30px` radius), `22px` sheet/card corners, soft drop shadows, or glossy sheen from the V2 Liquid Glass design.
- **Drawing.** Each window has a bitmap with its own transparency per pixel. Pillow converts it to premultiplied BGRA in one pass for Win32 `UpdateLayeredWindow`. The pill and sheet share one blurred strip. Keystrokes and hover changes reuse the strip in memory.
- **Capture.** The normal path uses Magnifier (section 7). If the first grab fails, `capture_blur()` falls back to `BitBlt`. If a refresh fails over the same area, keep the previous image so the glass doesn't capture itself.

## 2. Keeping native typing, shortcuts, and dictation inside a layered window

- **Problem:** `UpdateLayeredWindow` owns the entire window bitmap, so standard tkinter widgets painted inside it never show up. Losing `tk.Entry` would break clipboard paste, `Ctrl+Backspace` / `Ctrl+Delete`, selection, arrow cursor movement, IME, and Wispr Flow dictation.
- **Fix:** Kept a real `tk.Entry` hidden off-screen (`x=-200`) inside the focused pill window so Windows delivers `WM_CHAR` and all native editing behavior straight to it. The layered canvas reads `entry.get()`, cursor index, and selection range to render the text, horizontal scrolling, selection highlight, and blinking caret. Calling `win.geometry(f"{w}x{h}+{x}+{y}")` before `UpdateLayeredWindow` keeps tkinter's mouse hit-testing aligned 1:1 with the rendered bitmap.

## 3. Detached floating sheet without stealing focus

- **Problem:** Putting the results sheet in a second floating window `10px` below the pill risks stealing keyboard focus away from the search input whenever the sheet opens, updates, or is clicked.
- **Fix:** Applied `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` to the sheet window (and to `Card` popups). Showing, hovering, or clicking chips and rows dispatches cleanly through canvas hitbox coordinates without moving foreground focus off the pill.

## 4. Frosted transparency disappearing over dark terminals and VS Code

- **Problem:** The initial `28px` downsampled blur combined with a fixed `~58%` opaque dark tint flattened thin dark-mode terminal and editor text into a uniform charcoal slab — the bar looked solid instead of translucent.
- **Current blur.** `frost()` reduces the capture to a third of each dimension, blurs there at one third of the requested radius (9 px at screen size), then scales it back up and boosts saturation by 1.85×. This keeps patches of colour visible without paying for a full-size blur.

## 5. Text rendering at 100% (96 DPI) scaling

- **Problem:** Four passes were needed to get `Inter` looking clean on dark glass at `96 DPI`:
  - Plain `1×` Pillow FreeType (`gamma=1.0`) looked blurry and low-contrast on dark backgrounds.
  - Native Windows GDI ClearType (`CLEARTYPE_NATURAL_QUALITY = 6`) fixed contrast, but lacks vertical antialiasing and adds RGB subpixel stripes, which looked pixelly and lightly fringed on curved white-on-dark glyphs (especially `"What do you need?"`).
  - Drawing at `2×` and shrinking with `Image.LANCZOS` gave smooth curves, but left baselines and crossbars between pixel rows and put a faint halo around each letter. It looked soft beside other apps.
- **Fix:** `_text_mask()` draws `Inter` at its final size, so the font's hinting puts baselines and crossbars on whole pixel rows. Letters are placed one at a time from widths measured at `2×`, because Pillow rounds each width to a whole pixel at the final size. A `gamma=0.72` lift thickens light text, and dark text on bright buttons (`Open`, `Add anyway`) stays at `gamma=1.0`. Icons, pills and rims are still drawn at `4×`, but shrink with `Image.BOX`, which adds no halo.

## 6. Smaller visual and layout fixes

- **Caret.** Pillow includes the last pixel of a rectangle. The caret ends at `cx + cw - 1`, and the placeholder starts five scaled pixels past the caret. Typed text keeps its original position.
- **Shadows.** The old bitmap ended while the shadow was still visible, leaving a straight line on white. Cards and sheets now allow 44 physical pixels for the 14 px blur and 8 px drop. The pill uses a tighter shadow and 20 px of padding to keep its bitmap small and clear the first clickable row. Only the card body counts for hover.
- **Reading order.** White titles and coloured status icons separate the message from its status. The main card sizes are 16 px for titles, 14 px for body text and 12 px for captions at 100% scaling. Long filenames keep both ends visible and buttons wrap onto another line. [router.py](../router.py) explains unsupported requests in plain language.
- **Octagonal bullet dots:** Un-supersampled `6px` ellipses looked chunky. Added a cached `4×`-supersampled circular bullet dot with a soft halo (`_bullet_dot_img()`).
- **Flat, unreadable Todo cards:** Returning todos as plain `lines` packed wrapped multi-line items together with no separation. Added structured `items`, `subtitle`, `footer`, and `icon` fields to `Result` so `Card` renders a header row with count and `×` dismiss button, a hairline divider, wider card width (`468px`), bullet dots with `16px` hanging indents, generous item spacing, and right-aligned schedule time tags.
- **Pointer feedback.** Press feedback is immediate. Releasing over a different control cancels the action. `Bar.show_rows()` also clears a pending press because a late file match can put a different action under the pointer.

## 7. Keeping the glass live, and its text readable

- **Problem:** The backdrop was one picture taken on open, so switching tabs left the old page in the glass. Taking it again captured our own card too. `SetWindowDisplayAffinity` hides a window from grabs, but also from your screenshots and recordings.
- **Fix:** `capture_behind()` grabs through Windows' Magnifier API, which can leave out chosen windows for our grab only. `LiveBackdrop` looks about 7 times a second while a bar or card is open, and redraws only if something changed. Resizing a magnifier window crashes the process, so a bigger one replaces it when needed.
- **Text:** The tint used average brightness, so white or bright pink patches washed the text out. `readable_tint()` now picks the lightest tint that keeps the brighter patches under `_MAX_LIGHT`. Dark screens stay airy, bright ones get darker glass. Grey text is lighter too.
- **Refraction.** `glass_surface()` samples slightly farther inside the panel near the rounded rim. A feathered mask limits the effect to the edge. Icons and text go on afterward, so the lens never bends the letters.
- **Cost.** Cache the shadow, rounded mask, highlights and edge mask by geometry. Cache the finished surface by backdrop and geometry, and copy it before drawing controls. Typing postpones the next grab. A changed background blends two finished renders so the tint and image move together. An edit can interrupt that blend immediately.

## 8. Motion and response time

The app keeps its own motion settings even when Windows animation effects are off. `LayeredWindow._animate()` uses elapsed time. A late callback skips ahead instead of making the animation run longer. Tk runs drawing and input on the same thread, so each window runs only one transition at a time. Live capture waits until the transition finishes.

| Interaction | Timing | What to preserve |
| --- | --- | --- |
| Open the bar, sheet or card | 110 ms cubic ease-out | Draw the first frame immediately. Use the latest input on every frame. |
| Hover | 75 ms cubic ease-out | Keep the target in place while its highlight changes. |
| Background change | 135 ms cubic ease-out | Leave the glass still if the capture hasn't changed. |
| Bar and results shrink into a single-line notification | 100 ms smoothstep | Hold the top centre fixed. Fade the query, then reveal the new label at its final text size. |
| Bar and results turn into a taller card that is ready | 100 ms smoothstep | Close the gap between them, then keep one outline that moves one way to the card's size, with the top centre fixed. Never stretch text. Skip the loading card. |
| Loading card grows into an answer | 110 ms smoothstep | Accelerate and settle in both dimensions. Keep the top centre fixed at the bar or the bottom right fixed in the corner. |
| Dismiss | 90 ms cubic ease-out | Let clicks through while fading. Skip the exit fade for quick timeouts, snips and immediate replacements. |

The original 110 ms ease-out covered most of the expansion in the first few frames. Smoothstep, `t²(3 − 2t)`, starts and ends at zero speed. `_reveal_card()` crops the finished answer and blends in the moving edges. This keeps the type at its final size throughout.

### Quick confirmations

Previously the bar subtracted the request time, then the card counted capture and drawing against the time left. A slow first frame could turn the confirmation into a flash. `Card.show()` now starts a monotonic timer after presenting the first frame. Quick confirmations skip further screen grabs, hover extensions and the exit fade so the half-second timeout stays predictable.

For recognised media keys and [cards that are nearly ready](responsiveness.md#holding-the-bar), keep both windows visible until the result is ready. Disable their controls and stop live capture while waiting. A single-line confirmation or loading card takes over the last pill image before the original window disappears. The sheet shrinks toward the same rectangle, fades and lets clicks through. Start the motion clock after Tk withdraws the old pill, since that call can take several frames.

`_collapse_frame()` preserves the pill's end caps and both shadow margins. The outgoing query fades over the first quarter of the width change. The incoming label stays sharp by adding temporary space near the right edge of the finished card. Start the timeout only after presenting a frame with the new label. When a card fits inside the bar's blurred strip, crop the first backdrop from that strip using their shared top centre. This saves a screen grab during the transition. Longer cards resume live capture after the entrance.

A taller result that is ready uses `_grow_frames()` over the same 100 ms. Stretching and blending the two finished pictures showed two rims and squashed the text, so each frame draws its own glass at its own size and corner radius. The query fades out over the first quarter, then the card's contents fade in at their real size and place, uncovered from the top.

If the results sheet is open, the shape starts as tall as the bar and the sheet together. Over the first 35% (`JOIN`) the two move together to close the gap, the corners between them get squarer and the rims there fade. After that it is one pane. The real sheet window is hidden at once, since the card's window draws it from the first frame.

Each frame must take well under 16 ms, and `glass_surface()` is too slow for that at a new size. `_stretch()` draws only a small rounded rectangle at `4×` and lengthens its straight edges, `_polish()` touches only the border where it can, and `_soft_shadow()` blurs at a quarter of the size. A frame takes about 5 to 12 ms at 100% scaling, and the first after a start about 20. After changing the glass, check that the first and last frames still match the real bar and card.

### File notifications

Give the parent folder about a third of the row and the filename the rest. Measure both fonts in pixels, let a short component give up unused space and shorten long names in the middle. This keeps distinguishing suffixes and file extensions visible. The whole row still opens the original path. Check identical names in different folders, a long name on each side, and a file directly under a drive root.

### Loading wheel

The bar and busy card share `_spinner_angles()`. The old wheel advanced 24° per timer tick. The new wheel completes one turn per second, stretching from 90° to 250° as it accelerates and shortening as it slows. Both ends move forward through the loop. If you tune the curve, check both ends for a pause or reversal at the join.

`SPINNER_MS` sets the target interval between redraws (32 ms). The clock sets the rotation speed. `LayeredWindow._paint()` draws the rounded arc on a copy of the current bitmap, so the timer never needs to lay out text or recapture the desktop. During a fade or backdrop blend, the transition draws the wheel itself. This avoids ghost arcs and competing redraws. Replacing the wheel or hiding the window stops the timer.

## 9. How to check a UI change

Use made-up requests and a temporary script outside the repo. Keep the real hotkeys, dictation, clipboard and services out of the test.

1. Render over white, dark and colourful backgrounds. Check the shadow at the bitmap edge, the caret gap and long labels at 100%, 125%, 150% and 200% scaling.
2. Change a test window behind the glass while the wheel runs. Check for a smooth tint change, a single sharp arc and no redraw of a stationary background.
3. Replace a busy card mid-animation, close it, then reopen it. Check focus, timer cleanup, quick-card deadlines and release outside a pressed control.
4. Use a labelled grid for layout differences. For motion, inspect consecutive frames around a loop boundary or interruption. A few stills can miss a jump.
5. Compare redraw time on the same machine with the same synthetic rows. Include the Windows bitmap update. In one alternating run of 360 samples per version, the median pill and sheet redraw fell from 4.00 ms to 2.49 ms. That measures drawing with a cached backdrop. Screen capture, search and request time are separate.
