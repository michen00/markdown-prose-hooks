"""Tests for the version bump.

A version tag is frozen once it is pushed, so a pin that ``scripts/bump_version.py``
misses ships in a release that can't be corrected. The tests use a small tree in a
temporary directory, where ``Locker`` stands in for uv and cargo, which would need a
network or a Rust toolchain. Those under "this repository" read the real files, so
that a wrong pin fails here and not at a release.
"""

import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from scripts import bump_version

OLD = '1.2.9'
NEW = '1.2.10'

UV_LOCK = ('uv', 'lock')
CARGO_UPDATE = ('cargo', 'update', '--offline', '--workspace')


def files_at(version: str) -> dict[str, str]:
    """Return a tree's files, with this package at ``version``.

    Each file also names a dependency whose version is ``OLD``, and a lockfile one at
    ``NEW`` too, so a number alone does not identify this package.
    """
    lockfile = (
        f'[[package]]\nname = "a-dependency"\nversion = "{OLD}"\n\n'
        f'[[package]]\nname = "markdown-prose-hooks"\nversion = "{version}"\n\n'
        f'[[package]]\nname = "z-dependency"\nversion = "{NEW}"\n'
    )
    return {
        'pyproject.toml': (
            f'[project]\nname = "markdown-prose-hooks"\nversion = "{version}"\n'
            f'dependencies = [ "a-dependency>={OLD}" ]\n'
        ),
        'Cargo.toml': (
            f"[package]\nname = 'markdown-prose-hooks'\nversion = '{version}'\n"
            f"[dependencies]\na-dependency = '{OLD}'\n"
        ),
        'README.md': (
            f'    rev: v{version}\n\na-dependency {OLD}\n\n    rev: v{version}\n'
        ),
        'uv.lock': lockfile,
        'Cargo.lock': lockfile,
    }


class Locker:
    """A stand-in for ``subprocess.run`` that locks as uv and cargo would."""

    def __init__(self, root: Path) -> None:
        """Lock the tree at ``root``."""
        self.root = root
        self.commands: list[tuple[str, ...]] = []
        self.fails: tuple[str, ...] | None = None
        self.idle: tuple[str, ...] | None = None

    def __call__(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path,
        capture_output: bool = False,
        text: bool = False,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """Copy the version from the command's manifest to its lockfile.

        The command in ``fails`` exits with an error, and the one in ``idle`` succeeds
        without writing anything.

        Returns:
            The finished process, with its stderr only if that was captured as text.

        Raises:
            subprocess.CalledProcessError: The command failed under ``check``.
        """
        assert cwd == self.root
        self.commands.append(command)
        if command == self.fails:
            if check:
                raise subprocess.CalledProcessError(1, command)
            stderr = 'no such floor' if capture_output and text else None
            return subprocess.CompletedProcess(command, 1, None, stderr)
        if command != self.idle:
            manifest, lockfile = {
                UV_LOCK: ('pyproject.toml', 'uv.lock'),
                CARGO_UPDATE: ('Cargo.toml', 'Cargo.lock'),
            }[command]
            pins = (self.root / manifest).read_text(encoding='utf-8')
            version = NEW if NEW in pins else OLD
            (self.root / lockfile).write_text(
                files_at(version)[lockfile], encoding='utf-8'
            )
        return subprocess.CompletedProcess(command, 0, '', '')


@pytest.fixture
def locker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Locker:
    """Point the script at a tree in ``tmp_path`` whose files all name ``OLD``."""
    write(tmp_path, files_at(OLD))
    stand_in = Locker(tmp_path)
    monkeypatch.setattr(bump_version, 'REPO', tmp_path)
    monkeypatch.setattr(subprocess, 'run', stand_in)
    return stand_in


def write(root: Path, files: Mapping[str, str]) -> None:
    """Write each of ``files`` under ``root``."""
    for name, text in files.items():
        (root / name).write_text(text, encoding='utf-8')


def read(root: Path) -> dict[str, str]:
    """Return the text of every file under ``root``, by name."""
    return {path.name: path.read_text(encoding='utf-8') for path in root.iterdir()}


def bump(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    """Run the script with ``arguments`` on its command line."""
    monkeypatch.setattr('sys.argv', ['bump_version.py', *arguments])
    bump_version.main()


def refusal(monkeypatch: pytest.MonkeyPatch, arguments: Sequence[str] = (NEW,)) -> str:
    """Run the script, which must exit with a message, and return the message."""
    with pytest.raises(SystemExit) as stopped:
        bump(monkeypatch, *arguments)
    assert isinstance(stopped.value.code, str)
    return stopped.value.code


# -- a whole bump --


def test_a_bump_moves_every_pin_and_both_lockfiles(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every file names the new version, and the dependencies keep theirs."""
    bump(monkeypatch, NEW)
    assert read(locker.root) == files_at(NEW)


@pytest.mark.usefixtures('locker')
def test_a_bump_reports_how_many_pins_it_moved(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The output counts the pins in each file and ends with both versions."""
    bump(monkeypatch, NEW)
    lines = capsys.readouterr().out.splitlines()
    assert 'README.md: 2' in lines
    assert lines[-1] == f'{OLD} -> {NEW}'


# -- a refusal writes nothing --


@pytest.mark.parametrize(
    'arguments',
    (
        [],
        [NEW, 'extra'],
        ['1.2'],
        ['1-2-10'],
        [f'v{NEW}'],
        [f'{NEW}-rc1'],
        [''],
        [f'{NEW}\n'],
        ['1.2.\u0661'],
    ),
    ids=[
        'none',
        'two',
        'two parts',
        'dashes',
        'a tag',
        'a suffix',
        'empty',
        'a trailing newline',
        'a digit outside ASCII',
    ],
)
def test_only_a_bare_version_is_accepted(
    locker: Locker, monkeypatch: pytest.MonkeyPatch, arguments: Sequence[str]
) -> None:
    """Anything but one ``X.Y.Z`` gets the usage line and changes nothing."""
    assert refusal(monkeypatch, arguments).startswith('usage: ')
    assert read(locker.root) == files_at(OLD)


def test_a_missing_pin_stops_the_bump_before_it_writes(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The message names every file at fault, and the others stay as they were."""
    (locker.root / 'Cargo.toml').unlink()
    write(locker.root, {'README.md': 'no pin\n'})
    before = read(locker.root)
    message = refusal(monkeypatch)
    assert 'Cargo.toml is registered as a version pin but not in the tree' in message
    assert 'README.md carries no' in message
    assert read(locker.root) == before
    assert locker.commands == []


def test_a_manifest_without_a_version_is_refused(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a current version there is nothing to replace."""
    write(locker.root, {'pyproject.toml': '[project]\n'})
    assert refusal(monkeypatch) == 'pyproject.toml carries no version line'


# -- a bump that stops halfway --


@pytest.mark.parametrize('command', (UV_LOCK, CARGO_UPDATE), ids=['uv', 'cargo'])
def test_a_failed_lock_stops_the_bump_with_the_reason(
    locker: Locker, monkeypatch: pytest.MonkeyPatch, command: tuple[str, ...]
) -> None:
    """The message holds the command and what it wrote to stderr."""
    locker.fails = command
    message = refusal(monkeypatch)
    assert f'{" ".join(command)} failed' in message
    assert 'no such floor' in message


@pytest.mark.parametrize(
    ('command', 'behind'),
    ((UV_LOCK, 'uv.lock, Cargo.lock'), (CARGO_UPDATE, 'Cargo.lock')),
    ids=['uv', 'cargo'],
)
def test_the_next_run_finishes_a_bump_whose_lock_failed(
    locker: Locker,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: tuple[str, ...],
    behind: str,
) -> None:
    """The next run finds the pins written, and names the lockfiles it has to finish."""
    locker.fails = command
    refusal(monkeypatch)
    locker.fails = None
    capsys.readouterr()
    bump(monkeypatch, NEW)
    assert f'pins already at {NEW}, {behind} left behind' in capsys.readouterr().out
    assert read(locker.root) == files_at(NEW)


@pytest.mark.parametrize(
    ('command', 'lockfile'),
    ((UV_LOCK, 'uv.lock'), (CARGO_UPDATE, 'Cargo.lock')),
    ids=['uv', 'cargo'],
)
def test_a_lock_that_changed_nothing_is_not_a_finished_bump(
    locker: Locker,
    monkeypatch: pytest.MonkeyPatch,
    command: tuple[str, ...],
    lockfile: str,
) -> None:
    """A dependency at the new version does not make a stale lockfile look current."""
    locker.idle = command
    assert refusal(monkeypatch) == f'not refreshed to {NEW}: {lockfile}'


def test_a_lockfile_without_this_package_is_stale(locker: Locker) -> None:
    """An entry that is gone or has changed shape does not count as current."""
    write(locker.root, {'uv.lock': f'name = "a-dependency"\nversion = "{OLD}"\n'})
    assert bump_version.stale_lockfiles(OLD) == ['uv.lock']


def test_a_finishing_run_also_checks_the_lockfiles(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that finishes an earlier bump fails if a lockfile is still behind."""
    write(locker.root, files_at(NEW) | {'uv.lock': files_at(OLD)['uv.lock']})
    locker.idle = UV_LOCK
    assert refusal(monkeypatch) == f'not refreshed to {NEW}: uv.lock'


def test_a_finished_bump_is_not_repeated(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree that names the version everywhere is refused, and nothing runs."""
    write(locker.root, files_at(NEW))
    assert refusal(monkeypatch) == f'already at {NEW}'
    assert locker.commands == []


def test_a_bump_that_died_while_writing_is_left_to_a_person(
    locker: Locker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the pins at two versions, the message names the files that are behind."""
    write(locker.root, {'pyproject.toml': files_at(NEW)['pyproject.toml']})
    before = read(locker.root)
    message = refusal(monkeypatch)
    assert 'but not in Cargo.toml, README.md --' in message
    assert read(locker.root) == before
    assert locker.commands == []


def test_a_pin_left_at_the_old_version_is_named(locker: Locker) -> None:
    """The check after the writes reports a file that still has the old number."""
    write(locker.root, files_at(NEW) | {'README.md': files_at(OLD)['README.md']})
    with pytest.raises(SystemExit, match=rf'^still naming {OLD}: README\.md$'):
        bump_version.verify_sites(OLD)


# -- this repository --


def test_every_file_with_a_pin_names_the_current_version() -> None:
    """The next bump finds something to replace in each file."""
    version = bump_version.current_version()
    assert bump_version.plan(version, version)


def test_no_readme_pin_is_behind() -> None:
    """A bump replaces only the current version, so it would leave an older pin."""
    readme = (bump_version.REPO / 'README.md').read_text(encoding='utf-8')
    pins = re.findall(r'(?:markdown-prose-hooks\S*@|rev: )v(\d+\.\d+\.\d+)', readme)
    assert set(pins) == {bump_version.current_version()}


def test_no_lockfile_is_behind_its_manifest() -> None:
    """Both name the current version.

    Under ``uv run``, which refreshes ``uv.lock`` first, only ``Cargo.lock`` can fail.
    """
    assert bump_version.stale_lockfiles(bump_version.current_version()) == []
