"""Thread-title schema: composition, rejection of drift, and engine gate."""
from __future__ import annotations

import pytest

from N5.lib.close import title
from N5.lib.close.title import TitleError


def test_standalone_omits_pin_and_puts_date_last():
    assert title.compose('complete', 'normal', 'repair', 'Recipe Box', 'diary shipped', '2026-10-13') == \
        '✅ 🛠️ Recipe Box: diary shipped · 2026-10-13'


def test_evergreen_and_worker_render_type():
    assert title.compose('in_progress', 'evergreen', 'reflection', 'Reading Notes', 'quality pass', '2026-10-13') == \
        '🚧 🌲 🪞 Reading Notes: quality pass · 2026-10-13'
    assert title.validate('✅ 👷🏽‍♂️ 🏗️ Inbox Parser: parser drop · 2026-10-13')['type'] == 'worker'


@pytest.mark.parametrize('bad', [
    '2026-10-13 | ✅ 🛠️ 🍽️ Recipe Box closure reverified',
    'Oct 13 | ✅ 🔧 🤖 Pulse In-Worker Helper Review',
    '✅ 📌 🛠️ Recipe Box: diary shipped · 2026-10-13',
    '✅ 🛠️ 🍽️ Recipe Box: diary shipped · 2026-10-13',
    '✅ 🛠️ Recipe Box diary shipped · 2026-10-13',
    '✅ 🛠️ Recipe Box: diary shipped · Oct 13',
    '✅ 🛠️ Recipe Box: closure reverified · 2026-10-13',
    '✅ 🌲 🪞 Reading Notes: quality pass · 2026-10-13',
    '✅ 🔗 🏗️ CRM Refactor: parser moved · 2026-10-13',
    '✅ 🛠️ Inbox parser recovery and calendar sync: x · 2026-10-13',
])
def test_drift_rejected(bad):
    with pytest.raises(TitleError):
        title.validate(bad)


def test_unknown_slot_name_rejected():
    with pytest.raises(TitleError):
        title.compose('done', 'normal', 'repair', 'X', 'y', '2026-10-13')


def test_linked_needs_sequence():
    assert title.validate('🚧 🔗 🏗️ CRM Refactor #2: parser moved · 2026-10-13')['entity'] == 'CRM Refactor #2'


def test_entity_colon_rejected():
    with pytest.raises(TitleError):
        title.compose('complete', 'normal', 'build', 'Pulse: build', 'workers shipped', '2026-10-13')


@pytest.mark.parametrize('project,force_type,expected', [
    ('Recipe Box 🍽️', None, '✅ 🏗️ Recipe Box: needs title · 2026-10-13'),
    ('Pulse: build', None, '✅ 🏗️ Pulse build: needs title · 2026-10-13'),
    ('Series', 'linked', '✅ 🏗️ Series: needs title · 2026-10-13'),
    ('Series #3', 'linked', '✅ 🔗 🏗️ Series #3: needs title · 2026-10-13'),
])
def test_legacy_generator_never_crashes(monkeypatch, project, force_type, expected):
    from N5.lib.close import emoji
    real = title.compose
    monkeypatch.setattr(title, 'compose', lambda *a, **k: real(*a[:5], on='2026-10-13'))
    assert emoji.generate_title({'project': project}, 'con_x', force_type=force_type,
                                force_state='complete', force_content='build') == expected
