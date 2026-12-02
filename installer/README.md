---
created: 2026-12-02
last_edited: 2026-12-02
version: 1
provenance: Ode installer maintainers
---
# Installer adapters

New installations require a private JSON profile outside this source checkout: run `bash install.sh --target /absolute/target --adapter offline --profile /absolute/private-profile.json --dry-run`, review the affected keys, then apply the same command without the preview flag. The profile must be owned by the current operating-system user and have no group or other permissions. The target stores its validated profile with mode 0600 in a mode-0700 metadata directory. Never publish the profile, target, generation snapshots or pack payload.

Profiles have schema_version 1, kind (personal or company), owner (name and handle), and an IANA timezone. Company profiles additionally require company.name, members, accounts, approvers and owner.member_id. The owner is a human member; every account must have permitted members and exactly one nonempty approver assignment. Empty accounts and approvers are valid setup state and permit no account actions. Policy applies to all members, but prompts do not authenticate them or enforce isolation on a shared machine. Company installation omits Personal and adds a company operating contract.

Updates use the stored profile. An explicit profile change requires both the change-profile flag and the fingerprint returned by a preview, supplied as confirm-plan. Migration from the earlier bound schema-2 installer similarly requires the migrate flag, an explicit profile, and preview confirmation. Copied targets, edited entries, unknown ownership, unfinished remote writes and retired host rule identifiers are held for reconciliation. A retired rule cannot silently remain enabled while its replacement is reported installed.

Private packs use a pack.json manifest with schema 1, id, release, files and overrides. Each file declares path, source, sha256 and mode. Paths must be inside Company/Packs followed by the exact pack ID and a relative filename. The installer takes a private verified snapshot, so an unchanged pack survives later core updates without reopening its source. This version limits one pack snapshot to 64 MiB locally. This is an implementation limit, not a provider limit.

An override declares key, field, owner set to core, source_sha256 and value. The public template registry explicitly allows only the response_style field of the preferences configuration, with concise or detailed values. No safety, authority, routing, code or metadata override is available. When the underlying source digest changes, update stops until the pack is rebased. An unrelated core update preserves the override and namespaced additions.

Pack removal requires remove-pack, a preview, and its confirm-plan fingerprint. Verified overridden fields return to the core value; added files remain on disk and are reported retired. Locally edited additions or overrides stop removal. Physical deletion is deliberately unsupported. A rollback selects the current completed generation ID and also requires preview confirmation. It restores only recorded preimages whose current values still match the installer’s last write; new additions are retained and reported. Initial installation, schema-2 migration reversal, unsupported remote persona restoration and an interrupted rollback require manual reconciliation. An interrupted normal installation instead resumes the identical recorded plan through update; uncertain remote operations are never resent automatically.

The entire operation is preflighted before payload mutation. A private transaction records preimages and verified per-key progress. The previous complete generation remains available; the completed generation is committed only after exact readback. This is not distributed atomicity. Remote writes require the maintenance flag to acknowledge exclusive host access. The command adapter and Zo adapter still need independently verified provider authority; no live host is exercised by offline tests.

Canonical identity locations are explicitly registered and checksum-pinned. The renderer substitutes one pass in reviewed prose segments or declared resource string fields. Unknown, changed or surviving slots fail before mutation. Code, URL destinations, filenames and executable instructions cannot contain rendered identity. Source bytes remain generic and unchanged. The release template check also rejects profile syntax outside declared locations and individually reviewed implementation/test files.

The offline adapter is the reference implementation. Each key names one local JSON resource under the target's `.ode/offline` directory. Files use an independent `file/` key space. The installer checks readback and persists the last verified hash. On interruption, retry using `--update`. Retired entries stay on disk with ownership history.

To integrate a separately supplied host adapter, select `--adapter command --adapter-command /absolute/path/to/executable`. The executable reads one JSON request on stdin and writes one JSON response on stdout. It must bind stable Ode keys to a single installation and host resource, reject duplicate matches, and preserve user-owned entries. Use the same host binding on all updates.

- A get request contains `operation: get` and `key`. Return the exact normalized resource or JSON null if absent.
- A put request contains `operation: put`, `key`, `expected` (null for create) and `value`. Compare the current host resource with expected before changing it. Refuse unsupported operations and ambiguous host identity.
- Successful responses contain `ok: true`, the matching `key` and `value`. Return a nonzero status on failure. The installer issues a separate get after every put.
- Rule values contain condition and instruction. Persona values contain name and body. A host integration must translate distribution routing placeholders to verified host IDs. Zo's persona editor lacks exact prompt replacement. Report unsupported edits as failures and preserve the existing persona.

The built-in Zo adapter implements MCP list, create, rule edit and readback with stable markers. Select it explicitly with `--adapter zo --zo-namespace NAME` and the intended host's identity token in `ZO_CLIENT_IDENTITY_TOKEN`. The installer pins the namespace and credential fingerprint at installation. Credential rotation requires operator reconciliation. Use one namespace per installation. Remote changes use a fresh comparison immediately before calling Zo. The API has no atomic conditional edit, so concurrent host edits must be excluded operationally. Unknown response shapes and uncertain remote creates stop the installation. Unsupported persona updates require manual reconciliation. Offline fixtures cover this transport; deployment on a live Zo remains unverified.

After an intentional payload change, stage the intended file names and run `python3 installer/build_manifest.py --version RELEASE` from the checkout. Review the resulting manifest diff alongside the changed payload. Package versions identify releases. Changes to local permission bits also count as edits.

Preview either command with `--dry-run`. The receipt separates planned writes from verified existing entries and conflicts. Preview does not create a target or journal and sends only read requests. A remote read can still require authentication.

The installation manifest binds ownership to the target's canonical absolute path, directory device and inode, and adapter binding. A copy or move to another target requires a fresh installation and manual reconciliation. A user with unrestricted write access to the host can alter installer code and manifests. Descriptor-relative I/O protects against redirected symlink components. Use exclusive access for updates when other processes can move target directories or edit files concurrently.

Any uncertain remote write remains pending until exact readback confirms its intended value. When the host still shows the earlier value or another value, the receipt reports a failure. Reconcile the resource and its journal entry with the operator before retrying.
