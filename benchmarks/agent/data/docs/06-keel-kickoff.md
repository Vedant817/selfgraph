# Project Keel kickoff
Date: 2025-02-10
Type: meeting notes
Attendees: Tomasz Wierzba, Celeste Moreau, Dev Raman, Mira Okafor

Project Keel reworks invoicing inside Ledgerline. The Payments team owns Keel and
Tomasz leads it. Celeste works on Keel full time.

Today Ledgerline depends on Harbor (invoice events) and on Keyring (it signs
invoices with certificates from Keyring).

Decision: move Ledgerline off Harbor. Invoice events will go as direct calls
through Atlas Gateway instead. Reason: Harbor consumer lag has delayed invoice
events twice this quarter. Decided by Tomasz, Mira agreed.
