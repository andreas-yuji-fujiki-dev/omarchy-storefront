# Storefront

An app store for the Omarchy bar. Search, install, remove and update software from
**Arch repositories, the AUR, Flatpak and Snap** in one window, and manage those
sources (install, remove, enable or disable Flatpak and Snap support) without leaving it.

## Features

- **Discover**: one search box across every enabled source, results labelled by source
- **Installed**: what you have installed from each source, with one-click removal
- **Updates**: pending updates per source, each applied with its own button
- **Sources**: see which sources exist, switch each one on or off for searching, and
  install, remove, enable or disable Flatpak and Snap support
- Live task strip with the command's output, one click to expand
- Theme-aware, built on the Omarchy shell UI components

## Install

```bash
omarchy plugin add https://github.com/andreas-yuji-fujiki-dev/omarchy-storefront.git --enable
```

Plugins run as unsandboxed code inside `omarchy-shell`. This one runs package managers
for you, so read it first: the whole backend is a single file, `backend.py`.

Open it from the bar icon, or with `omarchy-shell io.github.andreas.storefront toggle`.
Search from a script or a keybinding with
`omarchy-shell io.github.andreas.storefront search <text>`.

## How things are run

| Source | Install / remove | Update |
|--------|------------------|--------|
| Arch | `pacman` through `pkexec` (Omarchy's polkit dialog asks for your password) | `pacman -Syu`, always the whole system |
| AUR | `yay` in a floating terminal, so you see the build and answer its prompts | `yay -Sua` in a terminal |
| Flatpak | `flatpak` (system installation), authorised through polkit | `flatpak update` |
| Snap | `snap` through `pkexec` | `snap refresh` |

AUR packages are build scripts written by the community. They are built in a visible
terminal on purpose, so you can read what `yay` shows you before you accept.

Arch only supports full system upgrades, so updating Arch packages always updates all of
them, never a single one.

## Managing sources

On the **Sources** tab, each source has a **Search here** switch (a setting of this plugin
only) and, where it makes sense, system-level actions:

- **Flatpak**: install support (`flatpak` plus the Flathub remote), disable or enable
  Flathub, remove support
- **Snap**: install support (`snapd` from the AUR, started and enabled, with the `/snap`
  link for classic snaps), start or stop `snapd`, remove support
- **Arch** and **AUR**: always there; the AUR needs `yay`, which Omarchy ships

Installing or removing support runs in a terminal because it needs `sudo` and, for
`snapd`, an AUR build. Removing support does not delete the apps you installed with it.

## Safety

- Removing anything asks for a second click ("Confirm?") first.
- A short list of packages that can brick a machine (`base`, `pacman`, `sudo`, the
  kernels, the bootloader, `hyprland`, anything named `omarchy*`, and a few more) cannot
  be removed from here at all.
- Package names are validated and always handed to commands as separate arguments, never
  through a shell. Names that start with `-` or contain spaces or shell characters are
  refused.
- The plugin never runs anything until you click, and installing never happens during a
  search.

## Requirements

- Omarchy with the shell plugin system (`omarchy plugin`)
- `python3` (standard library only), `pacman`, `pkexec` (polkit). The AUR
  is queried with Python's own HTTP client, not curl
- Optional, per source: `yay` for the AUR, `flatpak`, and `snapd` for Snap
- `checkupdates` (from `pacman-contrib`) for Arch update checks

Nothing is downloaded except package data from the sources themselves.

## Remove

```bash
omarchy plugin remove io.github.andreas.storefront
```

The plugin writes nothing outside its own folder and its entry in
`~/.config/omarchy/shell.json`.

## Development

```bash
node test/model.test.js              # list filtering and row logic
python3 -m unittest discover -s test # parsers, validation and action plans
STOREFRONT_DRY_RUN=1 ./backend.py run install pacman neovim   # show a command without running it
```

## License

[MIT](LICENSE)
