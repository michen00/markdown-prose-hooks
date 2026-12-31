"""Assert the wiring of every workflow this repository serves.

`test_corpus.py` specifies the transform and `test_cli_corpus.py` specifies the
program. Neither reads `.github/workflows`, so the properties that make the
fork-safe pair safe were carried by comments and by SECURITY.md and checked by
review alone. A workflow that cannot be run from here can still have its wiring
asserted, and that is what this file does.

Two kinds of assertion live here. The repository-wide ones hold for every
workflow and are parameterized over the directory, so a workflow added later is
covered when it arrives rather than when somebody remembers. The per-workflow
contracts name one file each and pin the trigger and the permissions that
file's own header argues for.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

_WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'

# Both suffixes, so a `.yaml` added later is covered rather than silently out
# of scope. Actions reads either.
_WORKFLOW_NAMES = tuple(
    sorted(
        path.name
        for pattern in ('*.yml', '*.yaml')
        for path in _WORKFLOWS.glob(pattern)
    )
)

# Every file whose steps run in a consumer's job: the workflows, and the action
# itself, whose steps run inside whichever job calls it.
_SERVED = (
    *(_WORKFLOWS / name for name in _WORKFLOW_NAMES),
    _WORKFLOWS.parents[1] / 'action.yml',
)

# A full commit SHA, or a reference the runner resolves to one without a ref
# of its own: `./` is the checked-out workspace and `$/` is this repository at
# the commit the file was read from.
_PINNED = re.compile(r'(?:\./|\$/).*|[^/@\s]+/[^@\s]+@[0-9a-f]{40}')

# This repository by name, as an action or as a reusable workflow.
_SELF = re.compile(r'michen00/markdown-prose-hooks[/@]', re.IGNORECASE)


class _Loader(yaml.SafeLoader):
    """A loader whose booleans are YAML 1.2's, which leaves ``on:`` a string."""


# PyYAML implements YAML 1.1, which reads `on`, `yes` and their negatives as
# booleans, so under a plain `safe_load` a workflow's trigger arrives under the
# key `True` and a file written with a literal `true:` is indistinguishable
# from one written with `on:`. Actions runs only the second, so the two have to
# stay apart here or a workflow Actions never triggers passes every assertion
# below -- which is the failure this file exists to prevent rather than commit.
# Narrowing the resolver to YAML 1.2's two spellings is what keeps them apart.
_Loader.yaml_implicit_resolvers = {
    character: [
        (tag, pattern) for tag, pattern in resolvers if tag != 'tag:yaml.org,2002:bool'
    ]
    for character, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    'tag:yaml.org,2002:bool',
    re.compile('^(?:true|True|TRUE|false|False|FALSE)$'),
    list('tTfF'),
)

# The expression contexts an outside author controls. `github.event` carries a
# pull request's title, body and branch name, and `github.head_ref` is that
# branch name on its own. Interpolated into a `run:` block either is a shell
# injection, because a workflow expression is substituted before the shell
# parses the script. A matrix entry and a step output are not: this repository
# wrote both.
_UNTRUSTED = re.compile(r'github\.(event|head_ref)\b')

# `github['event']` reads the same value as `github.event`, and an expression
# may be written either way. The bracket form is rewritten to the dotted one
# before the pattern above is applied, so one pattern answers for both
# spellings rather than two of them drifting apart. Both quote characters are
# read here, unlike in the literal below: naming an access Actions would
# reject costs a workflow nobody can run, and missing one costs the check.
_BRACKET = re.compile(r"""\[\s*(['"])(?P<name>[^'"]+)\1\s*\]""")

# A quoted string is data rather than a context read: `${{ 'github.event' }}`
# names no context, whatever the letters inside it spell. Single quotes are
# the only delimiter an expression takes, which actionlint reports as "only
# single quotes are available for string delimiter", so a double-quoted run
# of text is not a literal and emptying one could only hide an access. A
# doubled quote inside a literal needs no case of its own: it keeps the
# quote count even, so the pairs this matches tile the literal exactly.
_LITERAL = re.compile(r"'[^']*'")

# An expression runs to its closing braces, and a brace inside a literal is
# not one of them: `${{ '}' && github.event.x }}` is a single expression, and
# a pattern that stops at the first brace reads it as no expression at all and
# scans nothing. The literal alternative below is what carries a brace past
# the terminator. An unterminated literal matches nothing here, which
# actionlint rejects before this suite sees it.
_EXPRESSION = re.compile(r"\$\{\{(?:'[^']*'|[^'}]|\}(?!\}))*\}\}")


def _load(path: Path) -> dict[str, Any]:
    """Return the parsed workflow at ``path``."""
    # `yaml.load` with a loader of our own reads as the unsafe call it is not,
    # so the loader is driven directly -- which is all that function does.
    loader = _Loader(path.read_text(encoding='utf-8'))
    try:
        parsed = loader.get_single_data()
    finally:
        loader.dispose()
    assert isinstance(parsed, dict), f'{path.name} does not parse to a mapping'
    return parsed


def _context_reads(expression: str) -> str:
    """Return ``expression`` with only the contexts it reads left standing.

    Bracket access is spelled with dots first and the quoted strings emptied
    second, because a subscript is itself quoted: emptying first would take
    the `'event'` out of ``github['event']`` and the access away with it.
    """
    dotted = _BRACKET.sub(lambda match: f'.{match["name"]}', expression)
    return _LITERAL.sub("''", dotted)


def _env_values(node: object, key: str) -> Iterator[str]:
    """Yield every ``env:`` value stored under ``key`` in a parsed workflow."""
    if isinstance(node, dict):
        environment = node.get('env')
        if isinstance(environment, dict) and key in environment:
            yield str(environment[key])
        for value in node.values():
            yield from _env_values(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from _env_values(value, key)


def _run_scripts(node: object) -> Iterator[str]:
    """Yield every ``run:`` script anywhere in a parsed workflow."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == 'run' and isinstance(value, str):
                yield value
            yield from _run_scripts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _run_scripts(value)


def _uses(node: object) -> Iterator[str]:
    """Yield every ``uses:`` value anywhere in a parsed workflow or action."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == 'uses' and isinstance(value, str):
                yield value
            yield from _uses(value)
    elif isinstance(node, list):
        for value in node:
            yield from _uses(value)


def test_the_workflow_directory_is_not_empty() -> None:
    """Some workflow was found, so the parameterized tests below run at all."""
    # Without this, a moved directory leaves every test below with no cases and
    # a green result, which reads as a suite that passed.
    assert _WORKFLOW_NAMES, f'no workflows found under {_WORKFLOWS}'


@pytest.mark.parametrize('name', _WORKFLOW_NAMES)
def test_workflow_parses_as_a_mapping(name: str) -> None:
    """Every workflow file is YAML this suite can read."""
    assert _load(_WORKFLOWS / name)


@pytest.mark.parametrize('name', _WORKFLOW_NAMES)
def test_workflow_declares_a_trigger(name: str) -> None:
    """Every workflow states the ``on:`` key that Actions reads as its trigger."""
    assert _load(_WORKFLOWS / name).get('on') is not None, (
        f'{name} declares no `on:`, which is the key Actions reads; a '
        'trigger spelled `true:` parses to a boolean and is not one'
    )


@pytest.mark.parametrize('name', _WORKFLOW_NAMES)
def test_no_untrusted_expression_reaches_a_shell(name: str) -> None:
    """No expression an outside author controls is interpolated into ``run:``."""
    offenders = sorted(
        {
            expression
            for script in _run_scripts(_load(_WORKFLOWS / name))
            for expression in _EXPRESSION.findall(script)
            if _UNTRUSTED.search(_context_reads(expression))
        }
    )
    assert not offenders, (
        f'{name} interpolates {offenders} into a shell script; pass the value '
        'through `env:` and quote the variable, so the shell reads data rather '
        'than a substituted expression'
    )


@pytest.mark.parametrize('path', _SERVED, ids=lambda path: path.name)
def test_every_reference_names_a_commit(path: Path) -> None:
    """Every ``uses:`` is a full commit SHA, ``./`` or ``$/``."""
    # A repository requiring SHA pins checks every reference in the job when it
    # starts, a composite action's nested steps included, so one tag anywhere
    # fails a consumer's job before its first step.
    offenders = sorted(
        {uses for uses in _uses(_load(path)) if not _PINNED.fullmatch(uses)}
    )
    assert not offenders, (
        f'{path.name} references {offenders} by a ref that can move; pin each '
        'to a full commit SHA'
    )


@pytest.mark.parametrize('path', _SERVED, ids=lambda path: path.name)
def test_this_repository_is_reached_through_self_reference(path: Path) -> None:
    """No ``uses:`` names this repository, which ``$/`` reaches instead."""
    # A pin to this repository cannot name the commit that carries it, so a
    # workflow released with one runs an older action than its own.
    offenders = sorted({uses for uses in _uses(_load(path)) if _SELF.match(uses)})
    assert not offenders, (
        f'{path.name} references this repository as {offenders}; use `$/`, '
        'which resolves to the commit the file was read from'
    )


@dataclass(frozen=True)
class Job:
    """One job's share of a contract."""

    name: str
    permissions: dict[str, str] | None
    checks_out: bool


@dataclass(frozen=True)
class Contract:
    """The wiring one workflow promises, asserted rather than commented."""

    filename: str
    trigger: str
    workflow_permissions: dict[str, str] | None
    jobs: tuple[Job, ...]

    def __str__(self) -> str:
        """Return the filename, used as the parametrize id."""
        return self.filename


# Every entry is a `workflow_call`-only reusable workflow, which is the shape
# `test_contract_trigger` asserts. `freeze-pr-links.yml` is a directly
# triggered repository automation declaring two triggers, so it stays outside
# this table and is covered by the whole-directory tests above.
_CONTRACTS = (
    # The read-only half. It runs with what a fork gets anyway, and it does
    # check out the head, because a patch is only useful if it applies to the
    # branch the contributor has.
    Contract(
        filename='unwrap-propose.yml',
        trigger='workflow_call',
        workflow_permissions={'contents': 'read'},
        jobs=(Job('propose', {'contents': 'read'}, checks_out=True),),
    ),
    # The writable half, and the reason this table exists. SECURITY.md promises
    # a consumer that it checks nothing out, which is the property
    # `pull_request_target` gives up, and `checks_out=False` is that promise
    # made checkable.
    Contract(
        filename='unwrap-comment.yml',
        trigger='workflow_call',
        workflow_permissions={},
        jobs=(
            Job(
                'comment',
                {'actions': 'read', 'pull-requests': 'write'},
                checks_out=False,
            ),
        ),
    ),
    # The reporting half of the body surface. It reads the body out of the
    # event payload, so it checks nothing out. `transform` runs the action and
    # holds nothing; an empty set narrows any grant, so it is no precondition.
    # `None` at workflow scope and on `report` is the absence that passes the
    # caller's grant through to the job that posts: an empty set at workflow
    # scope would leave the comment step unable to post, and a scope on that
    # job would be a precondition a check-only caller cannot meet.
    Contract(
        filename='unwrap-pr-body-check.yml',
        trigger='workflow_call',
        workflow_permissions=None,
        jobs=(
            Job('transform', {}, checks_out=False),
            Job('report', None, checks_out=False),
        ),
    ),
    # The editing half. It reads the body out of the same payload, so it
    # checks nothing out either. `transform` runs the action and holds nothing,
    # and `edit` names the one scope it needs rather than passing the caller's
    # grant through: there is a single mode here and it cannot run without
    # `pull-requests: write`, so a caller granting less should be refused
    # rather than served a run that edits nothing.
    Contract(
        filename='unwrap-pr-body.yml',
        trigger='workflow_call',
        workflow_permissions={},
        jobs=(
            Job('transform', {}, checks_out=False),
            Job('edit', {'pull-requests': 'write'}, checks_out=False),
        ),
    ),
)

# The two halves of the body surface, which have to agree about the report
# comment: the editing half deletes what the reporting half posted, and finds
# it by this marker alone.
_BODY_WORKFLOWS = 'unwrap-pr-body-check.yml', 'unwrap-pr-body.yml'

# The registry tier, which is the one workflow that runs this repository's own
# harness against a corpus taken from somewhere else.
_SMOKE = 'smoke.yml'

# A read of another job's result or outputs, in either spelling once
# `_context_reads` has rewritten the bracket one.
_JOB_OUTPUT = re.compile(r'\bneeds\.')


def _may_write(document: Mapping[str, Any], job: Mapping[str, Any]) -> bool:
    """Return whether ``job`` can hold a write scope when it runs."""
    # A job declaring nothing takes the workflow's set, and a workflow
    # declaring nothing takes whatever the caller granted. This file cannot
    # see that grant, so it is read as one that can write.
    permissions = job.get('permissions', document.get('permissions'))
    if permissions is None:
        return True
    if isinstance(permissions, str):
        return permissions == 'write-all'
    return 'write' in permissions.values()


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_trigger(contract: Contract) -> None:
    """Each contracted workflow declares exactly the trigger it was written for."""
    trigger = _load(_WORKFLOWS / contract.filename).get('on')
    assert isinstance(trigger, dict), f'{contract.filename} lists its triggers'
    assert list(trigger) == [contract.trigger]


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_jobs(contract: Contract) -> None:
    """Each contracted workflow runs the jobs its contract describes, in order."""
    # The tests below check the jobs this table names. A job it does not name
    # would carry its own permissions and its own steps past all of them, so
    # the set is pinned here rather than left to whoever reads the file next.
    document = _load(_WORKFLOWS / contract.filename)
    assert list(document['jobs']) == [job.name for job in contract.jobs]


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_permissions(contract: Contract) -> None:
    """Each contracted workflow grants exactly the scopes its header argues for."""
    # Equality rather than containment, on both levels. A scope this table does
    # not name is the finding, and a subset check would let one through.
    document = _load(_WORKFLOWS / contract.filename)
    assert document.get('permissions') == contract.workflow_permissions
    for job in contract.jobs:
        declared = document['jobs'][job.name].get('permissions')
        assert declared == job.permissions, f'{job.name} declares {declared}'


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_checkout(contract: Contract) -> None:
    """A workflow promising to check nothing out runs no checkout step."""
    jobs = _load(_WORKFLOWS / contract.filename)['jobs']
    for expected in contract.jobs:
        job = jobs[expected.name]
        # A job calling a reusable workflow has no steps of its own, so the
        # generator below would come out empty and the promise would read as kept
        # while whatever it delegated to checked out whatever it liked.
        assert 'uses' not in job, (
            f'{contract.filename} hands {expected.name} to another workflow, '
            'whose steps this contract cannot see'
        )
        used = (step['uses'] for step in job['steps'] if 'uses' in step)
        checks_out = any(action.startswith('actions/checkout') for action in used)
        assert checks_out is expected.checks_out, expected.name


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_no_job_runs_an_action_with_a_write_scope(
    contract: Contract,
) -> None:
    """No contracted job both runs an action and can hold a write scope."""
    # The steps of one job share a runner, so an action run there can read the
    # job's token, or change what a later step runs through `GITHUB_PATH` and
    # `GITHUB_ENV`. An action is code from outside this file, fetched when the
    # job runs, so the job holding a write scope runs none and takes what it
    # writes from another job's outputs.
    document = _load(_WORKFLOWS / contract.filename)
    offenders = sorted(
        name
        for name, job in document['jobs'].items()
        if _may_write(document, job)
        and any('uses' in step for step in job.get('steps', ()))
    )
    assert not offenders, (
        f'{contract.filename} runs an action in {offenders}, which can hold a '
        'write scope; run the action in a job holding none and pass what it '
        'computes as job outputs'
    )


@pytest.mark.parametrize('contract', _CONTRACTS, ids=str)
def test_contract_job_outputs_reach_a_shell_through_env(contract: Contract) -> None:
    """No contracted workflow interpolates another job's output into ``run:``."""
    # A job's outputs are whatever its steps wrote, and where that job ran an
    # action, they are text the action could have chosen. They reach the job
    # holding the token the way `github.event` does: through `env:`.
    offenders = sorted(
        {
            expression
            for script in _run_scripts(_load(_WORKFLOWS / contract.filename))
            for expression in _EXPRESSION.findall(script)
            if _JOB_OUTPUT.search(_context_reads(expression))
        }
    )
    assert not offenders, (
        f'{contract.filename} interpolates {offenders} into a shell script; '
        'pass the value through `env:` and quote the variable'
    )


def test_the_body_workflows_agree_on_the_report_marker() -> None:
    """Both halves of the body surface name the report comment the same way."""
    # The reporting half posts under this marker and the editing half deletes
    # what it finds under it. Drifting apart costs nothing loudly: the edit
    # would land and the report it made stale would stay on the pull request.
    markers = {
        name: sorted(set(_env_values(_load(_WORKFLOWS / name), 'MARKER')))
        for name in _BODY_WORKFLOWS
    }
    assert all(len(found) == 1 for found in markers.values()), (
        f'each body workflow names one MARKER, and these name {markers}'
    )
    assert len(set(map(tuple, markers.values()))) == 1, (
        f'the body workflows name different report comments: {markers}'
    )


def test_the_smoke_job_declares_where_its_corpus_came_from() -> None:
    """The registry tier declares that its corpus came from the tag.

    That tier replaces `corpus/` with the release under test while the harness
    comes from this ref, so a rule the harness states about how a case is
    written gets read against cases authored before the rule existed.
    `CORPUS_FROM_TAG` is what holds such a rule back, and nothing fails when it
    stops being set: the rule runs against a corpus it was not written for and
    reports cases that were correct when they were published, a week later in a
    scheduled run.
    """
    document = _load(_WORKFLOWS / _SMOKE)
    swaps_corpus = any(
        'git checkout "refs/tags/${TAG}" -- corpus' in script
        for script in _run_scripts(document)
    )
    assert swaps_corpus, f'{_SMOKE} takes its corpus from this ref now; drop the flag'
    # On the job rather than anywhere in the file. Every step of the job
    # inherits the value there, and the steps that read it are the pytest ones;
    # the same name declared on some other step would leave those without it.
    environment = document['jobs']['smoke'].get('env') or {}
    assert environment.get('CORPUS_FROM_TAG'), (
        f'{_SMOKE} does not tell the harness that its corpus is from the tag'
    )
