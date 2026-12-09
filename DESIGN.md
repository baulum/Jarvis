---
name: J.A.R.V.I.S.
description: Personal assistant for one owner, in ChatGPT's dark design language with more state motion.
colors:
  ground: "#212121"
  sidebar: "#171717"
  raised: "#262626"
  raised-hi: "#2f2f2f"
  field: "#303030"
  hairline: "#313131"
  hairline-hi: "#424242"
  ink: "#ececec"
  ink-dim: "#b4b4b4"
  ink-faint: "#969696"
  action: "#f4f4f4"
  run: "#6ea8fe"
  ok: "#5bc98c"
  wait: "#f2b440"
  alarm: "#f26b5e"
typography:
  display:
    fontFamily: "ui-sans-serif, -apple-system, SF Pro Text, Segoe UI, Roboto, sans-serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.15
    letterSpacing: "-0.012em"
  heading:
    fontFamily: "ui-sans-serif, -apple-system, SF Pro Text, Segoe UI, Roboto, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "ui-sans-serif, -apple-system, SF Pro Text, Segoe UI, Roboto, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.7
  ui:
    fontFamily: "ui-sans-serif, -apple-system, SF Pro Text, Segoe UI, Roboto, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
  meta:
    fontFamily: "ui-sans-serif, -apple-system, SF Pro Text, Segoe UI, Roboto, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.45
  code:
    fontFamily: "ui-monospace, SF Mono, Menlo, JetBrains Mono, monospace"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.6
rounded:
  sm: "6px"
  md: "10px"
  lg: "12px"
  xl: "16px"
  2xl: "20px"
  3xl: "28px"
  pill: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.ground}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 16px"
  button-outline:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 16px"
  composer:
    backgroundColor: "{colors.field}"
    textColor: "{colors.ink}"
    rounded: "{rounded.3xl}"
    padding: "12px"
  user-bubble:
    backgroundColor: "{colors.field}"
    textColor: "{colors.ink}"
    rounded: "{rounded.3xl}"
    padding: "10px 20px"
  nav-item:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    height: "36px"
    padding: "0 10px"
  nav-item-active:
    backgroundColor: "{colors.raised-hi}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
  list-surface:
    backgroundColor: "{colors.sidebar}"
    rounded: "{rounded.xl}"
  kill-switch:
    backgroundColor: "transparent"
    textColor: "{colors.alarm}"
    rounded: "{rounded.pill}"
    height: "36px"
---

# Design System: J.A.R.V.I.S.

## Overview

Jarvis looks and behaves like ChatGPT, in dark, on purpose: Sir pinned that direction on 2026-12-09 after rejecting the old sci-fi HUD (cyan glow, 3D brain and orb, floating panels, tiny mono labels). The product stays an assistant with real hands, so the familiar frame carries more live state than ChatGPT does: what Jarvis is doing, what runs, what waits for Sir. Motion explains that state and nothing else.

The start screen is the overview: "Was soll ich tun, Sir?", the composer, then the lists "Wartet auf dich", "Läuft gerade", "Heute erledigt". Conversations are a centred column with free-standing answers. Everything else sits in the sidebar (desktop) or the drawer (Android). The same system runs on desktop (Tauri, React, Tailwind tokens in `desktop/src/index.css`) and on Android (Flutter, `apps/jarvis_mobile/lib/core/theme.dart`, class `J`).

## Colors

Two greys carry the surface, a near-white pill carries the main action, and colour appears only where it means something.

### Primary
- **Ground** `#212121`: main area, conversation, views.
- **Sidebar** `#171717`: sidebar, drawer, list surfaces on the overview.

### Secondary
- **Raised** `#262626` / **Raised hi** `#2f2f2f`: menus, sheets, hover and the selected row.
- **Field** `#303030`: composer, inputs, Sir's message bubble.

### Tertiary
- **Action** `#f4f4f4`: the primary pill (send, Freigeben, voice button) with ground-coloured text.

### Neutral
- **Ink** `#ececec`, **Ink dim** `#b4b4b4`, **Ink faint** `#969696` (smallest text; 5.5:1 on ground, 4.6:1 on raised hi).
- **Hairline** `#313131`, **Hairline hi** `#424242`.

### Named Rules
**The State-Only Colour Rule.** Blue `#6ea8fe` means running now, amber `#f2b440` means waits for Sir, green `#5bc98c` means done, red `#f26b5e` means error or kill switch. No other colour enters the interface, and none of these is used as decoration.

**The Shape-Carries-State Rule.** Every state also has its own shape (status ring: spinning arc, dashed ring, amber ring with dot, green disc with check, red disc with cross), so state reads without colour.

## Typography

**Display, heading, body, meta, code.** One family: the system sans (SF Pro on the Mac, Roboto on Android), like ChatGPT. Code, paths and branch names use the system mono; nothing else is set in mono.

### Hierarchy
- **Display** (600, 2rem desktop / 28 px Android, -0.012em): the overview question and empty conversation titles only.
- **Heading** (600, 1.0625rem): section titles, menu titles.
- **Body** (400, 1rem, line-height 1.7): conversation text.
- **UI** (400, 0.875rem): navigation, rows, buttons.
- **Meta** (400, 0.8125rem, tabular figures): times, counts, versions. 13 px is the floor for running text; 12 px only for keyboard hints.

### Named Rules
**The No-Caps Rule.** No uppercase tracked labels anywhere; group labels are sentence case in Ink faint.

## Layout

Desktop: 260 px sidebar (folds away with ⌘\\), 52 px top bar with the model menu left and the kill switch right, content in a centred column (overview 52rem, conversation 48rem). Spacing on a 4/8 grid; tight inside groups (8 to 12 px), generous between groups (32 px between overview sections). Android: one column with 16 px gutters, composer pinned to the bottom, drawer from the left.

## Elevation & Depth

Flat by default. Depth only where something floats above the page: menus, the command menu, toasts and dialogs get one soft shadow (`0 16px 40px -12px rgba(0,0,0,.6)`) and a hairline-hi border. Nothing glows.

## Shapes

Pills for actions and chips, 28 px for the composer and bubbles, 16 to 20 px for list surfaces and sheets, 10 px for navigation rows.

## Components

### Buttons
Primary: near-white pill, ground-coloured text, scale 0.97 on press. Outline: hairline-hi border, ink text. Ghost: no border, ink dim, raised-hi on hover. Danger: alarm outline (kill switch).

### Cards / Containers
Lists on the overview sit on a sidebar-coloured surface with a 16 px radius and hairline rows; rows are 54 px (desktop) / 64 dp (Android) with status ring, title, one-line detail, time.

### Inputs / Fields
The composer is one rounded field: plus (attach) left, mic (mute on desktop, dictation on Android) and the white round voice/send/stop button right. While Jarvis listens or speaks, the field shows a live waveform of the real level.

### Navigation
Sidebar items with icon and label; the active item has a raised-hi background that slides between items (spring). Groups "Bereiche" and "System" fold. Conversations below, grouped by day, with the channel (Stimme, Telefon, Zeitplan) as a quiet suffix.

### Status Ring (signature)
Linear-style ring for every piece of work; it spins while running, pops in with a check when done.

## Do's and Don'ts

### Do:
- **Do** show state with motion that means something: thinking shimmer, streaming cursor, spinning ring, waiting ping, rows sliding in when work starts or ends.
- **Do** keep the kill switch visible in the top bar on every desktop view.
- **Do** fall back to crossfades when the system asks for reduced motion.

### Don't:
- **Don't** bring back the HUD: no cyan glow, no orb or 3D brain on the start screen, no floating translucent panels.
- **Don't** use uppercase tracked labels or mono for UI text.
- **Don't** add a brand colour; ChatGPT's greys plus the four state colours are the whole palette.
- **Don't** use dashes as sentence breaks in interface text.
