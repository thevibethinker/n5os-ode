import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import pulse_grill as grill


def setup_build(tmp_path, monkeypatch, plan, brief):
    build = tmp_path / 'build'
    (build / 'drops').mkdir(parents=True)
    (build / 'PLAN.md').write_text(plan)
    (build / 'drops' / 'D1.1.md').write_text(brief)
    monkeypatch.setattr(grill, 'PATHS', SimpleNamespace(WORKSPACE=tmp_path, build=lambda _: build))
    monkeypatch.setattr(grill, 'load_meta', lambda _: {'drops': {'D1.1': {}}})
    monkeypatch.setattr(grill, 'run_command', lambda _: 'fixture graph')
    return build


def test_long_brief_does_not_invent_partial_filename(tmp_path, monkeypatch):
    target = 'N5/existing_complete_filename.py'
    (tmp_path / 'N5').mkdir()
    (tmp_path / target).touch()
    setup_build(tmp_path, monkeypatch, '# Acceptance\n', 'x' * 3990 + '\n' + target)
    result = grill.build_context('fixture')
    assert result['mentioned_paths_missing'] == []
    assert target in result['mentioned_paths_existing']


def test_gate_checks_paths_after_eightieth(tmp_path, monkeypatch):
    (tmp_path / 'N5').mkdir()
    paths = [f'N5/a{i:03d}.py' for i in range(80)]
    for p in paths:
        (tmp_path / p).touch()
    setup_build(tmp_path, monkeypatch, '# Acceptance\n', '\n'.join(paths + ['N5/zz_missing.py']))
    assert 'N5/zz_missing.py' in grill.build_context('fixture')['mentioned_paths_missing']


def test_late_acceptance_is_not_lost(tmp_path, monkeypatch):
    setup_build(tmp_path, monkeypatch, '# Plan\n' + ('text\n' * 3000) + '\n## Acceptance\n', 'Scoped work')
    result = grill.analyze('fixture')
    assert result['recommendation'] == 'start_allowed_after_contract_checks'


def test_late_open_question_still_blocks(tmp_path, monkeypatch):
    setup_build(tmp_path, monkeypatch, '# Acceptance\n' + ('text\n' * 3000) + '\n## Open Questions\n- [ ] unresolved authorization\n', 'Scoped work')
    result = grill.analyze('fixture')
    assert any('open questions' in q['question'] for q in result['unresolved_questions'])
