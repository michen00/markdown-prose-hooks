"""Hold the parity measurement to its own prettier pin.

The parity notebook and prettier-parity.yml measure the prettier that
docs/notebooks/prettier-parity/package.json pins. Sharing the Prettier hook's
pin instead, which formats only JSON and YAML, would let a pre-commit.ci bump
merge unattended and turn the check red on every pull request.
"""

import json
import re
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[1]
_PARITY = _REPO / 'docs/notebooks/prettier-parity'
_PIN_PATH = 'docs/notebooks/prettier-parity/package.json'
_HOLD_LABEL = 'do not auto-merge'


def _uncommented(text: str) -> str:
    """Return ``text`` without its whole-line comments."""
    return '\n'.join(
        line for line in text.splitlines() if not line.lstrip().startswith('#')
    )


def test_the_pin_is_one_exact_version() -> None:
    """A range would let npm resolve a newer prettier than the page names."""
    manifest = json.loads((_REPO / _PIN_PATH).read_text(encoding='utf-8'))
    assert re.fullmatch(r'\d+\.\d+\.\d+', manifest['devDependencies']['prettier'])


def test_the_notebook_and_the_check_read_that_pin() -> None:
    """Neither reads the Prettier hook's pin in .pre-commit-config.yaml."""
    workflow = _uncommented(
        (_REPO / '.github/workflows/prettier-parity.yml').read_text(encoding='utf-8')
    )
    notebook = json.loads(
        (_PARITY / 'prettier-parity.ipynb').read_text(encoding='utf-8')
    )
    code = '\n'.join(
        ''.join(cell['source'])
        for cell in notebook['cells']
        if cell['cell_type'] == 'code'
    )
    for reader in (workflow, code):
        assert _PIN_PATH in reader
        assert '.pre-commit-config.yaml' not in reader


def test_a_pin_bump_waits_for_a_person() -> None:
    """Dependabot labels the bump, and bot-automerge.yml arms no PR with that label.

    The bump needs the notebook re-executed on its branch before it merges.
    """
    config = yaml.safe_load(
        (_REPO / '.github/dependabot.yml').read_text(encoding='utf-8')
    )
    [entry] = [
        update
        for update in config['updates']
        if update['package-ecosystem'] == 'npm'
        and update['directory'] == '/docs/notebooks/prettier-parity'
    ]
    assert _HOLD_LABEL in entry['labels']
    assert entry['versioning-strategy'] == 'increase'
    automerge = _uncommented(
        (_REPO / '.github/workflows/bot-automerge.yml').read_text(encoding='utf-8')
    )
    assert (
        f"!contains(github.event.pull_request.labels.*.name, '{_HOLD_LABEL}')"
        in automerge
    )
