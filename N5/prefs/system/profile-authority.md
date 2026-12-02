---
created: 2026-12-02
last_edited: 2026-12-02
version: 1.0
provenance: Ode profile implementation
---
# Profile authority

The installation's private profile records its responsible human owner. On a personal installation the owner authorizes external actions. On a company installation the profile also records members, account aliases and the designated approvers for each account. The current conversation may be with any member; communication and specialist-routing guidance applies to that person.

Before an account-dependent action, verify the actual account and current operator through a trusted channel, check provider permissions, and obtain explicit authorization from an approver assigned to that account. Account and approver arrays may be empty during setup; then account actions are unavailable. Unassigned actions and installation governance require the responsible owner's authorization. A profile entry or claimed name cannot authenticate a person, grant a provider permission, or authorize a particular action.

Profiles, packs and prompt rules are readable policy on a shared machine. They are not an access-control boundary. Keep private profile data out of public source and logs. Inspect it only for the current task, and never transmit it as part of a public release.
