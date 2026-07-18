# DevNotes.app (macOS packaging)

Personal packaging tool that wraps DevNotes as a native-ish macOS app using
pywebview, driving Docker Compose in the background.

## Prerequisites

- Docker Desktop installed (`/Applications/Docker.app`). It doesn't need to
  be running — the app launches it automatically if needed.

## Build

```bash
cd mac
./build.sh
```

This produces `dist/DevNotes.app`.

## Install

Drag `dist/DevNotes.app` into `/Applications`.

## First launch

macOS Gatekeeper will refuse to open an unsigned app via double-click the
first time. Right-click `DevNotes.app` → **Open** → **Open** in the dialog.
This is only needed once; subsequent launches work normally (including via
Spotlight/Dock).
