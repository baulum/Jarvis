# Jarvis Commerce – Bestandsaufnahme (Ist-Architektur)

Stand: 2026-12-10, Teil 1 (Grundgerüst). Grundlage: Lesen der Codebase im Job-Branch
`jarvis/jarvis-commerce-teil-1-bestand-505c0d18` (Basis `main` @ `d3d2de3`).

## 1. Projektstruktur

| Ordner | Inhalt |
|---|---|
| `core/` | Jarvis Core – Python-Backend (`src/jarvis`), Alembic-Migrationen (`migrations/`), Tests (`tests/`) |
| `config/` | YAML-Konfiguration: `jarvis.yaml`, `permissions.yaml`, `personality.yaml`, `personalities/`, `platform/`, `social/`, `mcp_servers.yaml` – neu: `commerce.yaml` |
| `desktop/` | Desktop-App (Tauri 2, React, TypeScript strict) |
| `apps/jarvis_mobile/` | Android-App (Flutter + Kotlin) |
| `bridge/` | JarvisBridge (Swift, macOS-Steuerung) |
| `device_agent/` | Device Agent für Windows/Linux/macOS (eigenes Python-Paket, eigene Tests) |
| `social/`, `whatsapp-sidecar/` | Remotion-Projekt (Node) bzw. WhatsApp-Sidecar (Node + Baileys) |
| `installer/`, `scripts/` | Einrichtung, Installationsskripte |
| `docs/` | Fachdokumentation, ADRs (`docs/adr/`) – neu: `docs/commerce/` |

## 2. Backend

- **Sprache/Laufzeit:** Python ≥ 3.13, Paketverwaltung `uv` (`core/pyproject.toml`, `core/uv.lock`).
- **Framework:** FastAPI + Uvicorn (`jarvis/main.py`, Port 8765), Router je Modul (`app.include_router(...)` in
  `main.py`, z. B. `social.api`, `uptik.api`, `sales.api`), Abhängigkeiten über `api/deps.py`.
- **Konfiguration:** pydantic v2, strikt (`extra="forbid"`) in `jarvis/config.py`; Werte aus `config/jarvis.yaml`,
  Overrides `JARVIS__ABSCHNITT__SCHLÜSSEL`. Unbekannte Abschnitte brechen den Start ab.
- **Zentraler Zustand:** `jarvis/app_state.py` (`AppState`) erzeugt alle Dienste (Executor, Task-Engine, Scheduler,
  Notifier, Connectoren, Module wie `social`, `uptik`, `whatsapp`) und startet/stoppt sie.

## 3. Datenbank

- **PostgreSQL 17 + pgvector**, Zugriff asynchron über SQLAlchemy 2 + asyncpg (`jarvis/db/__init__.py`:
  `init_engine`, `session_scope`). Passwort aus dem Schlüsselbund (`database.password_secret`).
- **Schema:** deklarativ in `jarvis/db/models.py` (gemeinsame `Base`). Portable Typen für Module, die auch unter
  SQLite getestet werden: `UTCDateTime`, `PortableJSON` (JSON/JSONB), `PortableBigInt`.
- **Migrationen:** Alembic, handgeschrieben in `core/migrations/versions/` (Dateiname `JJJJMMTT_<rev>_<name>.py`),
  lineare Kette. `jarvis/db/migrate.py` führt beim Core-Start `upgrade head` aus – keine manuellen Schritte.
  `tests/unit/test_migrations.py` verlangt genau einen Head (parallele Jobs erzeugten früher zwei).
  `migrations/env.py` nutzt `jarvis.db.models.Base.metadata` nur für Autogenerate; Upgrades brauchen sie nicht.
- **Testdatenbank:** Integrationstests nutzen `jarvis_test` (gesetzt in `tests/conftest.py`).

## 4. Scheduler

`jarvis/jobs/scheduler.py`: Cron-Zeitpläne (croniter) persistent in der Tabelle `schedules`, Takt
`scheduler.tick_seconds` (20 s), holt einen verpassten Lauf nach. Aktionen starten Playbooks oder Prompts;
Mindestabstand für Prompts 300 s. Tagesjobs: `daily_key` (Idempotenzschlüssel je Tag) und
`catch_up: "same_day"` – vom Social-Video-Modul genutzt, passend auch für Commerce-Tagesläufe (Teil 7).

## 5. Queue- und Job-Infrastruktur

Kein externer Broker (kein Redis/Celery). Stattdessen:
- **Task-Engine** (`jarvis/jobs/engine.py`): Playbooks = deterministische Schrittfolgen, persistiert in `tasks` /
  `task_steps`; Worker claimen mit Lease (`FOR UPDATE SKIP LOCKED`, 90 s) → Wiederaufnahme nach Absturz;
  deterministische Idempotenzschlüssel je Schritt (`task:<id>:<step>:<n>`); Wartezustände `waiting_approval`,
  `waiting_input`, `waiting_external`. Registrierung: `TaskEngine.register(Playbook)`.
- **ToolExecutor** (`jarvis/tools/executor.py`): jede Werkzeugausführung mit Schema-Prüfung, Not-Aus,
  Rollen-Obergrenze, Freigabepflicht, **Idempotenz-Ledger** (`tool_executions`) und Audit.
- **Agent-Aufgaben** (`jarvis/jobs/agent_task.py`): der Agent selbst als Task mit Checkpoints.
- Modul-eigene Warteschlange als Vorbild für Sonderfälle: UpTik (`jarvis/uptik/store.py`, eigene SQLite).

## 6. Agenten-Infrastruktur

- Agent = Claude Code CLI (`agent/claude_agent.py`); einziges Werkzeug-Set ist Jarvis' MCP-Server (`/mcp`).
- Werkzeuge: `ToolSpec` in `tools/registry.py` (`risk`, `writes`, `always_ask`, `private_args`, `prepare` …),
  gebündelt in Connectoren (`connectors/base.py`: `Manifest`, `tools()`, `health()`, `ConnectorManager`).
- Modellrouter (`agent/model_router.py`), Orchestrator (`agent/orchestrator.py`), Coding-Runner
  (`coding/runner.py`, darf nicht verändert werden – siehe unten).

## 7. Secret-/Credential-Speicherung (Schlüsselbund)

`jarvis/secrets.py` → `secret_store`: macOS-Schlüsselbund (Dienst `jarvis`) über `keyring`; Windows Credential
Manager (mit Aufteilung langer Werte), Linux Secret Service; auf Servern `JARVIS_SECRET_<NAME>`-Umgebungsvariablen
(haben Vorrang). Namen nach `^[a-z0-9][a-z0-9._-]{0,63}$`. Setzen: `jarvisctl secret set <name>`. Werte werden nie
geloggt oder über die API ausgegeben, nur ihr Vorhandensein.

## 8. Logging, Audit, Ereignisse

- `jarvis/logging_setup.py`: JSON-Lines `<log_dir>/core.jsonl` (rotiert) + Ringpuffer für die Live-Logs;
  `redact()` schwärzt Token-Muster als Sicherheitsnetz.
- `jarvis/security/audit.py`: hash-verkettetes Audit-Log (`audit_log`), sensible Schlüssel werden entfernt.
- `jarvis/events.py`: Event-Bus (`bus.publish`), Aktivitäts-Pipeline für Desktop/Handy.
- Not-Aus: `security/guards.py` `KillSwitch` (Datei `<data_dir>/KILL`, überlebt Neustarts).

## 9. Bestehende Tests

- pytest (asyncio auto, `--import-mode=importlib`), Konfiguration `pytest.ini` (Repo-Wurzel) bzw.
  `core/pyproject.toml`. `python3 -m pytest -q` an der Wurzel = `core/tests`.
- `tests/unit/` laufen ohne Dienste: Module mit DB nutzen SQLite/aiosqlite und Fakes (Muster: `unit/social/conftest.py`,
  `unit/whatsapp/conftest.py`). `tests/integration/` (Postgres) und `tests/e2e/` nur mit `-m integration|e2e`.
- CI (`.github/workflows/ci.yml`): `ruff check src tests`, `mypy src` (strict), `pytest -q tests/unit` auf Linux,
  zusätzlich Unit-Tests auf Windows/macOS.
- Ausgangslage vor Teil 1: `1445 passed, 91 skipped`.

## 10. Was Teil 1 angelegt hat

| Datei | Zweck |
|---|---|
| `core/src/jarvis/commerce/__init__.py` | Modulbeschreibung |
| `core/src/jarvis/commerce/config.py` | `CommerceConfig` aus `config/commerce.yaml`, Overrides `JARVIS_COMMERCE__…` |
| `core/src/jarvis/commerce/credentials.py` | CJ-/eBay-Zugangsdaten nur über `secret_store`, Wert nie in `repr`/Logs |
| `core/src/jarvis/commerce/guards.py` | Betriebsmodus, Not-Aus (Konfig + Datei `COMMERCE_STOP`), globaler KillSwitch |
| `core/src/jarvis/commerce/types.py` | validierte Werttypen (Money in `Decimal`, Adressen, Angebote, Bestellungen …) |
| `core/src/jarvis/commerce/adapters/` | `SupplierAdapter`, `MarketplaceAdapter`, Fehlerklassen |
| `core/src/jarvis/commerce/models.py` | Tabellen `commerce_*` |
| `core/migrations/versions/20261210_e9f0a1b2c3d4_commerce.py` | Migration (nur neue Tabellen) |
| `config/commerce.yaml` | Konfiguration mit sicheren Standardwerten |
| `core/tests/unit/commerce/` | Tests (Konfiguration, Schema-Constraints, Adapter, Zugangsdaten, Not-Aus) |
| `docs/commerce/ARCHITEKTUR_IST.md`, `docs/commerce/API_ENDPOINTS.md` | Dokumentation |

Keine bestehende Datei wurde verändert. Das Modul ist bewusst **noch nicht** in `AppState`, `main.py`,
Scheduler, Werkzeug-Registry oder Desktop eingebunden – es läuft im Core noch nicht mit.

### Entscheidungen in Teil 1

- **Eigene Konfigurationsdatei** statt Abschnitt in `jarvis.yaml`: `Settings` ist strikt; ein `commerce:`-Abschnitt
  oder eine Variable `JARVIS__COMMERCE__…` würde den Core-Start abbrechen. Deshalb Präfix `JARVIS_COMMERCE__`.
- **Sichere Standardwerte:** `mode: dry_run`. `live` lehnt die Validierung ab, solange Steuerstatus
  (`tax.status`) oder eines der vier Limits fehlt – es gibt keine erfundenen Beträge und keine Steuerannahme.
  `sandbox` braucht beides nicht.
- **Steuerstatus:** `unset | kleinunternehmer | regelbesteuert`; Steuersatz nur bei `regelbesteuert`, vom
  Steuerberater zu bestätigen. Der Code rechnet in Teil 1 noch nichts mit Steuern.
- **Not-Aus:** `emergency_stop: true` in der YAML **oder** Datei `<data_dir>/COMMERCE_STOP` sperrt alle externen
  Schreibaktionen; der globale Jarvis-`KillSwitch` sperrt zusätzlich alles. Angebot pausieren bleibt beim
  Commerce-Not-Aus erlaubt (Sicherheitsaktion), beim globalen Not-Aus nicht.
- **Idempotenz:** Lieferantenbestellung und Tracking-Upload verlangen `idempotency_key` als Pflicht-Keyword;
  Angebote haben die interne SKU als Pflichtfeld. Die Basisklassen prüfen Schlüssel und Not-Aus, **bevor** eine
  Implementierung den Anbieter erreicht. `types.idempotency_key()` erzeugt deterministische Schlüssel (gleicher
  Auftrag → gleicher Schlüssel nach Absturz). Zusätzlich Eindeutigkeits-Constraints in der Datenbank.
- **Geld** als `Decimal` im Code und als Cent-Integer + Währung in der Datenbank (keine Floats).
- **Schema:** gleiche `Base` wie der Rest von Jarvis, Tabellen eigenständig mit Präfix `commerce_`. Die Migration ist
  ein eingefrorener Schnappschuss (importiert nichts aus dem Code); ein Test baut beide Varianten unter SQLite und
  vergleicht Spalten, Defaults, Constraints, Indizes und Fremdschlüssel.

## 11. Integrationspunkte für die folgenden Teile

| Andockstelle | Bestehender Code | Wofür | Teil |
|---|---|---|---|
| Konfiguration | `commerce.config.load_commerce_config()` | Regeln, Limits, Modus | alle |
| Schlüsselbund | `jarvis.secrets.secret_store` über `commerce.credentials` | CJ-API-Key/Token, eBay-OAuth | 2, 3 |
| HTTP-Client | `httpx` (bereits Abhängigkeit) | Anbieter-Aufrufe | 2, 3 |
| Datenbank | `jarvis.db.session_scope`, Tabellen `commerce_*` | Repository-Schicht | 4–6 |
| Not-Aus | `AppState.kill_switch` → `CommerceGuard(kill_switch=…)` | globaler Stopp | 6 |
| Task-Engine | `TaskEngine.register(Playbook)` | Bestell-Pipeline mit Wiederaufnahme | 6 |
| Freigaben/Werkzeuge | `ToolSpec`/Connector (`connectors/base.py`), `ToolExecutor` | Agent-Werkzeuge, Freigabe vor Live-Aktionen | 6, 7 |
| Benachrichtigung | `AppState.notifier.notify(...)` | Fehler, Kundenanfragen, Limits | 6 |
| Audit | `security.audit.audit(...)` | zusätzlich zum `commerce_events`-Log | 6 |
| Scheduler | `jobs/scheduler.py` (`daily_key`, `catch_up`) | Product Hunter, Bestandsabgleich, Bestellabruf | 7 |
| API/Dashboard | neuer Router in `main.py`, Ansicht in `desktop/` | Übersicht, Not-Aus-Schalter | 7 |
| Dienst-Start | `AppState.__init__`/`start()`/`stop()` | Modul einhängen | 6/7 |

## 12. Dateien, die das Modul NICHT verändern darf

- `core/src/jarvis/config.py` (strikte `Settings`; kein `commerce`-Abschnitt dort)
- `core/src/jarvis/secrets.py`, `core/src/jarvis/security/*` (Schlüsselbund, Auth, KillSwitch, Audit)
- `core/src/jarvis/db/models.py` und `core/src/jarvis/db/__init__.py` (Commerce importiert nur `Base` und Typen)
- bestehende Migrationen in `core/migrations/versions/` und `core/migrations/env.py`
- `core/src/jarvis/tools/executor.py`, `tools/registry.py`, `tools/approval_mode.py` (Policy-Pipeline)
- `core/src/jarvis/jobs/engine.py`, `jobs/scheduler.py` (nur über `register`/Zeitpläne nutzen)
- `core/src/jarvis/coding/*` (Coding-Runner – ausdrücklich unangetastet lassen)
- `config/jarvis.yaml`, `config/permissions.yaml` (Werkzeug-Overrides erst mit Sirs Freigabe)
- bestehende Tests außerhalb `core/tests/unit/commerce/`

Ausnahmen, die erst ab Teil 6/7 nötig werden und dann gezielt erfolgen: je eine Zeile zum Einhängen in
`app_state.py` (Dienst) und `main.py` (Router).

## 13. Datenschutz

`commerce_orders.shipping_address` enthält personenbezogene Daten (Name, Anschrift, ggf. Telefon) – nur für die
Auftragsabwicklung. `commerce_events` darf keine Adressen und keine Secrets enthalten. Löschfrist,
Auskunfts-/Löschprozess und Hinweis in der Datenschutzerklärung sind offen (Teil 6, mit qualifizierter Prüfung).

## 14. Offene Punkte für die folgenden Teile

**Teil 2 – CJ-Adapter:** Endpunkte aus `API_ENDPOINTS.md` in der Sandbox verifizieren; Token-Abruf/-Erneuerung
mit `store_token`; Rate-Limit (ab 1 Anfrage/s) und Punktekontingent einhalten; Statusabbildung auf
`SupplierOrderState`; ob nach `createOrderV2` bezahlt werden muss; Fehlercodes → Retryable/Permanent;
`max_idempotency_key_length = 50` laut Doku bestätigen; Sandbox-Zugang klären.

**Teil 3 – eBay-Adapter:** OAuth (User-Token, Scopes, Refresh), Basis-URLs Produktion/Sandbox, Geschäftsrichtlinien
und Artikelstandort, Marketplace-ID Deutschland, Kategorie-/Aspekte-Ermittlung, Offer-ID zur SKU, Käufernachrichten
(Quelle für `commerce_inquiries`), Rate-Limits, Doppel-Upload-Schutz beim Tracking.

**Teil 4 – Product Hunter:** Suche über `SupplierAdapter`, Ausschlusskategorien (`is_excluded_category`) plus
Prüfung der Produktmerkmale (nicht nur Kategorienamen), Lieferzeit ≤ 5 Werktage, Lagerbestand, Repository für
`commerce_products` und `commerce_price_history`.

**Teil 5 – Listing/Pricing/Compliance:** Preisformel mit eBay-Gebühren und Steuerstatus (erst wenn `tax.status`
gesetzt), Mindest-Deckungsbeitrag 5 € und Marge 25 % prüfen, Tageslimit 100 Listings durchsetzen,
Pflichtangaben (Herstellerangaben/GPSR, Widerruf, Versand), SKU-Schema festlegen.

**Teil 6 – Pipeline/Support:** Bestellabruf → `commerce_orders` → Lieferantenbestellung mit
`idempotency_key()` → Tracking-Upload; Ausgaben-/Bestelllimits durchsetzen; Ereignislog schreiben; Kundenanfragen;
Benachrichtigungen; Löschkonzept für Adressen; Einhängen in `AppState` und `KillSwitch`.

**Teil 7 – Scheduler/Dashboard:** Zeitpläne (Product Hunter, Bestand/Preis, Bestellungen), API-Router,
Desktop-Ansicht mit Modus, Limits, Not-Aus-Schalter und Ereignislog.

**Von Sir festzulegen, bevor `live` möglich ist:** Steuerstatus von PJE Systems (mit Steuerberater) und die vier
Limits (`max_order_value_eur`, `max_daily_spend_eur`, `max_orders_per_day`, `max_open_supplier_orders`).
