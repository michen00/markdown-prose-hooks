"""Contract tests for the write-capable PR catch-up workflow.

pr-catchup.yml calls the published michen00/pr-catchup action, which merges main
into every open, same-repository, conflict-free pull request that has fallen behind
and approves the runs its own merges cause. The action's behavior is tested in its
own repository. These tests read the properties of the calling workflow that a later
edit could remove without anything else going red.
"""

import re
from pathlib import Path

from checks._common import check_subject

_WORKFLOW = (
    Path(__file__).resolve().parents[1] / '.github/workflows/pr-catchup.yml'
).read_text(encoding='utf-8')


def _strip_comments(text: str) -> str:
    """Return only the YAML directives, dropping whole-line comments."""
    return '\n'.join(
        line for line in text.splitlines() if not line.lstrip().startswith('#')
    )


_DIRECTIVES = _strip_comments(_WORKFLOW)


def _header_prose() -> str:
    """Return the header comment as one whitespace-normalized line.

    Asserting on the raw text would let a claim slip back in simply by rewrapping
    it across two comment lines, so flatten the prose before reading it.
    """
    header = _WORKFLOW[: _WORKFLOW.index('\non:\n')]
    comments = [
        line.lstrip().lstrip('#').strip()
        for line in header.splitlines()
        if line.lstrip().startswith('#')
    ]
    return ' '.join(' '.join(comments).split())


def _extract_step(name: str) -> str:
    """Return the directives of one named workflow step, whole-line comments dropped."""
    start = _WORKFLOW.index(f'      - name: {name}\n')
    end = _WORKFLOW.find('\n      - name:', start + 1)
    block = _WORKFLOW[start:] if end == -1 else _WORKFLOW[start:end]
    return _strip_comments(block)


def _job_permissions() -> dict[str, str]:
    """Return the catch-up job's permissions map."""
    lines = _DIRECTIVES.splitlines()
    start = lines.index('    permissions:') + 1
    scopes: dict[str, str] = {}
    for line in lines[start:]:
        if not line.startswith('      '):
            break
        scope, _, access = line.strip().partition(':')
        scopes[scope] = access.strip()
    return scopes


def test_the_published_action_does_the_catchup_pinned_to_a_commit() -> None:
    """The catch-up is the Marketplace action, pinned to a full commit SHA.

    A tag can be moved to different code and a SHA cannot, and the action runs with
    a token that can write contents and approve runs.
    """
    step = _extract_step('Update behind PR branches')
    assert re.search(
        r'uses: michen00/pr-catchup@[0-9a-f]{40} # v\d+\.\d+\.\d+\n', step + '\n'
    )
    assert 'run:' not in _DIRECTIVES


def test_permissions_are_granted_to_the_job_alone() -> None:
    """The workflow grants nothing, and the job gets only what the action needs."""
    assert 'permissions: {}' in _DIRECTIVES
    assert _DIRECTIVES.count('permissions:') == 2
    assert _job_permissions() == {
        'actions': 'write',
        'contents': 'write',
        'pull-requests': 'read',
    }


def test_the_app_token_asks_only_for_what_the_merge_call_needs() -> None:
    """The App token makes only the merge call, so it asks for contents alone."""
    mint = _extract_step('Mint an App token, if one is configured')
    asked = [
        line.strip()
        for line in mint.splitlines()
        if line.strip().startswith('permission-')
    ]
    assert asked == ['permission-contents: write']
    assert 'continue-on-error: true' in mint
    assert 'token: ${{ steps.app-token.outputs.token }}' in _extract_step(
        'Update behind PR branches'
    )


def test_the_catchup_merge_commit_carries_a_conventional_subject() -> None:
    """The merge commit's subject passes the Conventional Commit check.

    The PR number stands in for the branch name, whose length would otherwise decide
    whether the subject fits the hard maximum.
    """
    step = _extract_step('Update behind PR branches')
    subject = re.search(r'commit-message: \|-\n\s+(.+)\n', step)
    assert subject is not None
    assert subject.group(1) == 'chore: merge {base} into #{number}'
    findings = check_subject(
        subject.group(1).replace('{base}', 'main').replace('{number}', '31')
    )
    assert findings.errors == []
    assert findings.warnings == []


def test_dependabot_may_rebase_over_a_catchup_merge() -> None:
    """The merge commit's message lets Dependabot force push over it.

    Dependabot stops rebasing a pull request once someone else pushes to it, unless
    that commit's message carries `[dependabot skip]`.
    """
    assert '[dependabot skip]' in _extract_step('Update behind PR branches')


def test_a_dispatch_is_honored_only_from_the_default_branch() -> None:
    """A manual dispatch runs the job only from the default branch.

    A dispatched run loads this file from the ref it was dispatched from, while push
    events run the default branch's file. Without this guard a contributor could push a
    branch redefining this workflow and dispatch it, running unreviewed code with
    contents, pull-requests, and actions write.
    """
    directives = ' '.join(_DIRECTIVES.split())
    assert (
        "if: >- github.event_name != 'workflow_dispatch' || github.ref == "
        "format('refs/heads/{0}', github.event.repository.default_branch)" in directives
    )


def test_a_push_to_main_and_a_manual_dispatch_start_it_and_no_timer_does() -> None:
    """A push to main and a manual dispatch start this workflow, and no schedule does.

    A daily run that usually finds nothing trains people to ignore it, so a cron that
    comes back should come with a reason.
    """
    assert 'workflow_dispatch:' in _DIRECTIVES
    assert 'push:\n    branches: [main]' in _DIRECTIVES
    assert 'schedule:' not in _DIRECTIVES
    assert 'cron:' not in _DIRECTIVES


def test_header_names_the_gap_and_the_manual_catch_up() -> None:
    """The header says which merges start no run and how to catch up after one."""
    prose = _header_prose()
    assert 'creates no workflow run' in prose
    assert 'gh workflow run pr-catchup.yml' in prose
