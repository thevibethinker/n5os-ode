from __future__ import annotations
import json
from pathlib import Path
import pytest
from N5.lib.close import core, guards

def _build(tmp_path: Path, status: str = 'finalized') -> Path:
    build=tmp_path/'example'; (build/'deposits').mkdir(parents=True)
    (build/'meta.json').write_text(json.dumps({'status':status,'title':'Example'}))
    (build/'deposits'/'W1.1.json').write_text(json.dumps({'drop_id':'W1.1','summary':'done','artifacts':['a']}))
    (build/'deposits'/'W1.1_validation.json').write_text(json.dumps({'drop_id':'W1.1','verdict':'PASS'}))
    return build

def test_finalized_build_with_named_drop_is_valid(monkeypatch:pytest.MonkeyPatch,tmp_path:Path)->None:
    _build(tmp_path); monkeypatch.setattr(guards,'BUILDS_DIR',tmp_path)
    assert guards.validate_build_context('example')==(True,'OK')

def test_gather_build_context_reads_named_drops_and_skips_validation(monkeypatch:pytest.MonkeyPatch,tmp_path:Path)->None:
    build=_build(tmp_path); real_path=Path
    def redirected(value:str|Path='.') -> Path:
        return build if str(value)=='/home/workspace/N5/builds/example' else real_path(value)
    monkeypatch.setattr(core,'Path',redirected); context=core.gather_build_context('example')
    assert context['deposit_count']==1 and context['deposits'][0]['drop_id']=='W1.1'
    assert context['artifacts']==['a']
