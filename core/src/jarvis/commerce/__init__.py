"""Jarvis Commerce: dropshipping from suppliers (CJdropshipping) to marketplaces (eBay).

Teil 1 – the foundation, deliberately not wired into ``AppState`` yet (no API route, no tool, no schedule):

* ``config``       – ``config/commerce.yaml``: margins, delivery time, excluded categories, listing limit, mode
                     (default ``dry_run``), tax status, spending/order limits, emergency stop
* ``credentials``  – CJ/eBay credentials only through the Jarvis secret store (Keychain), never in files or the DB
* ``guards``       – emergency stop, global kill switch and dry run in front of every external write
* ``types``        – validated value types of the adapter ports
* ``adapters``     – ``SupplierAdapter`` / ``MarketplaceAdapter`` (implementations in Teil 2 and Teil 3)
* ``models``       – tables ``commerce_*`` (migration ``e9f0a1b2c3d4``)

Inventory of the host codebase and integration points: ``docs/commerce/ARCHITEKTUR_IST.md``; provider endpoints:
``docs/commerce/API_ENDPOINTS.md``.
"""
