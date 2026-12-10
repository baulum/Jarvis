# Jarvis Commerce – Anbieter-Endpunkte

Stand: 2026-12-10 (Teil 1). Diese Liste ordnet jeder Methode der Adapter-Interfaces
(`core/src/jarvis/commerce/adapters/`) den Endpunkt zu, der sie später umsetzt.

**Status aller Einträge: „noch nicht verifiziert“.** Pfade und Methoden stammen aus den öffentlichen
Dokumentationsseiten (siehe Quelle je Tabelle), wurden aber noch nicht gegen die echte API (Sandbox) aufgerufen.
Feldnamen, Pflichtparameter, Fehlercodes, Paginierung und Rate-Limits werden in Teil 2 (CJ) bzw. Teil 3 (eBay)
beim Bauen der Adapter am Original geprüft und hier auf „verifiziert (Datum, Sandbox-Aufruf)“ gesetzt. Was nicht
in der Dokumentation steht, wird nicht angenommen – dann bleibt die Zelle „offen“.

## CJdropshipping → `SupplierAdapter`

Quelle: developers.cjdropshipping.com, API 2.0 (Seiten „1 Authentication“, „3 Product“, „5 Shopping“,
„6 Logistic“, „Interface Call Restrictions“), gelesen am 2026-12-10.
Basis-URL laut Doku: `https://developers.cjdropshipping.com/api2.0/v1` – Status: noch nicht verifiziert.

| Interface-Methode | Endpunkt (laut Doku) | HTTP | Status | Anmerkung |
|---|---|---|---|---|
| Authentifizierung (intern, kein Interface) | `/authentication/getAccessToken` | POST | noch nicht verifiziert | Body `apiKey`; Access- und Refresh-Token je ca. 180 Tage; Header `CJ-Access-Token` |
| Authentifizierung (intern) | `/authentication/refreshAccessToken` | POST | noch nicht verifiziert | Body `refreshToken` |
| `search_products` | `/product/listV2` (alternativ `/product/list`) | GET | noch nicht verifiziert | Welche Variante, Filter und Paginierung: offen |
| `get_product` | `/product/query` | GET | noch nicht verifiziert | Varianten über `/product/variant/query` falls nicht enthalten: offen |
| `get_stock` | `/product/stock/queryByVid` | GET | noch nicht verifiziert | je Variante (vid) |
| `quote_shipping` | `/logistic/freightCalculate` | POST | noch nicht verifiziert | Lieferzeit-Angabe (Tage, Format): offen |
| `create_order` | `/shopping/order/createOrderV2` (es gibt auch `createOrderV3`) | POST | noch nicht verifiziert | Idempotenz-Schlüssel → Feld `orderNumber` (Doku: Pflicht, Länge 50, Duplikat wird mit `ORDER_CODE_EXIST` abgelehnt). Ob die Bestellung danach bezahlt werden muss (`/shopping/pay/payBalance`): offen |
| `get_order_status` | `/shopping/order/getOrderDetail` | GET | noch nicht verifiziert | Abbildung der CJ-Status auf `SupplierOrderState`: offen |
| `get_tracking` | `/logistic/trackInfo` | GET | noch nicht verifiziert | Alternative `/shopping/order/getOrderLogisticsInfo`: offen |

Sandbox: Die Doku beschreibt eine Sandbox und Sandbox-Hilfsendpunkte (`/shopping/sandbox/simulatePay`,
`/shopping/sandbox/updateStatus`, `/shopping/sandbox/updateTrackNumber`). Wie sie angesprochen wird (eigene
Basis-URL oder Konto-Schalter): noch nicht verifiziert.
Rate-Limits laut Doku: kontostufenabhängig ab 1 Anfrage/s, `getAccessToken` 1/s, höchstens 3 Konten je IP und
24 h, Tageskontingent über ein Punktesystem – noch nicht verifiziert.

## eBay → `MarketplaceAdapter`

Quelle: developer.ebay.com, API-Referenz der Sell APIs (Operationsliste der Seite
`api-docs/sell/inventory/resources/offer/methods/withdrawOffer`), gelesen am 2026-12-10. Angegeben ist der Pfad
relativ zur jeweiligen API. Basis-URLs (Produktion/Sandbox) und Versionen: noch nicht verifiziert.

| Interface-Methode | API | Operation (laut Doku) | HTTP + Pfad | Status | Anmerkung |
|---|---|---|---|---|---|
| `create_listing` | Sell Inventory API | `createOrReplaceInventoryItem` → `createOffer` → `publishOffer` | `PUT /inventory_item/{sku}`, `POST /offer`, `POST /offer/{offerId}/publish` | noch nicht verifiziert | SKU = interne SKU (Idempotenz) |
| `update_listing` | Sell Inventory API | `createOrReplaceInventoryItem`, `updateOffer` | `PUT /inventory_item/{sku}`, `PUT /offer/{offerId}` | noch nicht verifiziert | `offerId` zur SKU über `getOffers` (`GET /offer`) |
| `pause_listing` | Sell Inventory API | `withdrawOffer` | `POST /offer/{offerId}/withdraw` | noch nicht verifiziert | beendet das Angebot, Offer bleibt erhalten |
| `fetch_orders` | Sell Fulfillment API | `getOrders` | `GET /order` | noch nicht verifiziert | Filter nach Zeitraum, Paginierung: offen |
| `upload_tracking` | Sell Fulfillment API | `createShippingFulfillment` | `POST /order/{orderId}/shipping_fulfillment` | noch nicht verifiziert | Doppel-Upload-Schutz über `getShippingFulfillments` (`GET /order/{orderId}/shipping_fulfillment`) + eigener Schlüssel |

Offen für Teil 3 (nicht geraten): OAuth-Endpunkt und Scopes (User-Token mit Refresh-Token), benötigte
Geschäftsrichtlinien (Zahlung, Versand, Rücknahme) und Artikelstandort für `createOffer`, Marketplace-ID für
Deutschland, Kategorie-/Aspekt-Ermittlung (Taxonomy API), Nachrichten von Käufern für Kundenanfragen
(welche API: offen), Rate-Limits.
