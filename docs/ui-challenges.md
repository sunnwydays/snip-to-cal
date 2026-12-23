# UI challenges

Notes from building the Liquid Glass redesign of the **Alt+Space** bar and result cards (December 22, 2026), in [glass.py](../glass.py), [bar.py](../bar.py), [actions.py](../actions.py), and [router.py](../router.py). See [bar.md](bar.md) for usage and setup.

## 1. True pill corners and shadows vs. Windows DWM acrylic

- **Problem:** Windows DWM's `SetWindowCompositionAttribute(ACCENT_ENABLE_ACRYLICBLURBEHIND)` caps corner rounding at `8px`, refuses to clip its blur to custom `SetWindowRgn` shapes, leaves opaque rectangular seams behind tkinter child widgets, and draws a harsh wireframe border. It could not produce the semicircular pill (`30px` radius), `22px` sheet/card corners, soft drop shadows, or glossy sheen from the V2 Liquid Glass design.
- **Fix:** Replaced DWM acrylic painting on the bar and cards with Win32 `UpdateLayeredWindow` (`WS_EX_LAYERED` + premultiplied `BGRA` DIBs) paired with a fast Win32 `BitBlt` desktop capture (`capture_blur()`). Capture runs once on open (~24 ms) and caches a single blurred strip covering both the pill and sheet, so each keystroke or hover redraw only crops from memory (< 5 ms).
- **Trade-off:** Because the backdrop is a snapshot taken when the bar or card opens, live video or scrolling behind the window will not update inside the blur until the bar is reopened. Legacy DWM helpers (`make_glass`, `draw_edge`, `Button`, `Spinner`) stay exported in `glass.py` so [snip_to_cal.py](../snip_to_cal.py) keeps working without changes.

## 2. Keeping native typing, shortcuts, and dictation inside a layered window

- **Problem:** `UpdateLayeredWindow` owns the entire window bitmap, so standard tkinter widgets painted inside it never show up. Losing `tk.Entry` would break clipboard paste, `Ctrl+Backspace` / `Ctrl+Delete`, selection, arrow cursor movement, IME, and Wispr Flow dictation.
- **Fix:** Kept a real `tk.Entry` hidden off-screen (`x=-200`) inside the focused pill window so Windows delivers `WM_CHAR` and all native editing behavior straight to it. The layered canvas reads `entry.get()`, cursor index, and selection range to render the text, horizontal scrolling, selection highlight, and blinking caret. Calling `win.geometry(f"{w}x{h}+{x}+{y}")` before `UpdateLayeredWindow` keeps tkinter's mouse hit-testing aligned 1:1 with the rendered bitmap.

## 3. Detached floating sheet without stealing focus

- **Problem:** Putting the results sheet in a second floating window `10px` below the pill risks stealing keyboard focus away from the search input whenever the sheet opens, updates, or is clicked.
- **Fix:** Applied `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` to the sheet window (and to `Card` popups). Showing, hovering, or clicking chips and rows dispatches cleanly through canvas hitbox coordinates without moving foreground focus off the pill.

## 4. Frosted transparency disappearing over dark terminals and VS Code

- **Problem:** The initial `28px` downsampled blur combined with a fixed `~58%` opaque dark tint flattened thin dark-mode terminal and editor text into a uniform charcoal slab — the bar looked solid instead of translucent.
- **Fix:** Switched `capture_blur()` to a tighter direct `1×` `ImageFilter.GaussianBlur(9)` with `1.85×` saturation so recognizable wisps of code and color survive behind the glass. In `glass_surface()`, switched to a **luminance-adaptive tint** based on mean backdrop brightness (`luma`):
  - Dark scenes (`luma <= 65`, terminals / VS Code): `1.18×` brightness lift and an airy `~19%` tint (`alpha = 48`).
  - Mid-tone wallpapers (`65 < luma <= 170`): smoothly ramps tint from `~19%` to `~44%` (`alpha = 48 → 112`).
  - Bright/white pages (`luma > 170`): ramps tint from `~44%` to `~63%` (`alpha = 112 → 160`) so white text stays readable.

## 5. Text rendering at 100% (96 DPI) scaling

- **Problem:** Three passes were needed to get `Inter` looking clean on dark glass at `96 DPI`:
  - Plain `1×` Pillow FreeType (`gamma=1.0`) looked blurry and low-contrast on dark backgrounds.
  - Native Windows GDI ClearType (`CLEARTYPE_NATURAL_QUALITY = 6`) fixed contrast, but lacks vertical antialiasing and adds RGB subpixel stripes, which looked pixelly and lightly fringed on curved white-on-dark glyphs (especially `"What do you need?"`).
- **Fix:** Switched to **2×-supersampled FreeType `Inter`** (`Inter-Regular.ttf`, `Inter-SemiBold.ttf`, `InterDisplay-Regular.ttf`) downsampled with `Image.LANCZOS`, with a `gamma=0.72` lift for light-on-dark text and `gamma=1.0` for dark text on bright buttons (`Open`, `Add anyway`). That delivers smooth curves, balanced stems, zero RGB fringing, and true alpha compositing over the glass.

## 6. Smaller visual and layout fixes

- **3px caret overlapping the placeholder:** Pillow's `rounded_rectangle((cx, y0, cx + 2, y1))` uses inclusive end coordinates, drawing a `3px` bar instead of `1px`. Switched to `rectangle((cx, cy0, cx + cw - 1, cy1))` with `cw = max(1, int(round(scale)))` and nudged the empty placeholder `+3px` to the right so the caret sits cleanly before `"W"`.
- **Octagonal bullet dots:** Un-supersampled `6px` ellipses looked chunky. Added a cached `4×`-supersampled circular bullet dot with a soft halo (`_bullet_dot_img()`).
- **Flat, unreadable Todo cards:** Returning todos as plain `lines` packed wrapped multi-line items together with no separation. Added structured `items`, `subtitle`, `footer`, and `icon` fields to `Result` so `Card` renders a header row with count and `×` dismiss button, a hairline divider, wider card width (`440–468px`), bullet dots with `16px` hanging indents, generous item spacing, and right-aligned schedule time tags.
- **HTML prototype keystroke flicker:** In [bar-designs.html](../bar-designs.html), replacing `mount.innerHTML` on every keypress tore down the `<input>` and re-triggered the `:focus-within` glow pulse on V2's search orb. Removed the orb focus glow and switched to in-place updates for the dynamic right-side control and results slots.
