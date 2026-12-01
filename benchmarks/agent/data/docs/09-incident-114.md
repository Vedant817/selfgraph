# Postmortem INC-114: delayed notifications
Date: 2025-03-11
Type: incident report

Summary: Beacon notifications were delayed by about 40 minutes between 08:10
and 08:55.

Cause: Harbor consumer lag after a partition rebalance. Beacon could not
publish while Harbor was behind.

Customers affected: Fenmoor Grocers (delivery window messages) and Ashgrove
Clinics (appointment reminders).

Response: Ines Duarte led the response. Bram Osei rebalanced the partitions.

Follow up: Platform to look at retries for Beacon.
