#!/usr/bin/env python3
"""Deterministic thread titles: `{state} {type} {content} {Entity}: {outcome} · {YYYY-MM-DD}`.

The legend in N5/config/emoji-legend.json is the only vocabulary. The model picks
slot names, an entity and an outcome phrase; this module renders and validates.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

LEGEND_PATH = Path(__file__).resolve().parents[2] / 'config' / 'emoji-legend.json'
IMPLIED_TYPE = 'normal'
DATE_SEP = ' · '
OWNER_TZ = ZoneInfo('America/New_York')


class TitleError(ValueError):
    pass


def load_legend(path: Path = LEGEND_PATH) -> dict:
    legend = json.loads(path.read_text())
    slots = legend['slots']
    names = {key: {v['name']: emoji for emoji, v in slots[key]['emojis'].items()}
             for key in ('1_state', '2_type', '3_content')}
    return {'state': names['1_state'], 'type': names['2_type'], 'content': names['3_content'],
            'rules': legend.get('rules', {})}


def compose(state: str, type_: str, content: str, entity: str, outcome: str,
            on: str | None = None, legend: dict | None = None) -> str:
    legend = legend or load_legend()
    for slot, value in (('state', state), ('type', type_), ('content', content)):
        if value not in legend[slot]:
            raise TitleError(f'Unknown {slot} {value!r}; choose from {sorted(legend[slot])}')
    if ':' in entity:
        raise TitleError('Entity cannot contain ":"; it separates entity from outcome')
    on = on or datetime.now(OWNER_TZ).date().isoformat()
    date.fromisoformat(on)
    emojis = [legend['state'][state]]
    if type_ != IMPLIED_TYPE:
        emojis.append(legend['type'][type_])
    emojis.append(legend['content'][content])
    title = f"{' '.join(emojis)} {entity.strip()}: {outcome.strip()}{DATE_SEP}{on}"
    validate(title, legend)
    return title


def clean_entity(text: str, limit: int = 24) -> str:
    """Best-effort entity for legacy callers: drop emoji/colons, collapse spaces, cap length."""
    text = ''.join(' ' if ch == ':' else ch for ch in text
                   if unicodedata.category(ch) not in ('So', 'Sk', 'Mn', 'Cf') and ch != '\ufe0f')
    return ' '.join(text.split())[:limit].strip() or 'Thread'


def parse(title: str, legend: dict | None = None) -> dict:
    legend = legend or load_legend()
    rest = title.strip()

    def take(slot: str, optional: bool = False) -> str | None:
        nonlocal rest
        for name, emoji in sorted(legend[slot].items(), key=lambda kv: -len(kv[1])):
            if rest.startswith(emoji + ' '):
                rest = rest[len(emoji) + 1:]
                return name
        if optional:
            return None
        raise TitleError(f'Title must continue with a {slot} emoji from the legend')

    state = take('state')
    type_ = take('type', optional=True)
    if type_ == IMPLIED_TYPE:
        raise TitleError('Standalone 📌 is implied; omit it')
    type_ = type_ or IMPLIED_TYPE
    content = take('content')
    match = re.fullmatch(r'(?P<entity>[^:]+): (?P<outcome>.+)' + re.escape(DATE_SEP) + r'(?P<date>\d{4}-\d{2}-\d{2})', rest)
    if not match:
        raise TitleError('Expected "Entity: outcome · YYYY-MM-DD" after the emojis')
    return {'state': state, 'type': type_, 'content': content, **match.groupdict()}


def validate(title: str, legend: dict | None = None) -> dict:
    legend = legend or load_legend()
    rules = legend['rules']
    parts = parse(title, legend)
    entity, outcome = parts['entity'].strip(), parts['outcome'].strip()
    date.fromisoformat(parts['date'])
    if entity != parts['entity'] or outcome != parts['outcome']:
        raise TitleError('No stray whitespace around entity or outcome')
    if any(unicodedata.category(ch) == 'So' or ch == '\ufe0f' for ch in entity + outcome):
        raise TitleError('Only the three legend slots carry emoji; no project emoji in the text')
    if len(entity) > rules.get('entity_max_chars', 24):
        raise TitleError(f'Entity over {rules.get("entity_max_chars", 24)} chars; use the stable project name')
    if len(outcome) > rules.get('outcome_max_chars', 48):
        raise TitleError(f'Outcome over {rules.get("outcome_max_chars", 48)} chars')
    if parts['type'] == 'evergreen' and parts['state'] in rules.get('evergreen_forbidden_states', []):
        raise TitleError('Evergreen 🌲 threads never close; use 🚧, ⏸️, ‼️ or ❌')
    if parts['type'] == 'linked' and rules.get('linked_requires_sequence') and not re.search(r'#\d+$', entity):
        raise TitleError('Linked 🔗 titles end the entity with #N')
    banned = [w for w in rules.get('outcome_forbidden_words', []) if re.search(rf'\b{re.escape(w)}\b', outcome, re.I)]
    if banned:
        raise TitleError(f'Outcome describes the close, not the work: {banned}')
    return parts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('compose')
    c.add_argument('--state', required=True)
    c.add_argument('--type', default=IMPLIED_TYPE)
    c.add_argument('--content', required=True)
    c.add_argument('--entity', required=True)
    c.add_argument('--outcome', required=True)
    c.add_argument('--date')
    v = sub.add_parser('validate')
    v.add_argument('title')
    sub.add_parser('legend')
    args = ap.parse_args(argv)
    try:
        if args.cmd == 'compose':
            print(compose(args.state, args.type, args.content, args.entity, args.outcome, args.date))
        elif args.cmd == 'validate':
            print(json.dumps(validate(args.title), ensure_ascii=False))
        else:
            legend = load_legend()
            print(json.dumps({k: legend[k] for k in ('state', 'type', 'content')}, ensure_ascii=False, indent=2))
    except TitleError as exc:
        print(f'title error: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
