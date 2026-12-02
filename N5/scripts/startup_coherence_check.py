"""Read-only startup budgets, references and duplicate-paragraph checks."""
from pathlib import Path
from difflib import SequenceMatcher
import json
import re
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]


def literal_references(text: str, root: Path) -> list[str]:
    candidates = re.findall(r'`([^`\n]+)`', text)
    candidates += re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)', text)
    paths = set()
    for candidate in candidates:
        candidate = candidate.strip()
        chip = re.fullmatch(r'''file\s+(['"])(.+)\1''', candidate)
        candidate = chip.group(2) if chip else candidate
        candidate = unquote(candidate.strip('<>')).split('#', 1)[0]
        if candidate.startswith('@'):
            candidate = candidate[1:]
        for prefix in (str(root) + '/', '/home/workspace/'):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix):]
                break
        if (not candidate or candidate.startswith(('/', '~')) or '://' in candidate
                or any(c in candidate for c in '*?{}<>$') or '..' in Path(candidate).parts):
            continue
        if not re.fullmatch(r'[\w. /-]+\.(?:md|json|jsonl|py|yaml|yml|ts|tsx|sh|toml|txt)', candidate):
            continue
        if not chip and ' ' in candidate and '/' not in candidate:
            continue
        if re.match(r'^(?:python3?|bash|cat|bun|node|rg)\s', candidate):
            continue
        paths.add(candidate.removeprefix('./'))
    return sorted(paths)


def similar_wording(texts: dict, minimum: int = 30, threshold: float = .88) -> dict:
    seen = []
    warnings = []
    total = 0
    for name, text in texts.items():
        for number, paragraph in enumerate(text.split('\n\n'), 1):
            words = re.findall(r'\w+', paragraph.lower())
            if len(words) < minimum:
                continue
            for other, index, previous in seen:
                if words == previous or min(len(words), len(previous)) / max(len(words), len(previous)) < threshold:
                    continue
                similarity = SequenceMatcher(None, previous, words, autojunk=False).ratio()
                if similarity >= threshold:
                    total += 1
                    if len(warnings) < 30:
                        warnings.append({'left': f'{other}:paragraph {index}',
                                         'right': f'{name}:paragraph {number}',
                                         'similarity': round(similarity, 3)})
            seen.append((name, number, words))
    return {'similar_wording_candidates': warnings, 'candidate_count': total,
            'limitation': 'Advisory lexical overlap only; not semantic equivalence or contradiction detection.'}


def _count(name: str, text: str, limit: int | None, counts: dict, problems: list):
    counts[name] = len(text.split())
    if limit is None:
        problems.append(f'{name}: missing reviewed word budget')
    elif counts[name] > limit:
        problems.append(f'{name}: {counts[name]} words exceeds reviewed budget {limit}')


def check_rules(root: Path, config: dict, counts: dict, problems: list, texts: dict) -> None:
    """Budget the distribution's rules (condition plus instruction) from installer/rules.json."""
    budgets = config.get('rule_word_limits')
    if budgets is None:
        return
    rules = json.loads((root / 'installer/rules.json').read_text())
    for missing in sorted(set(budgets) - set(rules)):
        problems.append(f'Budget names a rule that does not ship: {missing}')
    rule_texts = []
    for key, row in rules.items():
        name = f'rule:{key}'
        texts[name] = (row.get('condition') or '') + '\n\n' + row['instruction']
        rule_texts.append(texts[name])
        _count(name, texts[name], budgets.get(key), counts, problems)
    _count('rules:total', ' '.join(rule_texts), config.get('rule_total_word_limit'), counts, problems)
    if len(rules) > config.get('rule_count_limit', len(rules)):
        problems.append(f'Rule count {len(rules)} exceeds reviewed budget {config["rule_count_limit"]}')


def check(root: Path = ROOT) -> dict:
    config = json.loads((root / 'N5/config/startup_budgets.json').read_text())
    problems = []
    counts = {}
    paragraphs = {}
    texts = {}
    contextual_references = []
    required_pointers = config.get('required_pointers', {})
    for name, limit in config['word_limits'].items():
        path = root / name
        if not path.is_file():
            problems.append(f'Missing startup file: {name}')
            continue
        text = path.read_text()
        texts[name] = text
        for pointer in required_pointers.get(name, []):
            if pointer not in text:
                problems.append(f'{name}: missing required routing pointer {pointer}')
        _count(name, text, limit, counts, problems)
        for target in literal_references(text, root):
            context = config.get('reference_context', {}).get(name, {}).get(target)
            if context:
                contextual_references.append({'source': name, 'reference': target, **context})
                if context.get('kind') == 'template' and context.get('reason'):
                    continue
                target = context['target']
            if not (root / target).is_file():
                problems.append(f'{name}: missing reference {target}')
        for paragraph in text.split('\n\n'):
            normalized = ' '.join(paragraph.split())
            if len(normalized.split()) >= 40:
                if normalized in paragraphs:
                    problems.append(f'Duplicate long paragraph: {paragraphs[normalized]} and {name}')
                paragraphs[normalized] = name
    if 'persona_word_limits' in config:
        registry = json.loads((root / 'N5/personas/registry.json').read_text())
        bodies = []
        for row in registry:
            path = root / 'N5/personas' / row['file']
            if not path.is_file():
                problems.append(f"Missing persona file: {row['file']}")
                continue
            raw = path.read_text()
            header, boundary, body = raw.partition('\n---\n')
            if not (header.startswith('---\n') and boundary and body.strip()):
                problems.append(f"Invalid persona frontmatter: {row['file']}")
                continue
            bodies.append(body)
            name = f"persona:{row['slug']}"
            texts[name] = body
            _count(name, body, config['persona_word_limits'].get(row['slug']), counts, problems)
        _count('personas:total', ' '.join(bodies), config.get('persona_total_word_limit'), counts, problems)
    check_rules(root, config, counts, problems, texts)
    return {'passed': not problems, 'word_counts': counts, 'problems': problems,
            'contextual_references': contextual_references, 'advisory': similar_wording(texts)}


if __name__ == '__main__':
    report = check()
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report['passed'] else 1)
