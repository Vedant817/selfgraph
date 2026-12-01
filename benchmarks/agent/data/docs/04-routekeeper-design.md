# Routekeeper design notes
Date: 2025-01-28
Type: wiki page
Author: Lena Hartwig

Routekeeper (RK) is the route planning engine and the core of the product.

- It reads demand history from Quartz to forecast load, so it depends on Quartz.
- It consumes order events from Harbor, so it depends on Harbor.
- It does not call Ledgerline or Keyring.

Open question: Routekeeper has no fallback when Quartz is slow. Tracked for Q3.
