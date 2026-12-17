# OptiMouse for Omarchy

## ⬇️ Install OptiMouse — version 0.3.0

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/RobbieUK1/OptiMouse/main/install.sh)"
```

OptiMouse is a GTK application, coloured with your theme's accent, for controlling mouse-pointer appearance and shake-to-find on **Omarchy / Hyprland 0.56**.

OptiMouse 0.3.0 and later restarts its window by itself when updated; close older versions first. Launch **OptiMouse** from the Omarchy application menu after installation.

## Controls

- **Normal pointer size (16–128 px), visually calibrated in v0.2.8:** For XCursor themes, OptiMouse prepares real raster artwork at the requested nominal size. It now measures the *visible arrow* by its non-transparent pixels and compensates for transparent padding and mismatch between the theme's nominal size and its actual graphic height. The preparation status and Apply confirmation report the arrow artwork's measured pixel height, so you can compare it with the slider number. At **100% monitor scale**, the visible arrow should approximately follow that number (typically within a pixel or two); monitor scaling and application-supplied cursors can still make the on-screen result differ. The generated theme contains only the selected nominal size while the original source files remain untouched. Shapes, animation delays, and proportionally scaled hotspots are preserved. The work is cached and preloaded; no change happens until **Apply settings** is pressed. Large nearest-neighbour-scaled cursors may be pixelated, and hyprcursor-only themes do not currently use this raster process. GTK3/GTK4 settings and GSettings are synchronised following the approach of [taxin-404's Cursor Style plugin](https://github.com/taxin-404/oma-cursor-style).
- **Follow Omarchy theme colour:** The normal and shake pointers use the current Omarchy theme's accent colour, and are recoloured automatically when the theme changes (through a `theme-set` hook). Automatic changes start once settings have been applied for the first time.
- **Pointer colour:** With **Follow Omarchy theme colour** switched off, both pointers use the colour chosen here.
- **Pointer style:** **Filled** draws the pointer body in the colour, with a black or white outline for contrast. **Outlined** draws a dark pointer with its outline in the colour.
- **Show OptiMouse in the top bar:** Shows or hides the top bar widget. Its pointer icon is solid or hollow to match the pointer style. Click it to open OptiMouse; right-click it to switch between filled and outlined. Hidden, it keeps its place on the bar. Move it with `omarchy bar move io.github.robbieuk1.optimouse --section left`.
- **Shake to find:** Enable the switch and click Apply. The integrated Quickshell service draws a **temporary, smooth vector pointer overlay** (32–256 px) that grows with shaking, holds briefly, and shrinks. It has the same colour and style as the normal pointer. It uses a cursor bridge and no repeated `hyprctl setcursor` calls during animation.
- **Shake sensitivity:** Light, Medium, Hard.
- **Preview enlarged pointer:** Triggers the overlay's grow/hold/shrink animation independently of shake detection, to help determine whether the service is working.
- **Preload colour without applying (v0.2.6):** When you choose a custom colour, OptiMouse generates its cursor theme on a background thread and displays **Preparing…** then **Ready**. It does **not** call Hyprland, change the pointer or save the setting until **Apply settings** is clicked. Apply reuses the completed theme; if preparation is still running, Apply safely waits for it, avoiding duplicate generation. The existing 32-bit colour optimisation and completed-theme cache remain in place.
- **Apply feedback:** A prominent `Apply time: X.XX s` label beside the Apply button, with a breakdown for Theme, Save, Hyprland, GTK and Preview phases. This helps pinpoint slow operations without modifying Shake to Find. The application version is shown in the title. You can check the installed version with `~/.local/share/optimouse/optimouse.py --version`.

**Important:** Normal pointer size and shake overlay maximum size are *different controls*. The newly generated normal-cursor sizes are experimental and must be tested on a live Hyprland session. The shake overlay remains the proven visual enlargement solution and has not been modified.

## Integration

The installer creates:
- `~/.local/share/optimouse/optimouse.py` (GTK app)
- `~/.local/share/optimouse/cursor_resizer.py` (standard-library XCursor raster sizing)
- `~/.local/share/optimouse/plugin/` (Quickshell shake overlay)
- `~/.config/omarchy/plugins/io.github.robbieuk1.optimouse-shake` (plugin symlink)
- `~/.config/omarchy/plugins/io.github.robbieuk1.optimouse` (top bar widget symlink)
- `~/.config/omarchy/hooks/theme-set.d/optimouse` (recolours the pointer on theme changes)
- `~/.local/share/applications/optimouse.desktop` (application menu entry)
- `~/.config/optimouse/settings.json` (settings; preserved across upgrades)

Note: OptiMouse no longer issues a separate hide/show pair from the GTK app to refresh the normal cursor, because that approach did not resolve the delayed colour change. Instead Apply sends the same `preview_token` request as the confirmed-working Preview button. If the overlay is unavailable, Apply still saves normal cursor settings; the user can retry Preview later.

The cursor persistence file is `~/.local/state/omarchy/toggles/hypr/zz-optimouse.lua`, following the approach used by [oxhenri.mouse](https://github.com/Dev-Herni/oxhenri.mouse). It doesn't edit Omarchy's main Hyprland config or Omarchroma's files.

The old `optimouse-shake.service` polling helper is disabled by the installer. The new plugin receives pointer positions over a Hyprland Unix socket and draws the overlay through Quickshell.

If another mouse-settings plugin applies different cursor overrides after OptiMouse, the latest setting may take precedence. Omarchroma chiefly synchronizes application colour schemes and doesn't appear to set cursor size itself.

## Troubleshooting

```bash
~/.local/share/optimouse/optimouse.py --diagnose
omarchy plugin list
```

If Preview does not animate, first check that `io.github.robbieuk1.optimouse-shake` is enabled. Depending on shell version, the Quickshell service may need a shell restart:

```bash
omarchy restart shell
```

## Verification

A GitHub Actions workflow checks Python syntax, installer syntax and plugin manifest/wiring. The overlay and cursor appearance still require a live Omarchy desktop test.

## Credits

The Quickshell overlay files are adapted from [Gabriel Rocha's Omarchy Big Cursor plugin](https://github.com/gabrielforster/omarchy-big-cursor), licensed MIT. The adapted service, bridge and vector cursor retain its MIT licence in `plugin/LICENSE`.

The shake algorithm was also compared with [Big Cursor for Windows](https://github.com/RobbieUK1/big-cursor-windows), which itself ports the original Omarchy behaviour.

The cursor persistence approach was informed by [oxhenri.mouse](https://github.com/Dev-Herni/oxhenri.mouse), MIT licensed.

## Upgrade recovery

Before replacing an existing app, the installer saves a copy as `optimouse.py.previous` when that file exists. If an update fails, restore it with:

```bash
cp ~/.local/share/optimouse/optimouse.py.previous ~/.local/share/optimouse/optimouse.py
```
