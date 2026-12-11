# PJE-Systems-Branding für den Lead-Export

Nichts hier ist erfunden; alles stammt aus vorhandenen PJE-Quellen (Stand 2026-12-11):

| Datei | Herkunft |
|---|---|
| `pje-systems-logo.svg` | Wortmarke „PJE SYSTEMS“ als Vektor aus dem Website-Projekt `PJE Systems/Website-Neu/components/ui/logoPath.ts` (vektorisiert aus dem Original-Logo `logo_pje.png`; dieselbe Form zeigt pje-systems.de im Header über `LogoMark`). Farbe: Tinte `#121211`. |
| `fonts/Archivo-*.ttf` | Archivo (Normalbreite, 400/500/600), Hausschrift von pje-systems.de; statische Instanzen aus `PJE Systems/Druckdaten/quelle/fonts` (A-100-*). Lizenz: SIL OFL 1.1, `fonts/OFL-Archivo.txt`. |
| `fonts/GeistMono-Regular.ttf` | Geist Mono, Mono-Schrift von pje-systems.de (Zahlen, Daten); aus denselben Druckdaten (GM-400). Lizenz: SIL OFL 1.1, `fonts/OFL-GeistMono.txt`. |

Farben (CSS-Tokens der Live-Seite pje-systems.de, `app/globals.css` in Website-Neu): Tinte `#121211`, Graphit `#262522`,
Schiefer `#57534c`, Linie `#d4cec2`, Nebel `#e7e3da`, Dunst `#f4f2ed`, Papier `#fbfaf7`, Akzent `#b23c0b`
(auf Hell), Ember `#f26b2e`, Akzent weich `#f6e3d8`. Verwendet in `jarvis/sales/pdf_brand.py`.

Ändert sich das Logo auf der Website, `pje-systems-logo.svg` ersetzen (ein `<path>` aus M/L/Z-Befehlen oder
beliebiger SVG-Pfad mit M/L/H/V/Z; Kurven werden nicht gelesen).
