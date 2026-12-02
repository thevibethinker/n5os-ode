"""One close interface for native sessions, harness adapters and manifests."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import core, guards
from . import engine, git_ops
from .safety import CloseError, identifier, load, safe_path, save


def context(convo_id: str | None, slug: str | None, expected: str | None, tier: int | None) -> dict:
    """Read context without executing writers or using a shell."""
    state = guards.load_session_state(identifier(convo_id)) if convo_id else {}
    detected = guards.detect_context(state)
    if slug:
        identifier(slug)
        if detected == 'drop' or state.get('build_slug') not in (None, slug):
            raise CloseError('Explicit build conflicts with session identity')
        detected = 'build'
    if expected and expected != detected:
        raise CloseError(f'Alias requires {expected}, observed {detected}; use universal close')
    if detected == 'build':
        slug = slug or state.get('build_slug')
        valid, reason = guards.validate_build_context(identifier(slug))
        if not valid:
            raise CloseError(reason)
        data = core.gather_build_context(slug)
    elif detected == 'drop':
        valid, reason = guards.validate_drop_context(state)
        if not valid:
            raise CloseError(reason)
        data = core.gather_drop_context(convo_id, identifier(state.get('drop_id') or state.get('worker_id')), identifier(state['build_slug']))
    else:
        if not convo_id:
            raise CloseError('Explicit session identity required')
        data = core.gather_thread_context(convo_id)
    data.update({'context': detected, 'mode': 'context-only', 'convo_id': convo_id,
                 'tier': tier or state.get('tier_override') or data.get('tier', 3 if detected == 'build' else 1),
                 'finalization': 'not-finalized'})
    return data


def main(argv: list[str] | None = None, expected_context: str | None = None) -> int:
    parser = argparse.ArgumentParser(description='Unified close: inspect, capture, preview, apply, or explicitly authorized push')
    parser.add_argument('--convo-id')
    parser.add_argument('--slug')
    parser.add_argument('--tier', type=int, choices=[1, 2, 3])
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--apply', action='store_true', help='Execute reviewed manifest; default is preview')
    parser.add_argument('--capture', nargs='*', metavar='PATH', help='Capture exact paths BEFORE editing, including absent future files')
    parser.add_argument('--scope', help='Repository-relative immutable ownership capture')
    parser.add_argument('--manifest', help='Reviewed version 2 manifest, repository-relative')
    parser.add_argument('--push-approval', help='Separately authorized exact push approval JSON')
    parser.add_argument('--root', default='/home/workspace')
    parser.add_argument('--force', action='store_true', help='Legacy option; never bypasses safety/identity')
    parser.add_argument('--skip-positions', action='store_true', help='Compatibility only: no legacy positions writes')
    parser.add_argument('--status', choices=['complete', 'partial', 'failed', 'blocked'], default='complete')
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.apply and args.dry_run:
            raise CloseError('--apply and --dry-run are mutually exclusive')
        convo_id = args.convo_id or next((os.environ[k] for k in ('CONVO_ID', 'ZO_CONVERSATION_ID', 'CONVERSATION_ID') if os.environ.get(k)), None)
        if sum([args.capture is not None, bool(args.manifest), bool(args.push_approval)]) > 1:
            raise CloseError('Choose exactly one operation')
        if args.capture is not None:
            if not convo_id or not args.scope:
                raise CloseError('Capture requires --convo-id and --scope')
            data = git_ops.capture(root, identifier(convo_id), args.capture)
            target = safe_path(root, args.scope)
            if target.exists():
                raise CloseError('Ownership capture is immutable; do not overwrite it')
            if args.apply:
                save(target, data)
            data['execution'] = 'captured' if args.apply else 'preview-not-captured'
        elif args.manifest:
            if not args.scope:
                raise CloseError('Manifest requires immutable --scope')
            manifest = load(safe_path(root, args.manifest))
            baseline = load(safe_path(root, args.scope))
            if convo_id and convo_id != manifest.get('session'):
                raise CloseError('CLI and manifest identity mismatch')
            if expected_context and expected_context != manifest.get('context'):
                raise CloseError('Alias and manifest context mismatch')
            if args.slug and args.slug != manifest.get('build', {}).get('slug'):
                raise CloseError('CLI and manifest build mismatch')
            if args.tier and args.tier != manifest.get('tier'):
                raise CloseError('Tier override must be incorporated into the reviewed manifest')
            if args.status != 'complete':
                raise CloseError('Partial/failed work must remain pending, not finalize through a complete manifest')
            data = engine.execute(root, manifest, baseline, dry_run=not args.apply)
        elif args.push_approval:
            approval = load(safe_path(root, args.push_approval))
            if not convo_id:
                raise CloseError('Push requires explicit session identity')
            journal = safe_path(root, f'N5/runtime/close/{identifier(convo_id)}/push.json')
            data = git_ops.push(root, approval, journal, dry_run=not args.apply)
        else:
            if args.apply:
                raise CloseError('Context inspection cannot finalize; prepare --manifest and --scope')
            data = context(convo_id, args.slug, expected_context, args.tier)
            data['requested_status'] = args.status
            if args.dry_run:
                data['mode'] = 'dry-run'
        print(json.dumps(data, indent=2, default=core.json_serial, ensure_ascii=False))
        return 1 if data.get('status') in {'blocked', 'partial', 'failed'} else 0
    except (CloseError, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc), 'finalization': 'not-finalized'}), file=sys.stderr)
        return 1
