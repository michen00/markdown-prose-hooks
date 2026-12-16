# Contributing

## Contents

- [Reporting something](#reporting-something)
- [Setup](#setup)
- [The loop](#the-loop)
- [Declining to act](#declining-to-act)
- [The version floor](#the-version-floor)
- [The second implementation](#the-second-implementation)
- [The benchmark notebook](#the-benchmark-notebook)
- [The parity notebook](#the-parity-notebook)
- [The hook and the action](#the-hook-and-the-action)
- [Commits and pull requests](#commits-and-pull-requests)
- [After your pull request merges](#after-your-pull-request-merges)
- [Releasing](#releasing)

## Reporting something

[Open an issue](https://github.com/michen00/markdown-prose-hooks/issues/new/choose). The defect form asks for the document as given, the output, the output you wanted, and the reasoning, because those four are what a conformance case is made of, and a report that describes them can become one. It also asks which of the hook ids, the action, or the two commands you ran, and the `rev:` you had pinned; behavior differs between them and between versions.

Report against this repository rather than either mirror. The mirrors are generated from this tree, so a fix that does not land here does not survive the next release, and their issues are turned off for that reason.

## Setup

```bash
make develop
```

That installs dependencies with [uv](https://docs.astral.sh/uv/) and wires the git hooks, including the commit-message gate.

## The loop

```bash
make check
```

`check` tidies, runs the Python suite, re-runs it on the oldest supported interpreter, lints and tests the Rust, and runs both implementations against the CLI corpus. Individual targets are listed by `make help`.

`rust-lint`, `rust-test` and `parity` need a Rust toolchain no older than the `rust-version` in `Cargo.toml`. A change touching no Rust can run `make test` instead and leave the rest to the pull request, where the Rust contexts are required and run on three platforms. The CLI corpus is built to allow this: it runs against whichever implementations are present and skips a missing binary rather than failing on it, so a Python-only checkout still exercises the tier.

## Declining to act

A formatter that unwraps a paragraph it should have left alone destroys information the author put there on purpose, and the damage is silent — a passing run and a clean report. Every structural guard exists because joining across it lost something. New behavior is welcome. New joining is expensive, and the burden is on the change to show what it leaves alone.

Practice test-driven development for real logic: write the failing case, watch it fail, then implement.

The specification of that boundary is the conformance corpus, not the Python tests. A change to what gets joined is a **corpus case first** — see [corpus/README.md](corpus/README.md) for the format, which needs no parser beyond a `key: value` split. `tests/test_unwrap.py` covers what a corpus cannot. Most of that is the surface no other implementation shares — argument handling, file discovery, the transcript skip, encoding failures, and the exit codes those produce, which is the list its own module docstring gives. The rest is matcher-level pins that sit below what the corpus specifies, and those the Rust does share: it carries the same vectors as unit tests of its own, because a matcher is where a hand-written port is most likely to differ in a way no document would describe.

Both tiers explain how to add a case, and the CLI tier's answer keys are generated rather than written: `REGENERATE_CLI_CORPUS=1 uv run python -m pytest tests/test_cli_corpus.py -k <slug>` writes `expected/` and `stdout.txt` from what the reference run did, leaving `exit_code` as the one expectation you state rather than observe. There is no such path for the transform tier, so produce those two files by running the tool and reading the diff. Never edit an answer key to make a test pass; a key written by hand pins what its author believed, which is the one thing a conformance case must not do. A case that changes what gets joined reverses that order: write the intended key, watch it fail, change both implementations, then run the tool and confirm it produces what you wrote. The implementation moves to meet the key, not the key to meet the implementation.

Corpus cases are literal files because a GFM hard break *is* two trailing spaces and a CRLF case *is* `\r\n`, and any inline format puts both where a tidying hook rewrites them silently, leaving a case that passes while testing nothing. And `.pre-commit-config.yaml` carries `exclude: ^corpus/[^/]+/` because this repository runs its own unwrap hook over `types: [markdown]`; without it, one commit would rewrite every input into its own expected output and turn the suite green against nothing. That key does not reach every caller — `pre-commit try-repo` builds its config from the hook manifest it is pointed at, and the composite action sweeps with its own `git ls-files` — which is why exclusion also belongs to the tool. A `.unwrapignore` at the repository root names both corpus tiers, and because the tool reads it wherever it is invoked from, CI and `make hook-test` can both just say `--all-files`.

Each case earns three checks — output, reported counts, and idempotency — so cases are cheap and worth adding freely. A case whose expected output equals its input is not wasted: most of this tool is the part that declines to act, and those are the cases a change is likeliest to break.

## The version floor

`pyproject.toml` declares `requires-python = '>=3.10'`, and that is a promise to every repository that installs this hook rather than a preference. The development interpreter is newer, so it will not notice the day a 3.11-only construct lands. `make floor` runs the whole suite on 3.10 and CI runs the matrix; treat a failure there as a bug in the change, not in the floor.

The floor already constrains the code in one place. `Path.read_text(newline=...)` exists only on 3.13, so the tool spells it `Path.open(...)` instead. Line-ending handling cannot be dropped — this tool decides what a line break is, and normalizing `\r\n` to `\n` on read would rewrite every line of a CRLF file on the first run that touched it.

## The second implementation

There is a Rust crate in this tree — `Cargo.toml`, `src/lib.rs`, `src/bin/`, `tests/corpus.rs` — answering to the same `corpus/` as the Python. Neither implementation is the specification; the corpus is, which is what makes parity checkable rather than asserted. `make rust-test` and `make rust-lint` run it, and its MSRV lives in `rust-version` and in the toolchain refs the build and test jobs pin, which move together. `rust-lint` pins a recent stable instead, because clippy reads `rust-version` as its MSRV and a newer clippy knows more lints, so `make rust-lint` on an older toolchain can pass what CI fails. `rust-test-stable` is the exception and floats on purpose: it asks whether the crate still builds on a current toolchain, and it does not gate a pull request, so an upstream release cannot block one. Why there is a second implementation at all, and why it is decomposed the way it is, is [docs/design/rust-port.md](docs/design/rust-port.md).

Both implementations answer both tiers, and `make parity` builds the release binary and runs `corpus/cli/` against each in turn. Run it on its own when you have touched anything the CLI reaches.

Parity rests on three layers, each covering what the one before it cannot. Rust unit tests pin the matchers, below what the corpus specifies. `corpus/` pins the behavior, and is what both implementations answer to. `cargo run --release --example fuzz` generates file trees neither tier anticipated and runs both binaries over them, comparing exit code, stdout and the whole resulting tree. `make check` does not run it; CI's `parity` job does. Pass the interpreter that has this package importable — `-- --python "$PWD/.venv/bin/python3 -m markdown_prose_hooks"` from a `make develop` clone. The default is a bare `python3`, and where that cannot import the package every seed diverges with Python exiting 1 and printing nothing, which reads as a fuzzer finding rather than as a fuzzer misconfigured.

**A divergence the fuzzer finds becomes a corpus case before it becomes a fix.** A seed number is not a specification: the generator's fragment bank renames every seed the moment it moves, so the fixed range CI runs is a regression net only while the generator is frozen. Writing the case first is what makes the corpus grow where drift actually lives rather than where it was anticipated.

Adding a fragment to that bank is cheap and worth doing whenever a hazard has no line that reaches it. Check the addition rather than assume it: mutation testing found two fragments already there that reported coverage they did not have.

## The benchmark notebook

[docs/notebooks/benchmarks/benchmarks.ipynb](docs/notebooks/benchmarks/benchmarks.ipynb) measures how much slower the Python implementation is to run, what each implementation costs to install, and how long Prettier takes on the same documents, through its command line and through `pre-commit`. Which implementation to use is decided in the README, on grounds the notebook does not measure. The notebook is committed with its outputs, and its charts are committed beside it as SVG, because GitHub renders a notebook from what the file holds rather than by running it. The cell that writes the charts records why SVG rather than PNG.

Every measured figure in it is computed by the cell above it, so no measurement is written into the prose. The numbers the prose does spell out are counts of what a cell does — how many programs a timing cell runs, how many of the points fall in the first quarter of an ordinary axis — and those move with the cell's own constants rather than with a measurement. Cells that state a result also check it, and print what went wrong in place of the result: that both implementations returned the same bytes and the same exit code, that Prettier returned those bytes too on every document its comparison counts as matching, that no file changed underneath the run, and that no median sits too far above its own minimum. A check that fails is the notebook working.

The notebook is the source of truth for its own content, so edit it directly. Re-execute it with the kernel named:

```bash
uv run --python 3.13 jupyter nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.kernel_name=python3 \
  --ExecutePreprocessor.timeout=1800 docs/notebooks/benchmarks/benchmarks.ipynb
```

All three matter. Without `kernel_name`, nbconvert runs whichever kernel the notebook's own metadata names, and opening the notebook in an editor rewrites that metadata to the kernel used there — which is how this notebook once reported an interpreter that had run none of its timings. Execution carries no per-cell timeout by default — nbconvert hands that to nbclient, whose `timeout` trait defaults to `None` — so a stuck kernel would hang the run rather than fail it. The flag sets a ceiling where there was none, and several of these cells need minutes. And `--python` decides which interpreter the Python timings measure, and which matplotlib draws the charts whenever `uv.lock` resolves more than one. Two matplotlib versions lay a chart out differently enough to rewrite every path coordinate in the SVG, so a run that moved no figure would arrive as several hundred lines of chart diff, which nothing else here would catch, since the parity check reads the JSON beside its notebook rather than the chart. Left unpinned, `uv` builds the environment at the newest interpreter it can find. The pin is not the supported floor, which installs neither `jupyter` nor `matplotlib`. `tests/test_chart_provenance.py` fails when a committed chart names a matplotlib other than the one the lock resolves.

Build the release binary before the run rather than during it, and leave the machine otherwise idle. These are process timings a few milliseconds long, so a test suite running alongside them arrives as a failed check rather than as a slower number.

The Prettier sections also need `node` and `npm` on your `PATH`, which `make develop` does not install, and they reach the npm registry and a Python package index while they build their `pre-commit` hook environments. They time the Prettier that the `rev:` on the Prettier mirror in `.pre-commit-config.yaml` pins, and the page prints its version. A bump to that pin therefore leaves the page describing the Prettier it names rather than stating a wrong figure, so re-execute when the comparison should describe the newer Prettier rather than on every bump.

Re-execute whenever a code cell changes, including a change `ruff-check --fix` makes for you when you commit. That hook reaches the notebook through `types_or: [python, pyi, jupyter]`, so a source line can move while every output stays as it was, and the page then describes code that is no longer above it. Re-execute when the Python implementation changes: `uv sync` installs the package in editable mode, so an edit under `src/markdown_prose_hooks/` reaches every Python timing without a reinstall. Re-execute when `Cargo.toml`'s release profile changes or the Rust binary is rebuilt, because the page quotes the optimization level and the binary's size. Nothing about this repository's history calls for a run: the notebook does not read the commit it sits on, the files the tree tracks, or whether a release exists, and it generates every file it times, so tagging a release or adding a Markdown file leaves every figure on the page true. Which commit last measured it is what `git log` on the file says. And never edit an output by hand: the outputs are the page, and the only thing that should write them is a run.

## The parity notebook

[docs/notebooks/prettier-parity/prettier-parity.ipynb](docs/notebooks/prettier-parity/prettier-parity.ipynb) measures how far this tool and `prettier --prose-wrap never` agree over `corpus/cases`, and records the counts it reaches in [docs/notebooks/prettier-parity/prettier-parity.json](docs/notebooks/prettier-parity/prettier-parity.json) beside it. The notebook is the page and the JSON is the same run in a form a check can read, so the two are committed together; either one moved without the other is a page describing a measurement nothing made.

The notebook is the source of truth for its own content, so edit it directly. Re-execute it with the kernel named:

```bash
uv run --python 3.13 jupyter nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.kernel_name=python3 \
  --ExecutePreprocessor.timeout=1800 docs/notebooks/prettier-parity/prettier-parity.ipynb
```

All three matter for the reasons the benchmark notebook gives above. The rule about an idle machine does not follow them across: this notebook times nothing, so a busy machine costs it a slower run rather than a wrong figure.

The run also needs `node` and `npm` on your `PATH`, which `make develop` does not install. The first code cell uses `npm install` to fetch the prettier version that `docs/notebooks/prettier-parity/package.json` pins from the npm registry into a directory under `/tmp`, and every measurement then runs it with `node`. Neither the notebook nor `prettier-parity.yml` pins a Node version, because the version that decides the answer is prettier's, and both print which Node ran.

Re-execute whenever a code cell changes, including a change `ruff-check --fix` makes for you when you commit, whenever the corpus gains a case or an answer key moves, and whenever that pin moves. Dependabot raises the pin in a pull request labeled `do not auto-merge`, which `bot-automerge.yml` leaves alone: re-execute on that branch, then merge it. The pin is not the `rev:` on the Prettier hook in `.pre-commit-config.yaml`, which formats only JSON and YAML, so a pre-commit.ci bump of that hook needs no re-run.

`prettier-parity.yml` runs the same measurement on every pull request, at the prettier version that `package.json` pins, and compares what it computes against `docs/notebooks/prettier-parity/prettier-parity.json`. It reads the JSON rather than the notebook's bytes: every code cell stores execution timestamps, so a re-run rewrites those whether or not a number moved.

When that check goes red it names each count that moved, with the value recorded and the value measured. The remedy is the command above — re-execute, commit the notebook and the JSON in one change, and say in the message that the figures were re-measured. Never edit the JSON or an output by hand; they are what a run wrote, and a hand-edited count is a red check turned green against nothing.

## The hook and the action

The hook and the action share the CLI and nothing else. A green test suite says nothing about whether a hook manifest resolves or the composite action runs, so CI carries a `hook` job and an `action` job. The ids live in the two generated mirrors rather than here, so the framework path resolves them from a generated tree. Run the framework path locally with `make hook-test`.

## Commits and pull requests

Fork, branch, and open a pull request; `main` takes no direct pushes. A pull request merges once it has one approving review, every review thread resolved, and the required contexts green. Squash is the only merge method enabled, which is why the title matters below.

Write Conventional Commit messages with imperative, lowercase subjects of 50 characters or fewer. Commit atomically — one concern per commit. Pull request titles become the squash subject with a space and `(#N)` appended, so write them the same way, 50 characters or fewer as typed — the number GitHub appends is the platform's and is not counted.

`pr-mechanical-checks.yml` enforces both on every pull request: it checks commit subjects itself, and checks the title and body with [michen00/pr-checks](https://github.com/michen00/pr-checks), which warns when the body drops one of the template's three headings and fails on a code fence without a language tag. Check commit subjects before pushing with `uv run --no-project python -m checks.check_commit_messages`. A bot-authored pull request is exempt from the title and body checks, and bot-authored commits from the subject check.

`coverage` is deliberately not a required context — it mints its credential through OIDC, which a pull request from a fork cannot be granted, so requiring it would block outside contribution permanently. And a commit whose author email is not linked to your GitHub account asks for a second approval, under a rule that gives no reason on the page; linking the address in your account settings clears it.

## After your pull request merges

If your pull request's body, or a comment on it, links to a file on your own branch — for example, `https://github.com/michen00/markdown-prose-hooks/blob/<your-branch>/README.md`, so a reviewer sees the file as your change proposes it rather than as it stands on `main` — that link is rewritten to point at your branch's last commit shortly after your pull request is squash-merged. Branches are deleted on merge here, so a link left pointing at yours would 404 the moment it is gone; a link that already names a commit or a tag is left exactly as you wrote it. See [SECURITY.md](SECURITY.md) for the mechanism.

## Releasing

This section is the maintainer's; it needs push access to the tag. Both registries authorize through trusted publishing, so the workflow mints its own short-lived token and there is no registry credential to hold here or to have locally. A tag is the whole trigger. `release.yml` runs on `v*.*.*` and nothing else, so a branch push cannot publish by accident, and there is no environment gate to catch a mistake — pushing the tag is the decision.

```bash
make bump VERSION=X.Y.Z # then commit what it wrote
make check
git status --short      # anything listed has to be committed before the tag
# open a pull request and let it merge, then tag the commit that landed:
git fetch origin && git switch main && git merge --ff-only origin/main
# preview the release notes:
GITHUB_TOKEN="$(gh auth token)" uv run --locked --only-group release git-cliff --unreleased --tag vX.Y.Z --strip all
git tag -s vX.Y.Z -m 'vX.Y.Z'
git push origin vX.Y.Z
```

The pull request is not skippable here, and squash is the reason. `main` takes no direct pushes, and a squash merge replaces the commit the bump was made on, so a tag applied before the merge names a commit that never reaches `main` — `v0.4.0` points at `build: bump the version to 0.4.0 (#12)`, which is the squashed one. Tagging what landed is the only order that leaves the tag on an ancestor of `main`.

`-s` rather than `-a`. `commit.gpgsign` is on but `tag.gpgsign` is not, so an annotated tag is unsigned by default, which would leave the one object asserting "this commit is publishable" as the only unsigned thing in the repository.

The tag is not the end of the checking. `release.yml`'s `verify` job re-runs both suites and the differential fuzzer at the tagged commit, and `binaries`, `pypi` and `crates` all wait on it, so a red `verify` publishes nothing. It builds and tests the Rust with `--locked`, which `make check` does not, so a `Cargo.lock` that disagrees with `Cargo.toml` passes locally and fails there — and by then the tag is frozen, so the fix is the next patch number rather than a retag. `uv run` is not given `--locked` in that job, so only the Cargo side carries this hazard.

One gate sits after the publishes, and it is the only one there: `alias` waits on `smoke`, so a red smoke run leaves `@v0` pointing at the previous release while the version itself has already shipped. Nothing else in the flow waits on it, because moving a tag is reversible and a publish is not.

`make bump` moves every version pin at once, and writes nothing at all if it cannot find one of them. The files carrying the number are not alike: the two manifests, the two lockfiles derived from them, and the readme snippets a consumer copies. Naming a subset of that list here is what let `v0.1.1` ship with a reusable workflow's pin a release behind, so the list lives in `scripts/bump_version.py`, where it runs, rather than in this sentence. The reusable workflows carry no number now: they reach the action through `$/`, at the commit they were read from. The tag matches what the bump wrote.

Registry publication is irreversible: a version cannot be re-uploaded and a name cannot be reused, so `cargo publish --dry-run` and `twine check` are worth running before the tag rather than discovering a packaging error after the number is spent. If one registry job succeeds and the other fails, retagging will not recover the consumed version — move to the next patch. It is refused as well as useless: a ruleset on all three repositories freezes `refs/tags/v*.*.*` against update and deletion, with no bypass for anybody, so a version tag is written once. `v0` does not match that pattern and is the one tag the release flow moves. A second ruleset, over `refs/tags/v*`, stops any of them being deleted, `v0` included. Moving is the only thing the alias should be able to do. Turning the rule off is the only way past it, which is the point — that is a deliberate and visible act rather than something a `--force` does quietly.

The same freeze reaches the mirrors, so a change to `scripts/generate_mirrors.py` cannot be shipped to a version already published: the mirrors workflow refuses to advance a mirror past a tag that cannot follow it, and says to bump instead. A generator change travels with a release, the same way an implementation change does. A manual dispatch is the one exception, because a person runs it rather than a release. It may move a mirror's `main` past its newest tag, so a fix to a mirror readme reaches the page a reader sees without spending a version on it. What a pinned `rev:` resolves to is unchanged either way, which is what makes the exception safe.

Marketplace needed a browser once and does not need one again. Creating [the listing](https://github.com/marketplace/actions/unwrap-markdown-prose) is a checkbox on the release form, and it asks for a two-factor confirmation that `release.yml`, which creates its release through the API, cannot give. After that first publish, the listing follows the newest release on its own. `v0.1.1` is where that stopped being an inference: the tag published it end to end, and the listing advertised the new version with nobody opening a page. So there is no step to remember after a release, only a page worth a glance. If it ever stops following, the damage is bounded rather than silent — a stale snippet pins a version tag that is now immutable, so it resolves and runs, and the readme points at `@v0` regardless.
