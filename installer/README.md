---
created: 2026-12-02
last_edited: 2026-12-02
version: 1
provenance: Ode installer maintainers
---
# Installer adapters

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
