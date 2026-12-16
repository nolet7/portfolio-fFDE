# Operations runbook

- Check `/health` for database and connector availability. Check `/ops` with a customer-scoped bearer token for queue state and recorded payment attempts.
- A worker leases a job for 30 seconds. If it exits mid-operation, a worker can reclaim the lease after expiry. A late worker cannot update a job after its lease is reassigned.
- Payment requests time out after three seconds. The worker retries the original request with the same outbox key. The sandbox commits each key once and returns its original receipt on replay.
- Permanent HTTP failures and five unsuccessful attempts move the claim to `manual`. Look up the key in the claim audit, reconcile it with the provider and record the result in the operations system before initiating any separate payment. This capstone has no manual reconciliation UI.
- To pause sandbox writes, set `PAYOUT_MODE=shadow` and stop the payment worker. Shadow mode blocks new approvals. Stopping the worker also prevents pending jobs from being dispatched.
- Back up both state volumes with the services stopped before a deployment change. Restore consistent snapshots when rolling back across state changes. Do not delete volumes to restart the application.
- For production, use a transactional managed database, schema migrations, automated backups and restoration exercises, a dedicated provider status lookup, restricted network access, centralized logs and metrics, and signed release promotion.
