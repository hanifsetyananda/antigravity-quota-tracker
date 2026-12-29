# Antigravity Quota Tracker

[![Build Linux .deb](https://github.com/hanifsetyananda/antigravity-quota-tracker/actions/workflows/build-deb.yml/badge.svg)](https://github.com/hanifsetyananda/antigravity-quota-tracker/actions/workflows/build-deb.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Platform: Linux](https://img.shields.io/badge/Platform-Linux%20(GTK3%20%2B%20XFCE4)-blue.svg)](#system-requirements)

**Antigravity Quota Tracker** is a lightweight, native Linux desktop indicator and background daemon for monitoring your **Google Antigravity (`agy`) Gemini** usage quota directly from the **XFCE4 navbar (`xfce4-panel`)**, complete with an anti-aliased circular progress badge, a native **GTK3 detail popup**, and one-click **multi-account OAuth switching**.

---

## Overview & Features

- **5-Hour Quota Circular Navbar Badge**: Renders a crisp, anti-aliased circular progress ring (via PyCairo + PangoCairo) directly on your XFCE4 panel showing your current **Gemini 5-Hour** remaining percentage (color-coded green `>50%`, amber `20%–50%`, red `<20%`), with a smooth rotating spinner animation while refreshing or switching accounts.
- **Strictly Gemini-Only Filtering**: Reads `agy usage --json` and isolates `Gemini Models` quota buckets—ignoring third-party model buckets (Claude, GPT, etc.) so non-Gemini quotas never skew your indicator.
- **Native GTK3 Detail Popup**: Click the navbar ring (or run `agy-quota-ctl toggle-popup`) to view a sleek dark GTK3 card displaying both **5-Hour** and **Weekly** Gemini limits, remaining percentages, and live reset countdowns in local time.
- **One-Click Multi-Account Switcher**: Switch between multiple Google accounts effortlessly. Automatically runs `agy logout` → `agy login` routed to Firefox with OAuth `login_hint` pre-filled, copies the target email to your clipboard, and estimates cached quota recovery for inactive accounts after their reset timestamps pass.
- **Ultra-Low Overhead (`<10ms` Panel Probe)**: Uses a persistent GTK3 background daemon (`systemd --user`) communicating over a UNIX domain socket and atomic state files so panel refreshes never block your desktop.

---

## System Requirements

- **OS**: Debian, Ubuntu, Kali Linux, Linux Mint, Xubuntu, MX Linux, or any Debian-based distribution (`amd64` / `arm64`)
- **Antigravity CLI**: [`agy`](https://antigravity.google) installed and available in `PATH` (e.g. `~/.local/bin/agy` or `/usr/bin/agy`)
- **Desktop Environment**:
  - **XFCE4** (`xfce4-panel` + `xfce4-genmon-plugin`) for the native navbar circular indicator
  - *Note*: The GTK3 popup and CLI (`agy-quota-ctl toggle-popup`) also work standalone on any X11 desktop environment.

---

## Installation

### Option 1: Install via `.deb` Package (Recommended)

1. Download the latest `.deb` package from the [**Releases**](https://github.com/hanifsetyananda/antigravity-quota-tracker/releases) page (or from the **Build Linux .deb** GitHub Actions artifact).
2. Install the package using `apt` (which automatically resolves GTK3 & PyCairo dependencies):

```bash
sudo apt update
sudo apt install ./antigravity-quota-tracker_1.0.0_all.deb
```

   *(Optional, for XFCE4 navbar integration & clipboard helper)*:
   ```bash
   sudo apt install xfce4-panel xfce4-genmon-plugin libnotify-bin xclip
   ```

3. Run the user setup command **without `sudo`** to register the XFCE4 navbar widget and enable the `systemd --user` background service:

```bash
agy-quota-setup
```

---

### Option 2: Install from Source

1. Install system dependencies:

```bash
sudo apt update
sudo apt install -y \
  python3 python3-gi python3-gi-cairo python3-cairo \
  gir1.2-gtk-3.0 gir1.2-pango-1.0 \
  xfce4-panel xfce4-genmon-plugin libnotify-bin xclip
```

2. Clone this repository and run the installer:

```bash
git clone https://github.com/hanifsetyananda/antigravity-quota-tracker.git
cd antigravity-quota-tracker
python3 install.py
```

---

## Usage & Account Configuration

Once installed, the circular quota badge appears automatically on your XFCE4 navbar. Click the badge at any time to open the GTK3 quota detail & account switcher popup.

### CLI Commands (`agy-quota-ctl`)

```bash
# Open or close the GTK3 quota detail popup
agy-quota-ctl toggle-popup

# Force an immediate Gemini quota refresh
agy-quota-ctl refresh

# Inspect current daemon status as JSON
agy-quota-ctl status

# Add Google accounts to the popup quick-switcher
agy-quota-ctl add-account first.account@gmail.com
agy-quota-ctl add-account second.account@gmail.com

# List or remove configured accounts
agy-quota-ctl list-accounts
agy-quota-ctl remove-account second.account@gmail.com

# Switch directly to a specific account from the terminal
agy-quota-ctl switch first.account@gmail.com
```

### Configuration File

Settings are stored in `~/.config/agy-quota/config.json`:

```json
{
  "accounts": [
    "first.account@gmail.com",
    "second.account@gmail.com"
  ],
  "poll_interval_seconds": 180,
  "genmon_plugin_id": 26,
  "agy_binary": "/home/user/.local/bin/agy"
}
```

---

## Building the `.deb` Package Locally

To build `dist/antigravity-quota-tracker_<version>_all.deb` from source:

```bash
chmod +x scripts/build_deb.sh
./scripts/build_deb.sh
```

---

## Uninstallation

If installed via `.deb`:

```bash
systemctl --user disable --now agy-quota.service
rm -f ~/.config/systemd/user/agy-quota.service ~/.config/autostart/agy-quota.desktop
sudo apt remove antigravity-quota-tracker
```

---

## License

This project is licensed under the [MIT License](LICENSE).
