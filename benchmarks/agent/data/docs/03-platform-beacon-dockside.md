# Platform: Beacon and Dockside
Date: 2025-02-03
Type: wiki page

Beacon is the customer notification service (delivery windows, appointment
reminders, delay alerts). The Platform team owns it. Beacon publishes every
outgoing message through Harbor, so Beacon depends on Harbor.

Dockside is the customer portal, also owned by Platform. Dockside depends on
Routekeeper for route plans, on Ledgerline for invoices, and on Beacon for
alert settings. All Dockside traffic enters through Atlas Gateway, so Dockside
depends on Atlas Gateway too.
