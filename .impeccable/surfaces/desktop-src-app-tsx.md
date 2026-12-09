---
version: 1
slug: "desktop-src-app-tsx"
primary_target: "desktop/src/App.tsx"
related_targets: ["apps/jarvis_mobile/lib/ui/screens/home_screen.dart"]
---

# Surface: Jarvis app shell and Überblick (desktop + Android)

Mode: Operate. Audience: Sir, the single owner, all day at the Mac and on the phone. Jobs: talk to Jarvis (chat and voice) and watch running work (coding jobs, tasks, scheduler), approve what needs approval. Constraints: German UI, kill switch always visible on desktop, critical approvals only on desktop, no approvals by voice. Visual direction pinned by Sir: ChatGPT design language, dark default, more motion than ChatGPT; craft bar ChatGPT, Claude, Raycast, Linear.

## Direction contract

THESIS: Jarvis opens like ChatGPT, but the empty start is a live situation report: the question, the composer, and right below it what waits for Sir and what runs now. It refuses the sci-fi HUD (brain, orb, floating panels, cyan glow, tiny mono labels).

OWN-WORLD: ChatGPT dark. Ground #212121, sidebar #171717, raised #2A2A2A, field #303030, text #ECECEC and #AFAFAF, hairlines white at 8 to 9 percent. White pill primary buttons, ghost pills secondary. System sans. Colour only with meaning: blue running, amber waiting for Sir, green done, red error and Not-Aus. Linear-style status rings. Radii 10, 16, 28.

STORY: Within a second Sir knows whether anything waits for him and what runs; he gives the next instruction by typing or voice; the conversation then shows the work as live inline blocks.

FIRST VIEWPORT: 260px sidebar (Neues Gespräch, Suchen, Überblick, Aufträge, Freigaben, Zeitplaner, Gedächtnis, Bereiche, conversations by day, user row with connection). Top bar: model and persona picker left, Not-Aus right. Centre column 780px: heading "Was soll ich tun, Sir?", composer with plus, mic and voice button, readiness line with live mic level, then lists "Wartet auf dich" with inline Freigeben and Ablehnen, "Läuft gerade" with spinning rings, progress sweep and duration, "Heute erledigt". Phone: same order in one column, composer pinned to the bottom, drawer for navigation.

FORM: the category standard (ChatGPT) taken by Sir through the steer, variant C "Überblick als Startseite"; position: canon, chosen over the grounded hand. seed: d418902cafd2f9bd. Signature: state motion as material. Thinking shimmer, streaming cursor, rings spin while running, check pops when done, approvals ping, rows slide in, sheets spring; UI transitions 150 to 300 ms, springs for sheets and drawers; reduced motion falls back to crossfades.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
