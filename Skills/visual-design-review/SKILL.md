---
name: visual-design-review
description: >
  Multi-viewport screenshot capture + DOM telemetry for design review. Snapshot
  a URL across phone/desktop/foldable viewports and summarize the result.
compatibility: Created for Zo Computer
metadata:
  author: n5os-ode
  version: "1.0.0"
created: 2026-06-10
last_edited: 2026-06-10
version: 1.0
provenance: n5os-ode
---

# Visual Design Review

Capture screenshots and DOM telemetry across multiple viewports.

## When to Use

Use when a UI surface needs visual verification across common devices.

## Outputs

- Screenshot set
- DOM telemetry
- Manifest of what was captured
- Simple pass/fail notes

## Optional capture dependency

The help and import paths work without browser packages. Before capturing, install this skill's requirements and the Playwright Chromium browser. Missing capture dependencies fail explicitly.
