# Deadlock Portrait Tool

Swap any Deadlock hero portrait for your own picture, then export a mod that is ready to use. You don't need any modding experience.

- Choose a picture for any hero, in any portrait state.
- Move and zoom it with a live preview.
- Click **Install into Deadlock** to install it, or **Export VPK** to get the file.
- Any size works. The tool resizes your picture to the exact size the game uses, and PNGs keep their transparency.
- It only changes pictures, so it works in online matches. Only you see your portraits.

![The Deadlock Portrait Tool window, with six of Infernus's portraits replaced by edited versions of his own art](docs/images/app.png)

*Example edits made from Infernus's own portraits: a hue shift (green), a content-aware "inflation" (squeezed with seam carving, then stretched back so the hero puffs up), and both together.*

## Portrait states

| State | Where it shows up | Seen in game |
| --- | --- | --- |
| Hero card | Main portrait: the team bar at the top of the screen in a match (greyed out with a timer while the hero is dead) | Yes |
| Card: low health | Team-bar portrait while that hero is low on health, with a red "CRITICAL" tag | Yes |
| Card: got a kill | Team-bar portrait after that hero gets a kill | Not yet |
| Small icon | Kill feed, scoreboard, party and match history | Yes (kill feed) |
| Minimap icon | The hero's icon on the minimap and off-screen markers. Your own hero shows as an arrow, so you only see this on other players. | Yes |
| Tall portrait | Narrow portrait used in a few menus, such as reporting a player | Not yet |
| Background | Large art behind the hero on the hero page | Not yet |
| Weapon | Weapon picture on the hero page | Not yet |

"Seen in game" comes from a practice match on 2026-12-15 using test pictures. The other rows are based on how the game's files use each picture.

![In-game check with labelled test pictures: CARD on the team bar, CRIT on a low-health enemy, SMALL in the kill feed and MM on the minimap](docs/images/ingame-check.png)

*The in-game check used plain labelled test pictures: CARD on the team bar, CRIT on a low-health enemy, SMALL in the kill feed (bottom left) and MM on the minimap.*

**Tip:** you'll see the change most during matches if you replace the **Hero card** and **Card: low health** together, so the portrait doesn't switch back to the stock art when the hero gets hurt.

Unreleased heroes are hidden unless you tick **Show unreleased heroes**.

## How to use it

1. Download `DeadlockPortraitTool-vX.Y.Z-windows.zip` from [Releases](../../releases). Unzip the whole folder, then run `DeadlockPortraitTool.exe` inside it. You don't need to install anything.
   - Keep the `.exe` next to its `_internal` folder.
   - Windows SmartScreen may warn you because the app isn't signed. Click **More info**, then **Run anyway**.
   - Each release lists SHA-256 checksums in `SHA256SUMS.txt`, so you can check your download.
2. The tool finds your Deadlock folder by itself. If it doesn't, click **Change...** and pick the `Deadlock` folder inside `steamapps/common`.
3. Pick a hero, then click any portrait and choose your picture.
   - **Fill** crops the edges, **Fit** keeps the whole picture, and **Stretch** stretches it to the shape.
   - Drag the preview to move your picture and use the scroll wheel to zoom.
   - **Use one picture for all portraits** sets the same picture for every portrait state of that hero (not the background or weapon).

   ![The Adjust window: a large preview of the inflated kill card at the game's shape, the original portrait, fit options and zoom and position sliders](docs/images/adjust.png)
4. Click **Install into Deadlock**, then restart the game if it was open.

To remove the mod, click **Uninstall**, or delete the `pakXX_dir.vpk` the tool made in `Deadlock/game/citadel/addons/`.

### Sharing and backups

- **Save project...** writes one `.dlportraits` file with your choices and your pictures inside. Send it to a friend, and they can **Open project...** it and edit it further.
- **Export VPK...** gives you just the finished mod file. To use it by hand, put it in `Deadlock/game/citadel/addons/` as `pakXX_dir.vpk`, choosing a number no other mod is using.
- Your work is saved automatically between runs.

## Good to know

- **After a game update:** if Valve changes the portraits, click **Install into Deadlock** again to rebuild the mod against the new files.
- **Other portrait mods:** if two mods replace the same picture, the one with the lower `pakXX` number wins.
- **Backgrounds are big:** each one is about 38 MB, because the game stores them uncompressed at 4096 x 2312.
- **What it changes on your PC:** it copies one `pakXX_dir.vpk` into `game/citadel/addons/`. If addons aren't switched on yet, it adds the standard `Game citadel/addons` line to `gameinfo.gi` and keeps a backup next to it called `gameinfo.gi.portrait_tool_backup`. It never edits game settings (ConVars).

## How it works

The tool reads the stock portrait textures straight from your own game files (`pak01_dir.vpk`), so no Valve art ships with it. For each picture you choose, it:

1. Resizes and places your picture at the stock texture's exact size.
2. Keeps the stock file's resource blocks and header, and replaces only the pixel data (uncompressed BGRA8888, with the same mip count).
3. Packs everything into a single VPK v2 file, along with a small `portrait_tool/manifest.json`. The manifest lets the tool find and replace its own install later.

Some small icons also exist as recompiled BC7 copies (for example `inferno_sm_psd_681d8fde.vtex_c`). The tool replaces those too, so the new picture shows up everywhere.

## Changelog

- **1.0.1** (2026-12-15)
  - Corrected where each portrait state shows up, based on an in-game check.
  - The "Top bar" state is now called "Tall portrait", because the game doesn't use it on the top bar. Saved projects still open as before.
- **1.0.0** (2026-12-15)
  - First release.

## Licence and credits

- Deadlock Portrait Tool is open source under the [MIT licence](LICENSE).
- The Windows app bundles Python, Tcl/Tk, zlib, libffi, Pillow (with its image libraries) and the PyInstaller bootloader. Their licences are in `THIRD_PARTY_NOTICES.txt` inside the release zip.
- Deadlock and its portrait art belong to Valve. The tool ships none of Valve's files: it reads them from your own install.
- The code was written with the help of Claude (Anthropic) through [Claude Code](https://claude.com/claude-code).

## Running from source

```powershell
uv sync --extra dev
uv run deadlock-portrait-tool-gui                  # the app
uv run deadlock-portrait-tool heroes               # list heroes and their states
uv run deadlock-portrait-tool build my.dlportraits -o pak01_dir.vpk --install
uv run pytest                                      # tests (some use your game files when found)
uv run python tools/package_release.py             # builds the app, self-tests it, makes release/ zips
```

`package_release.py` builds a folder version of the app, which antivirus tools flag less often than a single `.exe`. It leaves out Python modules the app doesn't use, runs the packaged app's self-test, then writes the Windows zip (with `README.txt`, `LICENSE.txt` and `THIRD_PARTY_NOTICES.txt`), a source zip of the commit and `SHA256SUMS.txt`. Commit first, so the source zip matches.

When a patch adds heroes, the app still finds their portraits by file name. To refresh the bundled hero table with proper names and every state, decompile `scripts/heroes.vdata_c` with Source 2 Viewer and run `tools/gen_hero_table.py` (see the script's docstring).
