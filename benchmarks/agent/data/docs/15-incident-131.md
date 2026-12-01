# Postmortem INC-131: failed invoice export
Date: 2025-05-02
Type: incident report

Summary: Ledgerline invoice exports failed for Pellucid Marine for six hours.

Cause: a Keyring certificate expired. Ledgerline uses it to sign invoices and
could not sign the export.

Customers affected: Pellucid Marine, which calls Ledgerline exports through
Atlas Gateway.

Response: Celeste Moreau rotated the certificate. Priya Castellanos, Pellucid's
account manager, handled the customer updates.
