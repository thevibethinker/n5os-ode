#!/usr/bin/env python3
"""Pulse Code Validator — Detects stubs, TODOs, and non-functional code.

This runs as part of deposit filtering. Code with critical issues is REJECTED.

Usage:
  pulse_code_validator.py check <slug> <drop_id>
  pulse_code_validator.py scan <path>
  pulse_code_validator.py report <slug>
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Dict, Tuple
from datetime import datetime

from pulse_common import PATHS, WORKSPACE

BINARY_EXTENSIONS = {
    '.png', '.jpg', '.jpeg', '.webp', '.gif', '.ico',
    '.woff', '.woff2', '.ttf', '.otf', '.eot',
    '.mp4', '.webm', '.mp3', '.wav',
    '.pdf', '.zip', '.gz', '.tar', '.db', '.sqlite', '.duckdb',
    '.pyc', '.wasm',
    '.xlsx', '.xls', '.docx', '.pptx', '.parquet',
}
# Patterns that indicate non-functional code
# NOTE (2026-07-22): patterns must not match legitimate identifiers.
# - stub_marker is case-sensitive whole-word STUB (uppercase marker convention);
#   previously the case-insensitive substring match flagged test fixtures like
#   `zo_stub` / `memory_stub` (13 false criticals on meeting-batch-core-defect D1.1).
# - empty_pass only fires when `pass` is the sole body statement right after a
#   def/class signature; bare `pass` inside `with`/`except` blocks is valid.
CRITICAL_PATTERNS = [
    (r'^\s*\.\.\.\s*$', 'ellipsis_stub', 'Function body is just `...`'),
    (r'raise NotImplementedError', 'not_implemented', 'Raises NotImplementedError'),
    (r'TODO:\s*implement', 'todo_implement', 'TODO: implement marker'),
    (r'FIXME:\s*critical', 'fixme_critical', 'Critical FIXME'),
]

CRITICAL_PATTERNS_CASE_SENSITIVE = [
    (r'\bSTUB\b', 'stub_marker', 'STUB marker in code'),
]

# Patterns that are warnings but not blockers
WARNING_PATTERNS = [
    (r'TODO(?!:)', 'todo_generic', 'Generic TODO comment'),
    (r'HACK', 'hack_marker', 'HACK marker'),
    (r'XXX', 'xxx_marker', 'XXX marker'),
    (r'FIXME', 'fixme_generic', 'Generic FIXME'),
    (r'#.*placeholder', 'placeholder_comment', 'Placeholder comment'),
]


def scan_file(filepath: Path) -> Dict:
    """Scan a single file for issues."""
    issues = {
        'critical': [],
        'warnings': [],
        'stats': {
            'lines': 0,
            'functions': 0,
            'empty_functions': 0
        }
    }
    
    if not filepath.exists():
        return issues
    
    if filepath.suffix.lower() in BINARY_EXTENSIONS:
        return issues

    try:
        content = filepath.read_text()
        lines = content.split('\n')
        issues['stats']['lines'] = len(lines)
    except Exception as e:
        issues['critical'].append({
            'type': 'read_error',
            'message': str(e),
            'line': 0
        })
        return issues
    
    # Scan line by line
    for i, line in enumerate(lines, 1):
        # Critical patterns
        for pattern, issue_type, message in CRITICAL_PATTERNS:
            if re.search(pattern, line, re.IGNORECASE):
                issues['critical'].append({
                    'type': issue_type,
                    'message': message,
                    'line': i,
                    'content': line.strip()[:100]
                })

        for pattern, issue_type, message in CRITICAL_PATTERNS_CASE_SENSITIVE:
            if re.search(pattern, line):
                issues['critical'].append({
                    'type': issue_type,
                    'message': message,
                    'line': i,
                    'content': line.strip()[:100]
                })
        
        # Warning patterns
        for pattern, issue_type, message in WARNING_PATTERNS:
            if re.search(pattern, line, re.IGNORECASE):
                issues['warnings'].append({
                    'type': issue_type,
                    'message': message,
                    'line': i,
                    'content': line.strip()[:100]
                })
    
    # Check for empty functions (Python) — AST-based so `pass` inside
    # with/except/if bodies is never flagged; only a def whose entire body
    # is `pass`/`...` (docstring allowed) counts.
    # NOTE (2026-07-30): declaration-only defs are legitimate and skipped —
    # methods of `typing.Protocol` classes, `@abstractmethod`, `@overload`
    # (health-tech-event-radar W2.3 false positive).
    if filepath.suffix == '.py':
        import ast

        def _ref_name(expr):
            if isinstance(expr, ast.Name):
                return expr.id
            if isinstance(expr, ast.Attribute):
                return expr.attr
            if isinstance(expr, ast.Call):
                return _ref_name(expr.func)
            if isinstance(expr, ast.Subscript):
                return _ref_name(expr.value)
            return None

        def _is_declaration_only(func, parent_class):
            if parent_class is not None and any(
                _ref_name(base) == 'Protocol' for base in parent_class.bases
            ):
                return True
            return any(
                _ref_name(dec) in ('abstractmethod', 'overload')
                for dec in func.decorator_list
            )

        try:
            tree = ast.parse(content)
        except SyntaxError:
            tree = None
        if tree is not None:
            parent_class_of = {}
            for cls in ast.walk(tree):
                if isinstance(cls, ast.ClassDef):
                    for child in cls.body:
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            parent_class_of[child] = cls
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    issues['stats']['functions'] += 1
                    if _is_declaration_only(node, parent_class_of.get(node)):
                        continue
                    body = list(node.body)
                    if body and isinstance(body[0], ast.Expr) and isinstance(
                        getattr(body[0], 'value', None), ast.Constant
                    ) and isinstance(body[0].value.value, str):
                        body = body[1:]
                    is_empty = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(getattr(body[0], 'value', None), ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    if is_empty:
                        issues['stats']['empty_functions'] += 1
                        issues['critical'].append({
                            'type': 'empty_pass',
                            'message': f'Function `{node.name}` body is empty (pass/...)',
                            'line': node.lineno,
                            'content': f'def {node.name}(...)',
                        })
    
    return issues


def scan_directory(dirpath: Path, extensions: List[str] = None) -> Dict[str, Dict]:
    """Scan all files in a directory."""
    if extensions is None:
        extensions = ['.py', '.ts', '.js', '.md']
    
    results = {}
    for ext in extensions:
        for filepath in dirpath.rglob(f'*{ext}'):
            if '__pycache__' in str(filepath):
                continue
            rel_path = str(filepath.relative_to(dirpath))
            results[rel_path] = scan_file(filepath)
    
    return results


def check_drop_artifacts(slug: str, drop_id: str) -> Tuple[bool, Dict]:
    """Check artifacts created by a Drop for issues.
    
    Returns: (passed, report)
    """
    deposit_path = PATHS.BUILDS / slug / "deposits" / f"{drop_id}.json"
    if not deposit_path.exists():
        return False, {'error': 'Deposit not found'}
    
    deposit = json.loads(deposit_path.read_text())
    artifacts = deposit.get('artifacts', [])
    
    report = {
        'drop_id': drop_id,
        'build_slug': slug,
        'timestamp': datetime.utcnow().isoformat(),
        'files_checked': 0,
        'critical_count': 0,
        'warning_count': 0,
        'issues': {}
    }
    
    for artifact in artifacts:
        if isinstance(artifact, str) and artifact.startswith(("http://", "https://", "zo.space route ")):
            report.setdefault('external', []).append(artifact)
            continue
        artifact_path = Path(artifact)
        if not artifact_path.is_absolute():
            artifact_path = PATHS.WORKSPACE / artifact

        if not artifact_path.exists():
            report['critical_count'] += 1
            report['issues'][str(artifact_path)] = {
                'critical': [{'type': 'missing_artifact', 'message': 'Declared artifact does not exist', 'line': 0}],
                'warnings': [],
            }
            continue
        
        if artifact_path.exists() and artifact_path.is_file():
            issues = scan_file(artifact_path)
            report['files_checked'] += 1
            report['critical_count'] += len(issues['critical'])
            report['warning_count'] += len(issues['warnings'])
            
            if issues['critical'] or issues['warnings']:
                report['issues'][str(artifact_path)] = issues
    
    passed = report['critical_count'] == 0
    
    # Log lesson if failed
    if not passed:
        log_lesson(slug, drop_id, report)
    
    return passed, report


def log_lesson(slug: str, drop_id: str, report: Dict):
    """Validation failure logging (system-learnings purged 2026-06-10; report-only)."""
    print(f"[LESSON] Validation failure for {drop_id}: {report.get('critical_count', 0)} critical issues (not persisted)")


def generate_report(slug: str) -> Dict:
    """Generate full validation report for a build."""
    build_dir = PATHS.BUILDS / slug
    deposits_dir = build_dir / "deposits"
    
    report = {
        'build_slug': slug,
        'timestamp': datetime.utcnow().isoformat(),
        'drops': {},
        'total_critical': 0,
        'total_warnings': 0,
        'passed': True
    }
    
    for deposit_file in sorted(deposits_dir.glob("D*.json")):
        if '_filter' in deposit_file.name or '_forensics' in deposit_file.name:
            continue
        
        drop_id = deposit_file.stem
        passed, drop_report = check_drop_artifacts(slug, drop_id)
        report['drops'][drop_id] = drop_report
        report['total_critical'] += drop_report.get('critical_count', 0)
        report['total_warnings'] += drop_report.get('warning_count', 0)
        
        if not passed:
            report['passed'] = False
    
    return report


def main():
    parser = argparse.ArgumentParser(description='Pulse Code Validator')
    subparsers = parser.add_subparsers(dest='command', required=True)
    
    # check command
    check_parser = subparsers.add_parser('check', help='Check a Drop\'s artifacts')
    check_parser.add_argument('slug', help='Build slug')
    check_parser.add_argument('drop_id', help='Drop ID')
    
    # scan command
    scan_parser = subparsers.add_parser('scan', help='Scan a path for issues')
    scan_parser.add_argument('path', help='File or directory path')
    
    # report command
    report_parser = subparsers.add_parser('report', help='Generate build report')
    report_parser.add_argument('slug', help='Build slug')
    
    args = parser.parse_args()
    
    if args.command == 'check':
        passed, report = check_drop_artifacts(args.slug, args.drop_id)
        print(json.dumps(report, indent=2))
        sys.exit(0 if passed else 1)
    
    elif args.command == 'scan':
        path = Path(args.path)
        if path.is_file():
            issues = scan_file(path)
            print(json.dumps({str(path): issues}, indent=2))
            sys.exit(0 if not issues['critical'] else 1)
        else:
            results = scan_directory(path)
            total_critical = sum(r['critical'].__len__() for r in results.values())
            print(json.dumps(results, indent=2))
            sys.exit(0 if total_critical == 0 else 1)
    
    elif args.command == 'report':
        report = generate_report(args.slug)
        print(json.dumps(report, indent=2))
        sys.exit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
