# OptiMouse for Omarchy

## ⬇️ Install OptiMouse — version 0.4.1

```bash
omarchy plugin add https://github.com/RobbieUK1/OptiMouse.git --enable
```

Then click the pointer icon in the top bar to open OptiMouse, and press **Apply settings**.

![OptiMouse: pointer sizing, theme colour, top bar widget and shake to find](preview.png)

OptiMouse controls the size, colour and style of the mouse pointer on **Omarchy / Hyprland**. It follows your theme's accent colour, and enlarges the pointer when you shake the mouse so that you can find it.

## Controls

- **Normal pointer size (16–128 px):** The number is the height of the arrow you see. OptiMouse measures the arrow itself, so padding in the cursor artwork doesn't make it smaller than you asked for. That is at 100% display scale; some apps draw cursors of their own.
- **Follow Omarchy theme colour:** The normal and shake pointers use the theme's accent colour, and change when the theme does. Switch it off to choose your own **Pointer colour**.
- **Pointer style:** **Filled** draws the pointer in the colour, with a black or white outline for contrast. **Outlined** draws a dark pointer with its outline in the colour.
- **Shake to find:** Shaking the mouse draws a larger pointer, 32–256 px, that shrinks back when you stop. Sensitivity can be Light, Medium or Hard, and **Preview enlarged pointer** shows it without shaking.
- **Show OptiMouse in the top bar:** The icon is solid or hollow to match the pointer style. Click it to open OptiMouse; right-click it to switch between filled and outlined. Hidden, it keeps its place on the bar. It can show the app icon instead of the pointer symbol.
- **App icon:** Choose Gilded, Mint or Kinetic for the app launcher and the window.

| Gilded | Mint | Kinetic |
| --- | --- | --- |
| <img src="icons/gilded.png" width="96" alt="Gilded icon"> | <img src="icons/mint.png" width="96" alt="Mint icon"> | <img src="icons/kinetic.png" width="96" alt="Kinetic icon"> |

Nothing changes until you press **Apply settings**. The one exception is the widget's right-click, which applies straight away.

## Screenshots

![Pointer sizes from 16 to 128 px](assets/01-calibrated-sizing.png)
![Shake to find](assets/02-shake-to-find.png)
![Following the Omarchy theme, filled and outlined](assets/03-theme-sync-styles.png)

<img src="assets/04-custom-colour.png" width="480" alt="A custom pointer colour">

## Update

```bash
omarchy plugin update io.github.robbieuk1.optimouse
```

An open OptiMouse window restarts itself after an update.

### From version 0.3.0 or earlier

Those versions were installed by a script. Remove their files and restart the shell first, then install as above. Your settings are kept.

```bash
omarchy plugin disable io.github.robbieuk1.optimouse-shake
omarchy plugin disable io.github.robbieuk1.optimouse
rm -f ~/.config/omarchy/plugins/io.github.robbieuk1.optimouse{,-shake}
rm -rf ~/.local/share/optimouse ~/.local/share/applications/optimouse.desktop
omarchy restart shell
```

## Remove

The first command puts the normal pointer back and deletes everything OptiMouse created outside its own folder. The second removes the plugin.

```bash
~/.config/omarchy/plugins/io.github.robbieuk1.optimouse/optimouse.py --uninstall
omarchy plugin remove io.github.robbieuk1.optimouse
```

## What it changes on your system

Installing only adds the plugin folder. Pressing **Apply settings** writes these, all in your home folder:

- `~/.config/optimouse/settings.json`: your OptiMouse settings
- `~/.local/share/icons/OptiMouse-*`: the cursor themes it draws; the original theme is not changed
- `~/.local/state/omarchy/toggles/hypr/zz-optimouse.lua`: the cursor theme and size for your next login
- The cursor theme and size in GSettings and in the GTK 3 and GTK 4 `settings.ini`; other settings there are left alone, and a linked file stays linked
- `~/.config/omarchy/hooks/theme-set.d/optimouse`: recolours the pointer when the theme changes
- `~/.local/share/applications/io.github.robbieuk1.optimouse.desktop`: the app launcher entry
- `~/.local/state/optimouse/`: a process id, a lock and a log

If another program or your own setup already has a file at one of these paths, OptiMouse leaves it alone, both when applying and when removing, and tells you which one.

OptiMouse makes no network connections and needs no administrator rights. To notice a shake, the plugin reads the pointer's position from Hyprland's local socket while it is enabled; it stores none of it.

## Dependencies

Python 3, GTK 3 and `python-gobject`, all part of a standard Omarchy install. It draws from the Adwaita cursor theme. Cursor themes with only hyprcursor artwork are not used as a source.

## Troubleshooting

```bash
~/.config/omarchy/plugins/io.github.robbieuk1.optimouse/optimouse.py --diagnose
```

OptiMouse skips cursor files over 32 MB and stops reading a theme after 128 MB. Pointers it skips keep their original artwork.

If the preview doesn't animate, check that the plugin is enabled with `omarchy plugin list`, then run `omarchy restart shell`. If another tool also sets the cursor, the last one to do so wins.

## Licence and credits

MIT; see [LICENSE](LICENSE).

- The shake overlay (`Service.qml`, `CursorArrow.qml` and `cursor-bridge.py`) is adapted from [Gabriel Rocha's Omarchy Big Cursor](https://github.com/gabrielforster/omarchy-big-cursor), MIT.
- Saving the cursor through Omarchy's toggles was informed by [oxhenri.mouse](https://github.com/Dev-Herni/oxhenri.mouse), MIT, and the GTK settings by [oma-cursor-style](https://github.com/taxin-404/oma-cursor-style).
