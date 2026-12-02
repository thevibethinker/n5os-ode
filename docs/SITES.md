---
created: 2026-01-18
last_edited: 2026-12-02
version: 2.0
provenance: n5os-ode-v1; managed Sites reference review
---

# Sites Protocol

Zo-managed Sites are workspace projects whose development runtime and published
service are managed by the platform. Keep the project source under `Sites/` and
read its README, AGENTS and local policy before editing. The project's current
configuration determines its source location; a `-staging` suffix does not by
itself define a separate production copy.

## Create and develop

1. Choose a kebab-case project slug and use the current platform Site creation
   tool. Inspect its schema instead of inventing configuration fields or ports.
2. Read the generated project configuration and use its managed development
   preview to verify changes. Check whether the preview requires workspace
   sign-in before sharing it.
3. Make and test changes in that project's source directory. Keep any existing
   staging arrangement when the project explicitly documents one.
4. Use Git or the project's existing versioning procedure to keep reviewed
   changes and rollback information. An inbox copy is a snapshot, not an
   instruction to overwrite or relocate the active project.

The platform manages the Site process and its development runtime. Do not
manually register a production or staging user service, allocate ports, launch
a second entrypoint, or restart a backing service to deploy a managed Site.

## Publish a managed Site

Publishing is an external-state action. Require explicit authorization for the
identified project and destination, inspect the current publish tool schema,
and use the platform's Site publish operation. The publish operation creates
or updates the backing service and production build.

Preserve existing public/private visibility and attached domain configuration
unless the owner explicitly requests a change. When republishing, leave the
visibility parameter unspecified unless a change is authorized. Confirm the
intended visibility for a new deployment before publishing. Never toggle
visibility as a restart or troubleshooting technique.

Verify the resulting URL, intended visibility and deployed behavior. Report
what was checked and any failure. Do not replace this flow with copying source
into a second directory, deleting production files, or manually restarting a
service. Do not infer publication authorization from a request to preview.

## Separately managed applications

A custom application may use a raw user service instead of the managed Site
primitive. Such a project needs its own explicit deployment contract covering
source, build output, service identity, allocated port where applicable,
visibility, secrets and rollback. Follow that contract and the current service
tools with authorized targets. No universal staging-to-production copy script
or hard-coded port convention ships with Ode.

Do not apply a custom-service procedure to a Zo-managed Site or register a
second service for an existing Site. If the hosting primitive is unclear,
inspect the project's configuration and platform inventory before acting.

## Protection and recovery

Check the actual protection markers and local policies before moving, deleting
or overwriting project files. A misplaced directory is a finding to resolve
with preservation evidence and appropriate authorization, not permission to
move it automatically. Preserve source, deployment configuration and rollback
references before any authorized migration. Diagnose failures from the actual
platform status and logs; use its supported recovery operation.
