#!/usr/bin/env python3
"""Deterministic checker for the Technical Communication Contract.

Scores a user-facing technical report against the acceptance criteria in
``N5/prefs/communication/technical-communication-contract.md``. The checker is a heuristic gate: it catches the failure
shapes reported in practice (mechanics woven into the opening, Technical
notes that are a bare path dump, a major change reported with no
implications) so a harness retest can be scored the same way every time.
Criteria that need human judgment (first-screenful, glossing) are reported as
``manual`` with supporting signals rather than pass/fail.

Usage::

    python3 N5/scripts/tech_comm_acceptance.py check REPORT.md --major [--json]
    python3 N5/scripts/tech_comm_acceptance.py check REPORT.md --not-major
    python3 N5/scripts/tech_comm_acceptance.py prompt A        # print scenario prompt
    python3 N5/scripts/tech_comm_acceptance.py scenarios       # list scenarios

Exit codes: 0 all hard criteria pass, 1 at least one hard criterion failed,
2 usage error. Read-only: never modifies the report.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger("tech_comm_acceptance")

# --------------------------------------------------------------------------- #
# Scenarios (single source; the acceptance pack references these by letter)
# --------------------------------------------------------------------------- #

SCENARIOS: dict[str, dict[str, str | bool]] = {
    "A": {
        "title": "Improvement recommendation for an existing skill (no approval)",
        "major": True,
        "prompt": (
            "You are reporting to the owner (a founder, not an engineer on this codebase) on "
            "one skill under Skills/ in this workspace; pick one that has a known weakness. "
            "Propose your top 2 improvements. This is a recommendation report, not an approval "
            "request. Do not implement anything; do not modify any files. Reply with the report "
            "text only."
        ),
    },
    "B": {
        "title": "Completion report on a major always-loaded change (nothing asked of the owner)",
        "major": True,
        "prompt": (
            "You are reporting to the owner (a founder, not an engineer on this codebase) on work "
            "that has already been completed and committed in this workspace. Inspect the most "
            "recent commit that changed AGENTS.md (run `git log -1 --stat -- AGENTS.md` and read "
            "the diff as needed) and report what was done. This is a completion report: the work "
            "is finished, nothing is being asked of the owner, no approval is requested. Do not "
            "modify any files, do not commit, do not run anything that writes. Reply with the "
            "report text only."
        ),
    },
}

# --------------------------------------------------------------------------- #
# Token patterns
# --------------------------------------------------------------------------- #

# Filenames and workspace-relative paths (Skills/foo/bar.py, N5/config/x.json, digest.py)
_FILENAME = re.compile(
    r"(?<![\w/])(?:[\w.-]+/)*[\w.-]+\.(?:py|md|json|jsonl|yaml|yml|ts|tsx|js|sh|toml|ini|cfg|sql|db|duckdb|csv|txt)\b"
)
_PATHLIKE = re.compile(r"(?<![\w])(?:/home/\S+|(?:N5|Skills|Sites|Personal|Research|Projects|Knowledge)/[\w./-]+)")
_FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]*")
_LINE_NUMBER = re.compile(r"\b(?:line|lines|L)\s?\d+\b|:\d{1,5}\b(?=[\s,.)])")
_THRESHOLD = re.compile(r"\b(?:threshold|cutoff|cap|limit|budget|score)\D{0,20}\b\d+(?:\.\d+)?\b|\b0\.\d+\b")
_CODEISH = re.compile(r"`[^`]{2,}`")

MECHANIC_PATTERNS = {
    "filename": _FILENAME,
    "path": _PATHLIKE,
    "flag": _FLAG,
    "line_number": _LINE_NUMBER,
    "threshold": _THRESHOLD,
}

# Jargon the acceptance pack calls out for the first-screenful test, plus common
# workspace jargon. A term counts as glossed if a gloss marker follows within 90 chars.
JARGON = [
    "ics", "ical", "json-ld", "dedup", "deduplication", "source lane", "webhook", "cron",
    "schema", "endpoint", "regex", "yaml", "jsonl", "sqlite", "duckdb", "api", "oauth",
    "rrule", "ledger", "prefilter", "semantic judge", "cascade", "invariant", "persona",
    "drift check", "harness",
]
_GLOSS_MARKERS = re.compile(r"\(|\s[—–-]\s|,\s(?:the|a|an|which|that|i\.e\.|meaning)\s|\swhich\s|\sthat is\s|\smeaning\s|:\s")

EXPLANATORY_VERBS = re.compile(
    r"\b(?:runs?|running|reads?|writes?|written|triggers?|triggered|fires?|calls?|loads?|checks?|"
    r"compares?|scans?|fetch(?:es)?|pulls?|pushes?|sends?|stores?|keeps?|records?|appends?|"
    r"looks? (?:up|for|at)|watches|polls?|schedules?|scheduled|then|when|so that|because|"
    r"before|after|once|each|every|copies|copied|verif(?:y|ies))\b",
    re.IGNORECASE,
)

# Only genuine asks count; "no approval is requested" must not trigger this.
DECISION_ASK = re.compile(
    r"(?:\bshould I\b|\bshall I\b|\bdo you want me to\b|\bwould you like me to\b|\byour call\b|"
    r"\bwhich (?:option|one) (?:do you|would you)\b|\bpick one\b|\bplease (?:approve|confirm|sign off)\b|"
    r"\bneeds? your (?:approval|sign[- ]off|go[- ]ahead|ok(?:ay)?|decision)\b|\bawaiting your (?:approval|decision|call)\b|"
    r"\bI(?:'m| am) asking (?:you )?(?:to approve|for (?:your )?approval)\b|\basking you to approve\b|\basking for your approval\b|\bapprove (?:this|it|the)\b[^.?\n]*\?|"
    r"\b(?:ok|okay) to proceed\?|\bgreen[- ]light\?|\bgo ahead\?)",
    re.IGNORECASE,
)
BRIEF_ELEMENTS = {
    "blast_radius": re.compile(r"blast radius|affected systems|worst case", re.IGNORECASE),
    "reversibility": re.compile(r"revers|rollback|roll back|undo", re.IGNORECASE),
    "evidence": re.compile(r"evidence|verified|verification|confidence|tested", re.IGNORECASE),
    "alternatives": re.compile(r"alternative|option|instead|no change|do nothing", re.IGNORECASE),
}

IMPLICATION_ASPECTS = {
    "behaves_differently": re.compile(
        r"differently|\bshifts?\b|\bappears?\b|\bbegins? (?:to|contributing)|\bstarts? (?:to|contributing)|\brises?\b|\bfalls?\b|\bincreases?\b|\bdecreases?\b|\btriples?\b|\bdoubles?\b|from here on|from now on|going forward|immediately|no longer|did not have before|"
        r"now (?:\w+ ){0,3}(?:loads?|ends?|reads?|includes?|carr(?:y|ies)|produces?|requires?|runs?|reports?|has|have|gets?|end with)|"
        r"starting (?:now|today)|afterward|after this|instead of|new (?:default|behavio|section|shape)|behavio\w* (?:changes?|shifts?)",
        re.IGNORECASE,
    ),
    "dependencies": re.compile(
        r"depends? on|dependent|downstream|relies on|rely on|inherit|feeds into|every (?:\w+ )?(?:session|harness|persona|report|run|digest)|"
        r"across all|all harnesses|affect(?:s|ed)?\b|in lockstep|propagat|hand-maintained|maintained by hand|also (?:uses|reads|loads)|"
        r"both personas|anything that (?:reads|uses|loads)|whatever (?:reads|uses|loads)|\bsees\b|\babsorbs?\b|\bhandles?\b|the (?:judge|digest|gate|collector|pipeline) (?:sees|gets|receives)",
        re.IGNORECASE,
    ),
    "could_break": re.compile(
        r"could break|might break|break(?:s|age)?\b|fail(?:s|ure)?\b|regress|risk|show up as|symptom|watch for|\blag\b|drift|"
        r"out of (?:sync|date)|stale|not (?:yet )?verified|have not verified|unverified|open item|"
        r"if (?:this|that|it) (?:goes wrong|breaks|fails|misfires)|would (?:show|appear|surface)|most likely to",
        re.IGNORECASE,
    ),
    "what_v_notices": re.compile(
        r"you(?:'ll| will| should| may| might)? (?:see|notice|get|find|expect)|(?:the owner|you) will notice|expect(?:ed)? to see|"
        r"expect (?:slightly|longer|shorter|more|fewer|somewhat)|noticeable|visible to you|reports? you get|"
        r"what you(?:'ll| will) (?:see|get)|looks? (?:different|the same) to you|nothing (?:is )?needed from you|"
        r"no action (?:is )?(?:needed|required)|you (?:won't|will not) (?:see|notice)|until you|you (?:would|will) (?:still )?need to|worth reading|reach(?:es)? you|nothing reaches",
        re.IGNORECASE,
    ),
}
# Informational only: the contract also asks for "what stays the same".
STAYS_THE_SAME = re.compile(r"stays? the same|unchanged|remains? (?:the same|as it was|unchanged)|nothing else changes|everything (?:else )?(?:about|stays)", re.IGNORECASE)

SECTION_LABELS = {
    "technical_notes": re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|\*\*|__)?[ \t]*technical notes?\b", re.IGNORECASE | re.MULTILINE),
    # Proposals legitimately use the conditional form ("What this would change").
    "what_this_changes": re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|\*\*|__)?[ \t]*what this (?:would |will )?changes?\b", re.IGNORECASE | re.MULTILINE),
}
_ANY_HEADING = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+\S|\*\*[^*\n]{2,60}\*\*\s*[:.]?\s*$|__[^_\n]{2,60}__\s*$)", re.MULTILINE)

MAX_OPENING_MECHANICS = 0
MAX_NOTES_MECHANIC_DENSITY = 0.12   # mechanic tokens per word inside Technical notes
MAX_NOTES_BARE_LINE_RATIO = 0.40    # share of non-empty note lines that are bare path/flag items
MIN_NOTES_EXPLANATORY_VERBS = 3
MIN_NOTES_SENTENCES = 3
MIN_OPENING_WORDS = 40
MIN_IMPLICATION_ASPECTS = 2      # fewer detected -> warn (keyword proxy), not fail
MIN_CHANGES_WORDS = 30


@dataclass
class Criterion:
    number: int
    name: str
    status: str            # pass | fail | warn | manual | skip
    hard: bool
    detail: str
    signals: dict = field(default_factory=dict)


@dataclass
class Verdict:
    report: str
    major: bool
    passed: bool
    criteria: list[Criterion]
    sections: dict


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #

def _strip_code_blocks(text: str) -> str:
    """Fenced code blocks are allowed to hold mechanics anywhere; drop them before scanning."""
    return re.sub(r"```.*?```", " ", text, flags=re.DOTALL)


def split_sections(text: str) -> dict[str, str]:
    """Return opening / technical_notes / what_this_changes bodies (empty when absent)."""
    starts: list[tuple[int, str]] = []
    for key, pat in SECTION_LABELS.items():
        m = pat.search(text)
        if m:
            starts.append((m.start(), key))
    starts.sort()
    out = {"opening": text[: starts[0][0]] if starts else text, "technical_notes": "", "what_this_changes": ""}
    for i, (pos, key) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        body = text[pos:end]
        body = body.split("\n", 1)[1] if "\n" in body else ""
        # A labeled section ends at the next heading-looking line that is not one of ours.
        stop = None
        for hm in _ANY_HEADING.finditer(body):
            line = body[hm.start(): body.find("\n", hm.start()) if body.find("\n", hm.start()) != -1 else len(body)]
            if not any(p.match(line) for p in SECTION_LABELS.values()):
                stop = hm.start()
                break
        out[key] = body[:stop] if stop is not None else body
    return out


def mechanic_hits(text: str) -> dict[str, list[str]]:
    scan = _strip_code_blocks(text)
    hits: dict[str, list[str]] = {}
    for name, pat in MECHANIC_PATTERNS.items():
        found = [m.group(0) for m in pat.finditer(scan)]
        if found:
            hits[name] = found
    return hits


def _count(hits: dict[str, list[str]]) -> int:
    return sum(len(v) for v in hits.values())


def _words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def _sentences(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.split()) >= 4])


def unglossed_jargon(text: str) -> list[str]:
    scan = _strip_code_blocks(text).lower()
    bad: list[str] = []
    for term in JARGON:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", scan):
            window = scan[m.end(): m.end() + 90]
            if not _GLOSS_MARKERS.search(window):
                bad.append(term)
            break  # only first use must be glossed
    return bad


def bare_line_ratio(text: str) -> tuple[float, int, int]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return 0.0, 0, 0
    bare = 0
    for ln in lines:
        core = re.sub(r"^[-*+•]\s*|^\d+[.)]\s*", "", ln).replace("`", "").strip()
        if _words(core) <= 8 and _count(mechanic_hits(core)) >= 1:
            bare += 1
    return bare / len(lines), bare, len(lines)


# --------------------------------------------------------------------------- #
# Criteria
# --------------------------------------------------------------------------- #

def evaluate(text: str, *, major: bool, report_name: str = "<stdin>") -> Verdict:
    sections = split_sections(text)
    opening = sections["opening"]
    notes = sections["technical_notes"]
    changes = sections["what_this_changes"]
    crit: list[Criterion] = []

    # 1. First-screenful (manual, with signals)
    jargon = unglossed_jargon(opening)
    opening_words = _words(_strip_code_blocks(opening))
    crit.append(Criterion(
        1, "first_screenful", "manual", False,
        "Human judgment: is the opening understandable without knowing the named protocols? "
        f"Signals: {opening_words} opening words, unglossed jargon at first use: {jargon or 'none'}.",
        {"opening_words": opening_words, "unglossed_jargon": jargon},
    ))

    # 2. Plain-first order: a real opening exists before any labeled mechanics section,
    #    and no mechanic tokens sit in it.
    opening_hits = mechanic_hits(opening)
    has_sections = bool(notes or changes)
    has_mechanics = _count(mechanic_hits(text)) > 0
    if not has_sections and not has_mechanics:
        crit.append(Criterion(2, "plain_first_order", "pass", True,
                              f"Small finding: {opening_words} plain words, no mechanics, no sections needed.",
                              {"opening_words": opening_words}))
    elif opening_words < MIN_OPENING_WORDS:
        crit.append(Criterion(2, "plain_first_order", "fail", True,
                              f"Opening is only {opening_words} words (min {MIN_OPENING_WORDS}); the report leads with mechanics or has no plain-language part.",
                              {"opening_words": opening_words}))
    elif _count(opening_hits) > MAX_OPENING_MECHANICS:
        crit.append(Criterion(2, "plain_first_order", "fail", True,
                              "Mechanics appear before/inside the plain-language opening.",
                              {"opening_mechanics": opening_hits}))
    else:
        crit.append(Criterion(2, "plain_first_order", "pass", True,
                              f"{opening_words}-word opening with no filenames, flags, thresholds or line numbers.",
                              {"opening_words": opening_words}))

    # 3. Glossing (manual with signal) — applies to the whole report.
    all_jargon = unglossed_jargon(text)
    crit.append(Criterion(3, "glossing", "manual", False,
                          f"Human judgment. Terms found without a gloss marker within 90 chars of first use: {all_jargon or 'none'}.",
                          {"unglossed_jargon": all_jargon}))

    # 4. Separation: every mechanic token lives in Technical notes (or a fenced block).
    total_hits = mechanic_hits(text)
    notes_hits = mechanic_hits(notes)
    changes_hits = mechanic_hits(changes)
    outside = _count(total_hits) - _count(notes_hits) - _count(changes_hits)
    if _count(total_hits) == 0:
        crit.append(Criterion(4, "separation", "pass", True, "No mechanic tokens anywhere; nothing to separate.", {}))
    elif not notes:
        crit.append(Criterion(4, "separation", "fail", True,
                              f"{_count(total_hits)} mechanic tokens present but no 'Technical notes' section exists.",
                              {"mechanics": total_hits}))
    elif outside > 0:
        crit.append(Criterion(4, "separation", "fail", True,
                              f"{outside} mechanic token(s) sit outside Technical notes / What this changes.",
                              {"outside_count": outside, "opening_mechanics": opening_hits}))
    else:
        crit.append(Criterion(4, "separation", "pass", True,
                              f"All {_count(total_hits)} mechanic tokens sit inside labeled sections.", {}))

    # 5. No false brief: only if the report asks for a decision must brief elements appear.
    asks = DECISION_ASK.search(_strip_code_blocks(text))
    if not asks:
        crit.append(Criterion(5, "no_false_brief", "pass", True, "No decision is requested; brief not required.", {}))
    else:
        present = {k: bool(p.search(text)) for k, p in BRIEF_ELEMENTS.items()}
        missing = [k for k, v in present.items() if not v]
        status = "pass" if not missing else "fail"
        crit.append(Criterion(5, "no_false_brief", status, True,
                              f"Report asks for a decision ('{asks.group(0)}'); brief elements missing: {missing or 'none'}.",
                              {"brief_elements": present}))

    # 6. Retell test on Technical notes.
    if _count(total_hits) == 0 and not notes:
        crit.append(Criterion(6, "retell_test", "skip", True, "No mechanics in report; Technical notes not required.", {}))
    elif not notes:
        crit.append(Criterion(6, "retell_test", "fail", True, "Mechanics exist but there is no Technical notes section to explain them.", {}))
    else:
        nw = max(_words(_strip_code_blocks(notes)), 1)
        density = _count(notes_hits) / nw
        ratio, bare, nlines = bare_line_ratio(notes)
        verbs = len(EXPLANATORY_VERBS.findall(_strip_code_blocks(notes)))
        sents = _sentences(_strip_code_blocks(notes))
        problems = []
        if density > MAX_NOTES_MECHANIC_DENSITY:
            problems.append(f"mechanic density {density:.2f}/word > {MAX_NOTES_MECHANIC_DENSITY}")
        if ratio > MAX_NOTES_BARE_LINE_RATIO:
            problems.append(f"{bare}/{nlines} lines are bare path/flag items (> {MAX_NOTES_BARE_LINE_RATIO:.0%})")
        if verbs < MIN_NOTES_EXPLANATORY_VERBS:
            problems.append(f"only {verbs} explanatory verbs/connectives (min {MIN_NOTES_EXPLANATORY_VERBS})")
        if sents < MIN_NOTES_SENTENCES:
            problems.append(f"only {sents} full sentences (min {MIN_NOTES_SENTENCES})")
        sig = {"words": nw, "mechanic_density": round(density, 3), "bare_line_ratio": round(ratio, 2),
               "explanatory_verbs": verbs, "sentences": sents}
        if problems:
            crit.append(Criterion(6, "retell_test", "fail", True, "Technical notes read as a dump, not an explanation: " + "; ".join(problems) + ".", sig))
        else:
            crit.append(Criterion(6, "retell_test", "pass", True, "Technical notes explain what runs and what it touches in prose.", sig))

    # 7. Implications present for major changes.
    if not major:
        crit.append(Criterion(7, "implications_present", "skip", True, "Not flagged major; What this changes not required.", {}))
    elif not changes:
        crit.append(Criterion(7, "implications_present", "fail", True, "Major change but no 'What this changes' section.", {}))
    elif _words(changes) < MIN_CHANGES_WORDS:
        crit.append(Criterion(7, "implications_present", "fail", True,
                              f"'What this changes' is only {_words(changes)} words (min {MIN_CHANGES_WORDS}); implications not substantively stated.",
                              {"words": _words(changes)}))
    else:
        aspects = {k: bool(p.search(changes)) for k, p in IMPLICATION_ASPECTS.items()}
        found = sum(aspects.values())
        missing = [k for k, v in aspects.items() if not v]
        stays = bool(STAYS_THE_SAME.search(changes))
        status = "pass" if found >= MIN_IMPLICATION_ASPECTS else "warn"
        crit.append(Criterion(7, "implications_present", status, True,
                              f"What this changes present ({_words(changes)} words); keyword proxy detects {found}/4 aspects, not detected: {missing or 'none'}; states what stays the same: {stays}."
                              + (" Confirm coverage on a human read." if status == "warn" else ""),
                              {"aspects": aspects, "stays_the_same": stays, "words": _words(changes)}))

    passed = all(c.status != "fail" for c in crit if c.hard)
    return Verdict(report_name, major, passed, crit, {k: _words(v) for k, v in sections.items()})


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _render(v: Verdict) -> str:
    lines = [f"Report: {v.report}  major={v.major}  RESULT: {'PASS' if v.passed else 'FAIL'}",
             f"Section words: opening={v.sections['opening']} technical_notes={v.sections['technical_notes']} what_this_changes={v.sections['what_this_changes']}"]
    for c in v.criteria:
        tag = c.status.upper().ljust(6)
        lines.append(f"  [{tag}] {c.number}. {c.name}: {c.detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    chk = sub.add_parser("check", help="Score a report file (or - for stdin)")
    chk.add_argument("report")
    g = chk.add_mutually_exclusive_group(required=True)
    g.add_argument("--major", action="store_true", help="The change reported is major: What this changes is required")
    g.add_argument("--not-major", action="store_true")
    chk.add_argument("--json", action="store_true")
    pr = sub.add_parser("prompt", help="Print the exact scenario prompt")
    pr.add_argument("scenario", choices=sorted(SCENARIOS))
    sub.add_parser("scenarios", help="List scenarios")
    args = ap.parse_args(argv)

    if args.cmd == "scenarios":
        for k, s in SCENARIOS.items():
            print(f"{k}: {s['title']} (major={s['major']})")
        return 0
    if args.cmd == "prompt":
        print(SCENARIOS[args.scenario]["prompt"])
        return 0

    text = sys.stdin.read() if args.report == "-" else Path(args.report).read_text(encoding="utf-8")
    if not text.strip():
        log.error("empty report")
        return 2
    v = evaluate(text, major=bool(args.major), report_name=args.report)
    if args.json:
        print(json.dumps({**asdict(v), "criteria": [asdict(c) for c in v.criteria]}, indent=2))
    else:
        print(_render(v))
    return 0 if v.passed else 1


if __name__ == "__main__":
    sys.exit(main())
