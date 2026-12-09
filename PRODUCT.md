# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

The desktop client is a Tauri 2 app (React, TypeScript, Tailwind) on macOS, also served as a browser client by the Core at `/app`. The phone client is a separate Flutter app for Android (`apps/jarvis_mobile`); design work on it follows the Android platform reference.

## Users

One owner: Paul, Inhaber of PJE Systems (addressed as "Sir"). He uses Jarvis all day at his Mac and on the go from his Android phone. Confirmed 2026-12-09: the two jobs he opens Jarvis for most are (1) talking to Jarvis by chat and voice and (2) watching running work: coding jobs, agent monitor, tasks and the scheduler.

## Product Purpose

J.A.R.V.I.S. is a personal AI assistant that runs locally on the owner's Mac. It talks and listens ("Hey Jarvis"), operates the Mac, researches the web, runs multi-step business workflows (Lexware, Google, Telegram, GitHub, Vercel), keeps knowledge in an Obsidian vault, makes and takes phone calls, and hands coding jobs to Claude Code. Success means the owner can give an instruction, see what Jarvis is doing about it, approve what needs approval, and get the result, without hunting through the interface.

## Positioning

A private assistant with real hands on one person's machine and business, where every action passes an approval system with an audit log and a kill switch. Not a chat website and not a SaaS dashboard.

## Operating Context

- Desktop app: menu bar icon, global shortcut ⌘⇧J, push-to-talk, toasts; kill switch always reachable.
- Android app: chat, activity, approvals (signed, biometric), push notifications, calls with Jarvis over LiveKit, assistant overlay with wake word, Android Auto.
- Other inputs that show up in the same history: voice at the Mac, Telegram, phone, webhooks, scheduler.
- Long-running work is normal: coding jobs run in their own worktrees for minutes, up to three in parallel, with steps, tokens and cost.

## Capabilities and Constraints

- Areas that must stay reachable: Chat, Stimme, Aufgaben, Freigaben, Agent-Monitor (incl. Coding-Jobs), Zeitplaner, Gedächtnis/Wissensgraph, Skills, Connectoren, Benachrichtigungen, Live-Logs, Systemstatus, Berechtigungen, Geräte & Plattform, Einstellungen, Kundensuche (Lead-Tool), Social Media, UpTik, WhatsApp, Personas.
- Approvals: risk levels read < low < medium < high < critical; critical approvals only on the paired desktop; no approvals by voice.
- Kill switch must be visible at all times on desktop.
- The UI is German.
- Decided 2026-12-09: the 3D brain (desktop home) and the glowing core orb (mobile home) are no longer the centerpiece; Jarvis needs a different visual presence.

## Brand Commitments

- Name: J.A.R.V.I.S. / Jarvis; the assistant addresses the owner as "Sir".
- Personas exist (e.g. "René Redo") with their own voice; the UI must show which persona is active.
- Rejected on 2026-12-09: the sci-fi HUD look (cyan glow on near-black, Iron Man cliché), floating panels that make things hard to find, tiny mono labels and data styling, and an interface that feels static.
- Wanted: modern, clean, lots of purposeful animation.
- Pinned 2026-12-09 after the first direction round (themed worlds rejected): the interface follows ChatGPT's design language, dark by default, with clearly more motion and feedback than ChatGPT (thinking, listening, running work, approvals). Craft bar: ChatGPT, Claude, Raycast, Linear. No own colour world or signature theme on top.

## Evidence on Hand

Real product data exists in the running Core (sessions, coding jobs, tasks, approvals, connectors, memory). No screenshots of the current UI are committed. Do not invent usage numbers, costs or job results for anything presented as real.

## Product Principles

1. The conversation and the work it triggers are one story: an instruction should visibly turn into steps, approvals and a result.
2. Running work is always glanceable: what runs, how far, what waits for Sir.
3. Approvals are never buried and never ambiguous about risk.
4. Everything else is one step away, but not on the first screen.
5. Motion explains state (listening, thinking, working, waiting, done); nothing moves without meaning.
