# Atlas Travel Insurance customer discovery

Atlas is a fictional mid-size travel insurer. Claims handlers copy incident and expense details from a claims platform and search policy wording manually. Senior handlers track approvals in the queue. Finance investigates duplicate or ambiguous payments with limited correlation across systems.

| Stakeholder | Discovery question | Simulated finding |
|---|---|---|
| Claims lead | Where does a routine claim spend time? | Finding the applicable policy wording and collecting receipts dominate manual review. |
| Senior handler | What must a reviewer see? | Policy version, reason, verified evidence status and proposed amount. |
| Finance | What happens after a settlement timeout? | The outcome is unknown until the payment provider confirms the original transaction. |
| Security and IT | Who can view and authorize claims? | Use federated roles and scope each action to the current customer account. |

## Pilot agreement

Start with travel-delay meal claims. Ingest synthetic evidence-verification results from a mock claims API. Produce a recommendation in shadow mode and measure agreement with labeled outcomes. Enable a sandbox payment only after an approver confirms the current claim revision.

Exclude real payment rails, OCR, policy underwriting and automatic claims denial. Legal and operations would supply effective-date rules and approval policy before a live deployment. The sample assumes the incident date selects the applicable version.

Use policy and amount agreement, evidence referrals, manual minutes per eligible case, retry outcomes and gross capacity value for the acceptance review. A real pilot would also track false approvals and missed escalations by plan and adjust rollout criteria with the insurer.
