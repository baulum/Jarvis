# ADR 0002 – Kundensuche: das PJE-Sales-AI-Lead-Tool in Jarvis

Status: umgesetzt (2026-11-13) · Betrifft: `core/src/jarvis/sales/`, `core/src/jarvis/mcp/client.py` (nur Namensfunktion),
`core/src/jarvis/main.py`, `core/src/jarvis/mobile/gateway.py`, `core/src/jarvis/commands.py`, `config/mcp_servers.yaml`,
Desktop-App (`desktop/src/views/SalesView.tsx`, `lib/sales.ts`), Handy-App (`apps/jarvis_mobile/lib/…/sales*`)

## Ziel
Leads, Kampagnen, Freigabe-Warteschlange, Entwürfe und Postausgang des Lead-Tools
(`/Users/paul/Documents/PJE Systems/Lead-Tool`) direkt in Jarvis zeigen, als Bereich „Kundensuche“ auf dem Mac, im
Browser-/Remote-Client und in der Android-App. Das Lead-Tool bleibt eigenständig lauffähig und unverändert.

## Ausgangslage
| Teil | Technik |
|---|---|
| Jarvis Core | Python 3.13, FastAPI, eigene Postgres-DB, `MCPClientHub` für externe MCP-Server |
| Lead-Tool | TypeScript-Monorepo (Next.js 16, Drizzle, pg-boss), eigene Postgres-DB (Docker, Port 5433) |
| Brücke heute | `config/mcp_servers.yaml › pje_sales_ai` startet `pnpm --filter @pje/mcp start` (stdio). Die Werkzeuge `ext_pje_sales_ai_*` laufen durch den `ToolExecutor` (Risiko, Freigaben, Audit). |

Das MCP-Paket `apps/mcp` des Lead-Tools ist eine dünne Hülle um dessen eigene Bibliotheken (`@pje/db`, `@pje/core`,
`@pje/orchestrator/client`). Es bietet: `status`, `list_campaigns`, `get_campaign`, `list_leads`, `get_lead`,
`review_queue`, `find_industry`, `export_leads`, `create_campaign`, `request_redraft`. Freigeben, Versenden,
Als-kontaktiert-Markieren und Sperren gibt es dort bewusst **nicht**.

## Entscheidung
**Abweichung von „Lead-Tool als Bibliothek im Core“:** Der Core ist Python, das Lead-Tool TypeScript. Ein direkter
Import ist nicht möglich. Die Alternativen wären eine Kopie der Abfragen in Python (direkter Zugriff auf die
Lead-Tool-Datenbank, Datenbank-URL als zusätzliches Geheimnis im Core, Schema-Kopplung) oder ein eigener Node-Sidecar im
Jarvis-Repo, der die `@pje/*`-Pakete über Pfade importiert (bricht CI, Windows/Linux-Installer und das pnpm-Workspace
des Lead-Tools). Beides widerspricht „keine Kopie des Codes“ stärker als der gewählte Weg.

Gewählt: **Der vorhandene MCP-Server des Lead-Tools ist die Bibliotheksgrenze.** Er läuft bereits als Kindprozess des
Core und nutzt die Bibliotheken des Lead-Tools selbst; Jarvis kopiert keine Abfrage und kennt keine Datenbank-URL.
Der Core bekommt ein schmales Modul `jarvis.sales`, das diese Werkzeuge in eine stabile REST-API für alle Clients
übersetzt.

```
Desktop (Tauri/Browser) ─┐                    ┌─ lesen:   ExternalServer.call(tool)   ─┐
Handy (Flutter, TLS-GW) ─┼─ /api/sales/* ── SalesService                              ├─ stdio ─ @pje/mcp ─ @pje/db … ─ Lead-Tool-DB
                         │                    └─ handeln: ToolExecutor.execute(ext_…) ─┘
```

### Datenfluss
* **Lesen** (Status, Kampagnen, Leads, Lead-Akte mit Entwurf, Warteschlange, Statusliste, Branchensuche): `SalesService`
  ruft das MCP-Werkzeug direkt über die bestehende Verbindung des `MCPClientHub` auf, parst das JSON und wandelt die
  deutschen Schlüssel in eine stabile Form. Wie bei UpTik/Social laufen reine Lesezugriffe der Oberfläche nicht durch
  den Executor (kein Audit-Eintrag je Listenaufruf). Ist ein Lese-Werkzeug in Jarvis deaktiviert, gilt es auch hier als
  nicht verfügbar.
* **Handeln** (`Entwurf neu formulieren`, `Kampagne starten`): ausschließlich über
  `ToolExecutor.execute("ext_pje_sales_ai_…")` – also Not-Aus, Rollen-Obergrenze, Rate-Limit, Freigabe-Modus, Ledger und
  Audit wie bei einem Agent-Aufruf. Verlangt der Modus eine Freigabe, antwortet die API mit `approval_required`; die
  Aktion läuft erst nach der Freigabe in Jarvis.
* **Freigeben/Versenden eines Entwurfs:** gibt es in Jarvis nicht. Die Oberfläche bietet dafür nur den Sprung in das
  Lead-Tool (`web_url`, Standard `http://127.0.0.1:3100`), wo die bisherige Freigabelogik (Gates, Opt-outs, Cooldown,
  `draft_only`) unverändert gilt.
* **Analyse:** aus `list_campaigns` und `status` berechnet (aktueller Stand je Station, je Kampagne, offene Aufgaben).
  Kein neues Rechenverfahren des Lead-Tools, nur Summen vorhandener Zahlen.
* **Postausgang:** Das MCP liefert nur die Zahl der Vorschauen. Die Liste braucht ein neues Lese-Werkzeug im Lead-Tool
  (siehe Offene Punkte); bis dahin zeigt die Oberfläche die Zahl und den Sprung ins Lead-Tool.

### Schnittstellen (`/api/sales`, nur Rollen `owner`/`mobile_owner`)
| Methode | Pfad | Quelle |
|---|---|---|
| GET | `/status` | Verbindung, Fähigkeiten, `status` |
| GET | `/statuses` | Enum aus dem Schema von `list_leads`, Bezeichnungen und Stationen |
| GET | `/campaigns`, `/campaigns/{id}` | `list_campaigns`, `get_campaign` |
| GET | `/leads?campaign_id&status&limit&offset`, `/leads/{id}` | `list_leads`, `get_lead` |
| GET | `/review?limit` | `review_queue` |
| GET | `/outbox` | Zahl aus `status`, `available: false` |
| GET | `/analytics` | berechnet aus `list_campaigns` + `status` |
| GET | `/industries?q=` | `find_industry` |
| GET, POST | `/leads/export` `format=xlsx\|csv\|pdf`, `scope=lead\|campaign\|all\|selection`, `id`, `status`, `lead_ids` | `list_leads` (alle Seiten) + `get_lead`, siehe „Export“ |
| POST | `/leads/{id}/redraft` `{note, request_id}` | Executor → `ext_pje_sales_ai_request_redraft` |
| POST | `/campaigns` `{region, industry_key, …, request_id}` | Executor → `ext_pje_sales_ai_create_campaign` |

`request_id` (vom Client je Absenden erzeugt) bildet den Idempotenzschlüssel: Wiederholungen derselben Absendung
laufen nicht doppelt, eine neue Absendung mit derselben Anweisung schon.

Fehler: Server nicht eingerichtet → 409, nicht verbunden → 503, „nicht gefunden“ → 404, sonstige Werkzeugfehler → 502.
Fehlermeldungen werden vor der Ausgabe von Zugangsdaten in URLs bereinigt.

### Clients
* **Desktop:** neuer Eintrag „Kundensuche“ im Systempanel (`SYSTEM_VIEWS`), gleiche Bausteine wie UpTik/Social
  (`Tabs`, `Section`, `StatusText`, `EmptyState`, `ErrorState`, `Dialog`, `useQuery`/`useAction`). Slash-Befehl
  `/kundensuche`.
* **Handy:** Bildschirm `/sales`, gleiche Endpunkte über die Allowlist des TLS-Gateways, Bausteine aus `hud.dart`.
* **Browser-/Remote-Client:** nutzt die Desktop-Oberfläche; der Sprung ins Lead-Tool erscheint nur, wenn `web_url`
  vom Client aus erreichbar ist (nicht `127.0.0.1` bei Remote).

### Export (2026-12-11, Ausbau am selben Tag)
Sir exportiert Leads selbst als **Excel (.xlsx, Standard), CSV oder PDF** – in der Desktop-App und in der Handy-App.
Der Core (`jarvis.sales.export`, `jarvis.sales.pdf_brand`, `SalesService.export_bundle`) baut die Datei aus denselben
MCP-Antworten, ohne Abfrage im Lead-Tool zu kopieren und ohne Änderung am Lead-Tool.

**Endpunkt:** `GET /api/sales/leads/export?format=xlsx|csv|pdf&scope=…&id=…&status=…` (Auth wie alle
`/api/sales`-Routen: nur Sirs Geräte, Rolle `owner`/`mobile_owner`). `POST` mit demselben Inhalt für lange Auswahlen.
Antwort mit `Content-Type`, `Content-Disposition`, `X-Lead-Count`, `Cache-Control: no-store`. Der Pfad liegt bewusst
unter `/api/sales` (nicht `/api/leads`), damit Auth, Gateway-Allowlist und Audit wie im übrigen Bereich greifen.

| `scope` | Inhalt | Dateiname |
|---|---|---|
| `lead` + `id` | eine Lead-Akte, nur `get_lead` (kein Blättern) | `lead_<firma>_<datum>.<ext>` |
| `campaign` + `id` | alle Leads der Kampagne, optional `status` | `leads_<kampagne>[_<status>]_<datum>.<ext>` |
| `all` | alle Leads aller Kampagnen, optional `status` | `leads_alle[_<status>]_<datum>.<ext>` |
| `selection` + `lead_ids` | angekreuzte Leads im Filter (Desktop) | `leads_auswahl_<datum>.<ext>` |

Ohne `scope` (ältere Clients) ergibt sich der Umfang aus `lead_ids`/`campaign_id`. **Leerer Export** → 404
„… nichts zu exportieren“ statt einer leeren Datei; die Apps zeigen „Nichts zu exportieren“.

* **Vollständigkeit:** `list_leads` wird in Seiten à 200 bis „weitere = 0“ durchgeblättert (doppelte IDs fallen weg;
  eine leere Seite beendet die Schleife). Meldet das Lead-Tool mehr, als geliefert wurde, steht ein Hinweis in der
  Datei. Kampagnen außerhalb der 50 neuesten aus `list_campaigns` werden einzeln mit `get_campaign` nachgeladen.
  Echter Lauf am 2026-12-11: 1243 von 1243 Leads, 86 PDF-Seiten, rund 25 s inklusive aller Lead-Akten.
* **Anreicherung:** bis 2000 Leads je Export wird `get_lead` aufgerufen (8 parallel): Branche, Belege,
  Score-Begründung, Verlauf, ausgewählter Entwurf, „Erstellt am“ (Verlaufseintrag ohne Vorstatus), „Letzte Aktivität“
  (neuester Verlaufseintrag). Darüber fehlen diese Felder, und ein Hinweis steht in der Datei.
* **Spalten (Excel/CSV):** Firma, Kampagne, Status, Score, Priorität, Ansprechpartner, E-Mail, Telefon, Website, Straße,
  PLZ, Ort, Branche, Quelle, Erstellt am, Letzte Aktivität, Kampagne vom, Belege (Kurzfassung), Google Maps,
  Lead-Akte (Link ins Lead-Tool), Fehler, Lead-ID sowie leere CRM-Spalten Nächster Schritt, Notiz, Kontaktiert am.
  Sortierung: Kampagne, dann höchster Score, dann Name.
* **Nicht erfunden:** Das Lead-Tool speichert keinen Ansprechpartner (Spalte bleibt leer, im PDF erscheint sie nur,
  wenn Werte da sind) und keine Quelle je Lead („Quelle“ = Suchquellen der Kampagne). „Google Maps“ ist eine Suche nach
  Name und Adresse. Notizen gibt es im Lead-Tool nicht; die CRM-Spalten sind für Sir.
* **CSV:** wie der Export des Lead-Tools (Semikolon, UTF-8 mit BOM, CRLF, Formel-Schutz, „+49 …“ bleibt lesbar),
  Datumswerte als `12.11.2026 10:00` (deutsches Excel liest sie als Datum).
* **Excel** (`openpyxl`): Blätter „Leads“ und „Übersicht“; Kopfzeile fett in PJE-Tinte mit Akzentlinie, Autofilter,
  Kopfzeile und Firmenspalte fixiert, Spaltenbreiten, echte Datumswerte (`DD.MM.YYYY [HH:MM]`), Links (Website,
  E-Mail, Maps, Lead-Akte), Text nie als Formel, Blattreiter in Akzentfarbe.
* **PDF** (`reportlab`) im PJE-Systems-Design: Kopfzeile mit der Vektor-Wortmarke von pje-systems.de, Dokumentart und
  Exportzeit auf **jeder** Seite; Fußzeile „PJE Systems · …“ und „Seite X von Y“ auf jeder Seite. Schriften Archivo und
  Geist Mono (OFL, eingebettet), Farben aus den CSS-Tokens der Website. Liste (Kampagne/Alle) im Querformat: Titel,
  Filter, Anzahl und Verteilung nach Status, Tabelle (Firma, Kampagne – entfällt im Kampagnen-Export –, Status, Score,
  E-Mail, Telefon, Ort, Website) mit wiederholtem Kopf und ohne geteilte Zeilen. Ein Lead: Lead-Akte im Hochformat
  (Kennzahlen, Kontakt und Stammdaten, Bewertung im Detail, Entwurf, Belege, Verlauf). Herkunft der Assets:
  `core/src/jarvis/sales/assets/README.md`; fehlt das Logo, steht „PJE Systems“ in Archivo an seiner Stelle.
* **Audit:** jeder Export schreibt `sales.export` (Format, Umfang, Anzahl, Bytes).
* **Desktop:** „Alle Leads exportieren“ oben in der Kundensuche (übernimmt den Statusfilter der Lead-Liste, ohne Filter
  eine Wahl weiter), „Exportieren“ über der Lead-Liste (Filter oder Auswahl), Menü an jeder Lead-Zeile, in der
  Lead-Akte, an jeder Kampagnenzeile und in der geöffneten Kampagne. Speichern-Dialog mit Downloads als Startordner,
  danach Hinweis mit „Öffnen“ und „Im Finder zeigen“ (Berechtigungen `opener:allow-reveal-item-in-dir` und
  `opener:allow-open-path` nur für .xlsx/.csv/.pdf unter `$HOME` → neuer Desktop-Build nötig).
* **Handy:** Export-Symbol oben rechts (alle Leads, Statusfilter abschaltbar), „Exportieren“ über der Lead-Liste,
  Symbol an jeder Lead- und Kampagnenzeile, „Exportieren“ in der Lead-Akte. Ein Sheet bietet Excel/CSV/PDF, lädt über
  die gepinnte Gateway-Verbindung (zu Hause und remote gleich; Gateway-Allowlist: nur `GET /api/sales/leads/export`)
  nach `cache/exports` und gibt die Datei per Android-FileProvider an „Teilen“ oder „Öffnen mit“. Exporte älter als
  24 h werden beim nächsten Export gelöscht. Neue APK nötig (FileProvider im Manifest, Bridge-Methode `handFile`).
* **Datenschutz:** Die Datei entsteht im Core und geht nur an das anfragende Gerät von Sir; kein Upload zu fremden
  Diensten. Weitergabe (Mail, Drive) passiert nur, wenn Sir sie selbst im Teilen-Menü auslöst.

### Keine neuen Tabellen, keine Migrationen
Weder in der Jarvis- noch in der Lead-Tool-Datenbank. Jarvis schreibt nur über die zwei vorhandenen MCP-Aktionen.

## Risiken
| Risiko | Umgang |
|---|---|
| MCP-Antworten sind für ein Sprachmodell geschrieben (deutsche Schlüssel) und können sich ändern | Übersetzung an einer Stelle (`sales/views.py`), fehlende Felder werden `null`, Unit-Tests mit den heutigen Antworten |
| Statusbezeichnungen und Stationen sind in `sales/views.py` nachgebildet (das MCP liefert keine Bezeichnungen) | Unbekannte Status zeigen den Schlüssel; die Statusliste selbst kommt aus dem Schema des Lead-Tools |
| `list_campaigns` liefert höchstens 50 Kampagnen | Analyse nennt die Grundlage ausdrücklich |
| MCP-Prozess stirbt (z. B. Lead-Tool-DB aus) | `/status` meldet `connected: false` mit Grund; Neuverbindung wie bisher über einen Core-Neustart |
| Lead-Tool läuft nur auf dem Mac | Kundensuche funktioniert nur, wenn der Core auf dem Mac mit dem Lead-Tool läuft; andere Clients sehen den Grund |

## Offene Punkte
1. **Postausgang als Liste und vollständige Analyse:** Im Lead-Tool (`apps/mcp/src/index.ts`) fehlen Lese-Werkzeuge
   `list_outbox` (outbound_messages mit Status, Kanal, Empfänger, Betreff, Zeitpunkten) und `analytics`
   (Kosten, Website-Befunde, Erreichte-Stationen-Trichter wie `/analytics`). Beides gehört in einen eigenen Job im
   Lead-Tool-Repository; Jarvis braucht danach nur je einen Endpunkt.
2. **Freigeben in Jarvis selbst:** bewusst nicht umgesetzt, weil das Lead-Tool kein Freigabe-Werkzeug anbietet. Wenn
   gewünscht: ein MCP-Werkzeug `approve_draft` im Lead-Tool (mit dessen Gates), in Jarvis mit Risiko `high` oder
   `always_ask`, damit jede Freigabe zusätzlich über das Jarvis-Freigabesystem läuft.
