# markdown-prose-hooks

[![Build Status](https://img.shields.io/github/actions/workflow/status/michen00/markdown-prose-hooks/CI.yml?style=plastic)](https://github.com/michen00/markdown-prose-hooks/actions)
[![Coverage](https://img.shields.io/codecov/c/github/michen00/markdown-prose-hooks?style=plastic)](https://codecov.io/gh/michen00/markdown-prose-hooks)
[![Release](https://img.shields.io/github/v/release/michen00/markdown-prose-hooks?style=plastic)](https://github.com/michen00/markdown-prose-hooks/releases)
[![PyPI](https://img.shields.io/pypi/v/markdown-prose-hooks?style=plastic)](https://pypi.org/project/markdown-prose-hooks/)
[![Crates.io](https://img.shields.io/crates/v/markdown-prose-hooks?style=plastic)](https://crates.io/crates/markdown-prose-hooks)
[![GitHub Marketplace](https://img.shields.io/badge/Marketplace-Unwrap%20Markdown%20prose-blue?logo=github&style=plastic)](https://github.com/marketplace/actions/unwrap-markdown-prose)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg?style=plastic)](https://github.com/michen00/markdown-prose-hooks/blob/main/CONTRIBUTING.md)
[![License](https://img.shields.io/github/license/michen00/markdown-prose-hooks?style=plastic)](https://github.com/michen00/markdown-prose-hooks/blob/main/LICENSE)

A [pre-commit](https://pre-commit.com/) hook and GitHub Action that removes manual soft-wrap line breaks from Markdown prose, so a paragraph is one line and a diff to it is one line.

Before:

```markdown
A paragraph wrapped by hand ends its lines where the author's editor ran out
of room, not where the reader's screen does. Change one word near the top and
the words after it all shift, so the diff covers the whole paragraph rather
than the one word that changed.
```

After:

```markdown
A paragraph wrapped by hand ends its lines where the author's editor ran out of room, not where the reader's screen does. Change one word near the top and the words after it all shift, so the diff covers the whole paragraph rather than the one word that changed.
```

That shift is not always chosen. Leave the wrapping alone and the diff stays small, but the paragraph's line lengths become less even with every later edit; add a word that crosses a maximum-width rule and the linter requires the reflow anyway. Unwrapped, there is nothing to choose.

Whether those manual breaks reach a reader at all depends on who is rendering. A Markdown file renders a soft break inside a paragraph as a space, so the text reflows; GitHub renders the same break in an issue or a comment as `<br>`, as does any renderer configured for hard breaks, and there the paragraph is stuck at the width it was written to. Unwrapped prose reflows on all of them.

The hard part is doing either without destroying the line breaks that carry meaning, and most of this tool is the code that leaves those breaks alone.

There are two implementations, one in Python and one in Rust. They answer to the same conformance corpus and produce the same bytes, so choosing between them changes what it costs to install and to run, never what it does. Both costs are measured in [docs/notebooks/benchmarks/benchmarks.ipynb](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/notebooks/benchmarks/benchmarks.ipynb), which reports how the difference varies with the number of files and the amount of text in each.

## Contents

- [Requirements](#requirements)
- [Overlap with Prettier](#overlap-with-prettier)
- [Using it](#using-it)
  - [As a pre-commit hook](#as-a-pre-commit-hook)
  - [As a GitHub Action](#as-a-github-action)
  - [On a pull request body](#on-a-pull-request-body)
  - [As a command](#as-a-command)
- [Ignoring files and paragraphs](#ignoring-files-and-paragraphs)
  - [Whole files, by path](#whole-files-by-path)
  - [One paragraph, by comment](#one-paragraph-by-comment)
  - [A run of paragraphs, by comment pair](#a-run-of-paragraphs-by-comment-pair)
- [How it works](#how-it-works)
  - [What it leaves alone](#what-it-leaves-alone)
  - [Known limitations](#known-limitations)
- [Documentation](#documentation-)

## Requirements

As a GitHub Action, nothing. The action downloads a prebuilt binary and verifies it before running, and provisions nothing. A platform the release carries no binary for — a Windows arm64 machine, or one Actions offers before the release matrix covers it — falls back to Python, which a GitHub-hosted runner already has.

As a `pre-commit` hook or a command, Python 3.10 or newer for the Python implementation, or Rust 1.86 or newer for the Rust one. Neither implementation has any dependency beyond its own standard library.

## Overlap with Prettier

[Prettier](https://prettier.io/docs/options#prose-wrap) does this too. Its `proseWrap` option takes three values: `preserve`, the default, leaves prose as written; `always` reflows it to the print width; and `never` joins each paragraph onto one line, which is the transform this tool exists for. On ordinary prose — no badge block, no ignore marker — `prettier --prose-wrap never` and this hook return the same bytes.

If your repository already runs Prettier on Markdown and you are happy letting Prettier format those files, just set `proseWrap: never` in your Prettier configuration — there is no need to add a second tool for a job Prettier already does.

If your repository does *not* run Prettier, installing it just for Markdown formatting forces you to set up Node.js. This tool eliminates that overhead entirely: the action provisions nothing, neither implementation needs Node, and neither has a dependency beyond its own standard library.

This tool differs from Prettier on non-prose lines. Prettier parses the document to a tree and has no notion of a line inside a paragraph, so whatever its parser puts in one paragraph it joins: the run of shield links at the top of a readme folds onto a single line, `**Date:**` and `**Status:**` label rows run together, and `Alex:` and `Sam:` speaker turns become one sentence-shaped blob. This tool reads a line at a time and asks what each line looks like, so those keep their lines while the prose around them joins — [What it leaves alone](#what-it-leaves-alone) is the whole list, and [Known limitations](#known-limitations) is where a shape test is coarser than a parser and this tool is the worse of the two. Line endings are the other standing difference: Prettier's [`endOfLine`](https://prettier.io/docs/options#end-of-line) defaults to `lf` and rewrites a CRLF file on the way through unless it is set to `auto`, whereas this tool has no such option and returns the endings it was given.

Most of those differences do not change what a reader sees. A Markdown file renders a soft break as a space, so a folded badge block and a stacked one produce the same page, and what the fold costs is the diff: one badge per line makes adding a badge a one-line change, and one long line makes it a rewrite of the longest line in the file. Where the difference does reach a reader is where a soft break becomes `<br>` — a GitHub issue, a pull request body, a comment — and there a folded label block puts every field on one line. One case reaches an ordinary file as well: GitHub renders a `> [!NOTE]` callout only while the marker is alone on its line, so joining it leaves a blockquote whose first words are the literal `[!NOTE]`.

Conversely, CommonMark ends a raw HTML block opened by a tag like `<blockquote>` at the next blank line rather than at its closing tag, so Prettier joins nothing after that tag, while this tool closes the block there and unwraps the prose beneath it. Prettier is the more literal reading of the specification there, and it is the only case in the corpus where it joins fewer lines than this tool does.

As [noted below](#a-run-of-paragraphs-by-comment-pair), this tool's ignore directives take their names from Prettier's: `<!-- prettier-ignore -->` covers what comes after it, while `<!-- prettier-ignore-start -->` and its partner tag `<!-- prettier-ignore-end -->` enclose an entire region.

Much of the apparent difference between the two mechanisms comes down to the marker's name. If you replace `unwrap-ignore` with `prettier-ignore` in the corpus cases whose marker Prettier acts on once it is renamed, nearly all of them align. If left as `unwrap-ignore`, almost none do, because Prettier treats a directive it does not know as an ordinary comment.

**Prettier builds a region only out of markers that are direct children of the document.** A matched `prettier-ignore-start` and `prettier-ignore-end` pair inside a blockquote or a list item builds no region at all, so it exempts nothing and says nothing about it. Here the blockquote markers and the indentation come off before the match, so a pair covers what it encloses wherever it is written.

**Prettier's single directive exempts the whole node after it**, so one above a list covers every item in that list, where `<!-- unwrap-ignore -->` covers the next paragraph and is spent on the first item. Neither unit is the right one in general — a node is the larger promise and a paragraph the smaller — and they differ most where the block after the marker has parts.

[docs/notebooks/prettier-parity/prettier-parity.ipynb](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/notebooks/prettier-parity/prettier-parity.ipynb) measures all of this over the conformance corpus, as written and after the rename, against the Prettier version this repository pins rather than one somebody checked once. [docs/notebooks/benchmarks/benchmarks.ipynb](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/notebooks/benchmarks/benchmarks.ipynb) times that Prettier against both implementations, on documents all three return as the same bytes and through `pre-commit`. Running both is possible, and it is the case [As a pre-commit hook](#as-a-pre-commit-hook) covers for any other writer: take a `-check` id and leave the file to Prettier, or keep Prettier off Markdown entirely, which is what this repository does and what [.prettierignore](https://github.com/michen00/markdown-prose-hooks/blob/main/.prettierignore) explains.

## Using it

Before turning it on, check what else in your repository enforces a line length on Markdown: a rule that wraps prose and a hook that unwraps it will each undo the other on every run. In [markdownlint](https://github.com/DavidAnson/markdownlint/blob/main/doc/md013.md), that rule is `line-length`, which this repository sets to `false`. In [Prettier](https://prettier.io/docs/options#prose-wrap), `proseWrap` leaves prose alone at its default of `preserve` and reflows it to the print width when set to `always` — its third setting, `never`, is the one [Overlap with Prettier](#overlap-with-prettier) above covers, and is not a rule to turn off. In [remark-lint](https://github.com/remarkjs/remark-lint/tree/main/packages/remark-lint-maximum-line-length), the rule is `maximum-line-length`.

### As a pre-commit hook

Add to `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/michen00/markdown-prose-hooks-py
    rev: v0.5.4 # Use the latest version
    hooks:
      # Pick one. The first rewrites the file; the second only reports.
      - id: unwrap-markdown-prose-py
      # - id: unwrap-markdown-prose-py-check
```

Then:

```bash
pre-commit install
```

Each implementation is served by a repository carrying only itself — [markdown-prose-hooks-py](https://github.com/michen00/markdown-prose-hooks-py) and [markdown-prose-hooks-rs](https://github.com/michen00/markdown-prose-hooks-rs) — so this clones one of them rather than both plus the corpus that specifies them. For the Python pair, use the first of those and the `-py` ids; for the Rust pair, use the second of those and the `-rs` ids. The two are generated from this one on every release and hold the same version tags. A version tag is frozen on all three repositories — a ruleset refuses to move or delete one, for every actor including the release flow that created it — so a `rev:` you pin resolves to the same tree for as long as that mirror repository exists, and following a newer release means changing the pin rather than waiting for the tag to change under you.

Four hook ids ship, two per implementation:

| id | behavior |
| -- | -- |
| `unwrap-markdown-prose-py` | Rewrites files in place. `pre-commit` fails the run when a file changed, so the commit stops with the rewrite sitting unstaged in the working tree. Stage it and commit again. |
| `unwrap-markdown-prose-py-check` | Reports without rewriting, and exits non-zero if anything would change. |
| `unwrap-markdown-prose-rs` | The Rust implementation of the same rewrite. |
| `unwrap-markdown-prose-rs-check` | The Rust implementation of the same check. |

**Which pair to use depends on whether cargo is already installed.**

- **No cargo:** use `-py`. A `language: rust` hook builds from source, so `pre-commit` downloads and installs a whole Rust toolchain before it can check the first commit. That cost is far larger than anything the choice saves.
- **cargo already installed:** use `-rs`. Building the Rust hook costs about the same as creating a virtual environment and installing the Python one, but the Rust program is faster every time it runs.
- **A large repository, or `--all-files` over thousands of files:** use `-rs`. This is where a run saves the most time, even though the multiple between them is smaller than for a single file: startup is most of a one-file run, and the per-file cost is most of a sweep.
- **No Python at all:** use `-rs`. It is a single executable with no runtime to install.

**Which of the two ids to use depends on whether anything else already writes your Markdown.**

Where nothing else does, take the rewriting id and let the hook hold the convention. Where something already does — `markdownlint --fix`, Prettier with `proseWrap: always`, or an automation that reflows prose in CI — there is a writer already, and two of them competing for the same lines never converge: each run undoes the last and reports "files were modified by this hook" forever. Take the `-check` id there and leave the file to the writer that owns it:

```yaml
repos:
  - repo: https://github.com/michen00/markdown-prose-hooks-py
    rev: v0.5.4 # Use the latest version
    hooks:
      - id: unwrap-markdown-prose-py-check
```

It reports the files that carry manual line breaks and exits non-zero, so the convention is still gated, and the edit is somebody else's to make. Prettier at `proseWrap: never` is the one writer that argument does not cover, because where the two differ, it has nearly always joined more of the same document rather than undone this hook, and [Overlap with Prettier](#overlap-with-prettier) is about which lines are left to contend over.

#### Alongside `trailing-whitespace`

[`trailing-whitespace`](https://github.com/pre-commit/pre-commit-hooks#trailing-whitespace) trims the end of every line it is given, and two trailing spaces are how a hard break is written. Run both hooks with it unconfigured and the marker goes first, so this hook sees an unmarked line break and joins the line. Its `--markdown-linebreak-ext` flag exempts the extensions it names:

```yaml
- id: trailing-whitespace
  args: [--markdown-linebreak-ext=md]
```

Add any other extension your Markdown uses, or `*` to treat every file as Markdown.

### As a GitHub Action

```yaml
- uses: actions/checkout@v7
- uses: michen00/markdown-prose-hooks@v0.5.4
  with:
    write: 'false'
    fail-on-change: 'true'
```

It is listed on [GitHub Marketplace](https://github.com/marketplace/actions/unwrap-markdown-prose), which is where the workflow editor's action picker finds it.

`@v0` is also a tag, moved by the release flow to the newest `0.x` release, for a workflow that follows new releases without changing a pin. It is the only tag here that moves, and every `vX.Y.Z` is frozen, as above. That is the only difference between them.

If `paths` is omitted, the action inspects all tracked Markdown files by running `git ls-files` in the workspace. This makes the preceding checkout step essential. Without a checked-out repository, no tracked files are found and the step exits with code 0, so a check like `fail-on-change: 'true'` passes while inspecting nothing. The action picks the implementation itself, and the `implementation` input overrides that choice rather than being set routinely.

The binary it runs is checked against the release's `SHA256SUMS` first, and a digest that disagrees stops the run instead of falling back. The fallback is `pip install`, which is also what `implementation: 'python'` selects outright.

| input | default | effect |
| -- | -- | -- |
| `paths` | every tracked Markdown file | Space-separated files or globs. |
| `write` | `'false'` | Rewrite files in the workspace. |
| `fail-on-change` | `'true'` | Exit non-zero when anything would change. |
| `annotate` | `'true'` | Annotations and a job-summary table. |
| `implementation` | `'auto'` | `auto`, `rust` or `python`. `rust` makes a missing binary an error instead of a fallback. |
| `python-version` | `'3.13'` | Interpreter for the fallback path, and only there. |

The action also exposes a `changed` output, which is what the recipe below branches on, and an `implementation` output naming the build that ran.

By default, the step annotates each offending file and writes a table to the job summary, so a failure names the files and counts the paragraphs and line breaks in each rather than only saying something is wrong. Annotations need no token permissions, which is what makes them work the same on a pull request from a fork. Set `annotate: 'false'` to turn both off.

#### Fixing instead of failing

The action never commits, pushes, or opens a pull request — it reports, and leaves the writing to a step you control. For a branch in your own repository, that step is short:

```yaml
permissions:
  contents: write

steps:
  - uses: actions/checkout@v7
  - uses: michen00/markdown-prose-hooks@v0.5.4
    id: unwrap
    with:
      write: 'true'
      fail-on-change: 'false'
  - if: steps.unwrap.outputs.changed == 'true'
    run: |
      git config user.name 'github-actions[bot]'
      git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
      git commit --all --message 'style: unwrap Markdown prose'
      git push
```

**This works on branches in your own repository and not on pull requests from forks**, and that is GitHub's design rather than a gap here: a fork's `GITHUB_TOKEN` is read-only whatever the workflow's `permissions:` block asks for, because the pull request contains code nobody has reviewed yet. The usual workaround, `pull_request_target`, hands a writable token to a job that then checks out that unreviewed code, and is a well-known way to give away write access.

The safe shape for forks splits the work in two, and both halves ship here as reusable workflows. The job triggered by `pull_request` runs with the read-only token a fork gets and leaves the patch behind as an artifact. A second workflow triggered by `workflow_run` — defined on your default branch, so you wrote it rather than the contributor — has the permission to post it, checks out nothing, and treats that artifact as data all the way through. Wiring it takes two files.

```yaml
# .github/workflows/prose.yml — runs on the pull request and writes nothing
name: Prose
on: [pull_request]
permissions:
  contents: read
jobs:
  propose:
    uses: michen00/markdown-prose-hooks/.github/workflows/unwrap-propose.yml@v0.5.4
```

```yaml
# .github/workflows/prose-comment.yml — has to be on your default branch
name: Prose comment
on:
  workflow_run:
    workflows: [Prose] # the `name:` of the file above, never the reusable one
    types: [completed]
jobs:
  comment:
    if: github.event.workflow_run.event == 'pull_request'
    permissions:
      actions: read
      pull-requests: write
    uses: michen00/markdown-prose-hooks/.github/workflows/unwrap-comment.yml@v0.5.4
```

The contributor then gets one comment, edited in place on every push rather than added to, naming the files, the single command that fixes them, and the patch folded underneath. `workflow_run` matches the **caller's** `name:` and never the reusable file. It fires only for a copy of the workflow already on your default branch, and it does not appear among the pull request's own checks.

The proposing half exposes a `changed` output — `"true"` when any file changed or would change — and a job with `needs:` on your calling job can read it.

`annotate` is the fork-safe signal that needs no second file at all. It costs no permissions, so it reaches a fork's pull request on its own, and it stays on underneath the pair.

### On a pull request body

A pull request body is prose, and GitHub renders it with a line break for every newline. An author who hard-wrapped it in an editor or a shell heredoc has published the ragged result to every reader. A file has a different problem: a manual break there renders as a space and costs a reflowed diff.

One reusable workflow reports it. It posts a single comment carrying the tidied body and the command that produces it, edited in place on every push and withdrawn once the body is clean.

```yaml
# .github/workflows/prose-body.yml
name: Prose body
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]
jobs:
  report:
    permissions:
      pull-requests: write
    uses: michen00/markdown-prose-hooks/.github/workflows/unwrap-pr-body-check.yml@v0.5.4
```

`edited` is the type that matters here and it is not in the default set, which is `opened`, `synchronize` and `reopened`. Editing a body fires `edited` alone. Without it, an author who does what the comment asks — replacing the body with the tidied text — produces no run, and the report stands on a body that is now clean until the next push to the branch.

| input | default | effect |
| -- | -- | -- |
| `comment` | `true` | Post the tidied body. |
| `fail-on-wrapped` | `false` | Fail the check when the body is wrapped. |
| `targets` | `'body'` | The only value it accepts; review comments are out of scope. |
| `implementation` | `'auto'` | `auto`, `rust` or `python`. |
| `python-version` | `'3.13'` | Interpreter for the fallback path, and only there. |

The check appears in the pull request's checks whether or not it fails, because a workflow run contributes an entry for each of its jobs. `fail-on-wrapped` decides what that entry concludes, not whether it exists, which is why the job is named `report`. A consumer can make it a required context while leaving the input unset, and a green entry then says the workflow reported rather than that the body needed nothing. The run lists a second entry, `transform`, which runs the action holding no permissions and hands its result to `report`; `report` fails when `transform` does, so the entry to require is still `report`.

`pull_request` covers pull requests from branches in your own repository. It cannot comment on one from a fork, because a fork's `GITHUB_TOKEN` is read-only whatever the caller's `permissions:` block asks for, which is the same constraint the propose and comment pair above exists for. Use `pull_request_target` for fork coverage; the workflow accepts either. Where the comment cannot be posted, the report goes to the job summary and the refusal does not fail the check, because a body nobody can comment on is not a reason to fail a pull request.

The job that comments declares no permissions of its own, and the scope belongs on your calling job as above. Only the comment needs one, and the job that runs the action declares an empty set, so it never holds the scope you grant. `comment: false` does more than suppress the comment: it looks for a report an earlier run posted and deletes one it finds, so turning comments off withdraws the report rather than leaving it behind. Where the token can do neither, the run says so and the refusal does not fail the check.

With `comment: false` and `fail-on-wrapped` left off, nothing visible carries the verdict: the check entry is green either way and no summary is written. The `wrapped` output carries it — `"true"`, `"false"`, or empty where the run reached none, as when a bot's body is skipped — and a job with `needs:` on your calling job can read it.

A pull request opened by a bot is skipped, and so is an empty body. A bot's body comes from a template the pull request cannot change, so a report on one would return unchanged on every pull request that bot opens.

A second reusable workflow rewrites the body instead of reporting it. It runs when a pull request opens, reopens or is marked ready for review. Running it on every push would overwrite what the author had typed since.

```yaml
# .github/workflows/prose-body-write.yml — has to be on your default branch
name: Prose body write
on:
  pull_request_target:
    types: [opened, reopened, ready_for_review]
jobs:
  edit:
    permissions:
      pull-requests: write
    uses: michen00/markdown-prose-hooks/.github/workflows/unwrap-pr-body.yml@v0.5.4
```

It runs the action in a `transform` job holding no permissions, and writes from an `edit` job that runs no action. It takes `targets`, `implementation` and `python-version`, and neither `comment` nor `fail-on-wrapped`. It exposes a `rewritten` output — `"true"` when the run rewrote the body and `"false"` when it did not — and a job with `needs:` on your calling job can read it.

This writes the change rather than suggesting it, and it cannot tell a deliberate break from a wrapped one. In a file, that guess has evidence: an author who wanted the break would have typed a hard-break marker, and none is there. A body needs no marker, so the guess has no evidence, and a break you meant to keep can be joined. The report is the default for that reason.

`pull_request_target` is the only trigger it accepts, and a call from `pull_request` fails the run. Under `pull_request`, the workflow file comes from the pull request itself, and that file is what grants the token, so anyone who can push a branch would get write access. Because `pull_request_target` reads the workflow from your default branch, a pull request cannot try it out: merge it first.

A draft is not edited. The `ready_for_review` type above is what runs the edit when the author marks it ready. Where the two halves divide the events as below, the report reaches a draft on its first push or body edit, and a draft marked ready without either is rewritten rather than reported. A bot's pull request and an empty body are skipped here too, and so is a body the author edits while the run is queued: the rewrite sends a whole body, so writing it would drop what they typed in between.

Give the two halves different trigger types. The edit uses `opened`, `reopened` and `ready_for_review` as above. Narrow the report to `synchronize` and `edited`, dropping the `opened` and `reopened` that its own example above carries. Sharing an event fires both at once, and the report then describes a body the edit is about to replace. After a rewrite, the edit deletes any report it finds. The reporting half cannot do that itself: GitHub starts no workflow run for an event caused by its own `GITHUB_TOKEN`, so nothing tells it the body has changed.

To keep a line break, put an `<!-- unwrap-ignore -->` comment on the line above the paragraph that needs it. Neither hard-break syntax is needed on a body, which already renders a bare newline as a break, and the [comment survives every whitespace gate](#one-paragraph-by-comment) that the two spaces do not.

### As a command

Both implementations are published under the one name `markdown-prose-hooks`, on [PyPI](https://pypi.org/project/markdown-prose-hooks/) and on [crates.io](https://crates.io/crates/markdown-prose-hooks).

```bash
pipx install markdown-prose-hooks   # the -py implementation
unwrap-markdown-prose-py docs/*.md --write
```

```bash
cargo install markdown-prose-hooks  # the -rs implementation
unwrap-markdown-prose-rs docs/*.md --write
```

The two binaries are named apart on purpose: installing both leaves each reachable rather than having one shadow the other on `PATH`.

```text
unwrap-markdown-prose-py [paths ... | -] [--files-from FILE] [--ignore-file PATH]
                         [--exclude GLOB] [--write] [--json] [--fail-on-change]
```

| flag | effect |
| -- | -- |
| `--write` | Rewrite files in place instead of only reporting. |
| `--json` | Emit a machine-readable summary on stdout. |
| `--fail-on-change` | Exit non-zero when any file changed or would change. |
| `--files-from` | Read additional newline-delimited paths from a file. |
| `--ignore-file` | Read ignore patterns from this file instead of `./.unwrapignore`. |
| `--exclude` | Skip paths matching a glob. Repeatable; applied after the ignore file. |

Directories are not expanded — pass files. `git ls-files '*.md'` is the usual source.

A lone `-` in place of a path reads one document from standard input and writes the unwrapped document to stdout. Line endings survive the pipe: a document that arrives with CRLF leaves with it. The pipe carries one document and stdout carries the result, so there is nowhere to put a second input or a report beside it, and `--write`, `--json`, another path and `--files-from` are each refused rather than ignored. A `-` inside a `--files-from` list is refused too, so the name means the pipe wherever it appears. A file genuinely named `-` is still reachable, spelled `./-`, as an argument and in a list alike.

## Ignoring files and paragraphs

### Whole files, by path

A `.unwrapignore` in the working directory lists paths this tool should leave alone, and `--exclude GLOB` adds more from the command line. Both filter the file list however it was produced — named arguments, `--files-from`, or a future directory walk. `pre-commit` passes filenames explicitly, so a tool that honored exclusions only during its own discovery would ignore them exactly where they are most used. An excluded file is skipped silently, and cannot trip `--fail-on-change`, because exclusion is a statement about scope rather than an error.

This is deliberately not `pre-commit`'s `exclude:` key. That key reaches one of the three ways this tool is invoked, so a repository configuring exclusions there gets nothing from the GitHub Action and nothing from the CLI. Exclusion belongs to the tool.

The pattern syntax is a small subset of gitignore's:

| syntax | meaning |
| -- | -- |
| `#` | Comment. A blank line is skipped too. |
| `*` | Any run of characters within one path component, including none. |
| `?` | Exactly one character within one path component. |
| `**` | Zero or more whole path components — the only wildcard crossing a `/`. |
| `/` leading | Anchors the pattern to the top level of the path as given, wherever the ignore file itself sits. |
| `/` trailing | Restricts the pattern to directories, so `build/` covers `build/x.md`. |
| `!` leading | Negates. The last matching pattern wins. |
| `\` | Escapes a leading `#` or `!`, or a trailing space. |

Character classes are not supported. One rule differs from gitignore on purpose: **only a leading slash anchors**. Gitignore also anchors any pattern containing a non-trailing slash, which makes `docs/note.md` mean two different things depending on where the slash falls. Here, it matches at any depth, so a reader has one rule to remember instead of two.

Every one of these is pinned by a case in `corpus/cli/`, which is what both implementations answer to. The escaped trailing space is the exception: Windows cannot create a file whose name ends in a space, so no fixture can hold the case.

### One paragraph, by comment

Some line breaks are deliberate, and `<!-- unwrap-ignore -->` on a line of its own says so about the paragraph after it:

```markdown
<!-- unwrap-ignore -->
The break after this line is
the whole point of the paragraph.
```

It covers one paragraph and is spent by anything else. A blank line between the comment and the paragraph is allowed; a heading, a fence, or any other content in between spends the directive, and the paragraph then unwraps as usual. The other option was to keep the directive active until some later paragraph, and that would let a stray directive exempt text nobody meant to protect. A directive that visibly does nothing is the better failure.

The match is exact and it is on the whole of what the comment holds, so a comment carrying more than the one word is prose about the tool rather than an instruction to it. That is the first of three clauses, and where the comment ends is the second rather than no part of the rule: a comment that opens on one line and closes on a later one is the directive when everything between the delimiters is the word and nothing else, and when the closing delimiter ends its line. Text after that delimiter makes it a sentence that happens to close a comment, which is what the one-line form rejects for the same reason and what prettier joins too, measured. The third clause is about quote depth and is a paragraph below. Inside them the form below says exactly what the one-line form says, blank lines inside it included, and it was the one shape where this tool silently lost a break an author had marked.

```markdown
<!--
unwrap-ignore
-->
The break after this line is
the whole point of the paragraph.
```

One inside a fenced code block is inert, which is what lets this section print it, and so is one inside front matter or inside another comment — a comment nested in a comment is content the outer one carries, which is not the bare word. A quoted fence and a quoted HTML block make it inert the same way, at whatever depth they are written at. Blockquote markers come off every line of the comment, the whole stack of them rather than one level at a time, so `> <!-- unwrap-ignore -->` and its multi-line form both exempt the quoted paragraph from inside the quote rather than from outside the block it governs, and both keep governing the paragraph below them however deeply the comment itself is quoted — two and three levels down carry cases, and four answers the same way, measured, in both forms and over an unquoted paragraph. How deeply the *paragraph* is quoted is a separate question with a blunter answer: prose two or more quote levels deep is not joined here at all, with a directive above it or without one, so a directive written at that depth changes no answer and the case pinning this says so rather than appearing to pin the directive. Every line the comment covers has to carry the same number of those markers: one opening at `>` and carrying on at `>>` is not a directive, because a comment whose depth wanders part-way is not one comment's worth of content, and taking off whatever each line happened to carry would exempt a paragraph nobody marked. It is the count and not the characters, so a comment written `>>` on one line, `> >` on the next and `>  >` on the last is one comment at one depth. The directive is unscoped, where prettier's marker is a sibling in the tree it sits in: this one exempts the next paragraph in whatever container that paragraph turns out to be in, so `> <!-- unwrap-ignore -->` above an unquoted paragraph exempts it and prettier joins the same paragraph, measured. That is the other place the two tools part, and it parts the other way from the one above.

This governs one paragraph where `.unwrapignore` and `--exclude` above govern whole files, and like them it reaches all three ways of running the tool, because it travels in the document rather than in anyone's configuration. For a run of paragraphs there is the marker pair below. A directive on a list-marker line is not one — though an indented comment inside a list item ends that item's paragraph wherever it appears, whatever the comment says.

### A run of paragraphs, by comment pair

Where several paragraphs in a row are written the way they are on purpose, `<!-- unwrap-ignore-start -->` and `<!-- unwrap-ignore-end -->` exempt everything between them:

```markdown
<!-- unwrap-ignore-start -->

Roses are red,
violets are blue.

This tool joins prose,
and it would join this too.

<!-- unwrap-ignore-end -->
```

The names follow `prettier-ignore-start` and its partner, so a reader who knows that pair knows this one. Both markers are matched the same way the single directive is — exactly, on the whole of what the comment holds, with the closing delimiter ending its line and the whole blockquote stack off every line of it — so both may be written across a multi-line comment too, and a region opened one way is closed the other. Both are inert inside a fenced code block — a quoted one included, however deep the quote — inside front matter, and inside a comment carrying anything besides the marker, which is what lets this section print them. A region suspends the transform rather than narrowing it, so a wrapped list item or blockquote inside one is left as written too, and neither count moves, so `--fail-on-change` passes a file whose only prose is exempt.

**A missing closing marker exempts the rest of the file**, and the command reports it, naming the file and the line the region opened on. Prettier exempts nothing in that case. This tool goes the other way, because the two failures are not equal: exempting too much declines to improve a file, while exempting too little joins lines somebody marked as unjoinable. The report is what keeps the wider exemption from being silent — nothing changed, so a check would otherwise pass while the file quietly stopped being processed. It is a warning and not an error, and the exit code is unchanged, because a document missing one marker still renders correctly.

**A second opening marker inside a region does nothing**, and one closing marker ends the region however many openings came before it. The markers are a switch rather than a counter, which is what `prettier`, `markdownlint` and `ruff` all do with their equivalents. A counter would turn one missing inner marker into an exemption reaching the end of the file.

**A closing marker with no region open does nothing.** One left behind by an edit that removed its partner is not worth an error.

## How it works

### What it leaves alone

The conservative boundary is the feature. Every one of these is left exactly as written:

- Fenced code blocks, including tilde fences and nested longer fences
- YAML and TOML front matter
- GFM tables, including their rows without a pipe, and any line carrying a pipe outside an inline code span
- List structure: markers, nesting, indentation, and single-letter enumerators (`a.`, `b)`) as whole lines
- Blockquote shape, including quoted fences, quoted HTML, and quoted text that starts out indented past the marker, such as the wrapped lines of a list item in a quote
- Hard breaks (two trailing spaces, or a backslash)
- Link reference definitions and runs of link-only lines (badge blocks)
- Label rows — `**Date:** ...` / `**Status:** ...` — which GFM renders as separate lines
- Speaker turns, and whole files that look like transcripts
- HTML blocks and raw-text elements
- The file's original line endings: `\r\n` and `\r` survive a rewrite
- Any paragraph an `<!-- unwrap-ignore -->` comment claims, covered in [One paragraph, by comment](#one-paragraph-by-comment), and any run of paragraphs inside a [marker pair](#a-run-of-paragraphs-by-comment-pair)

Four of those are about shape rather than about every line. Outside a quote, prose wrapped inside a `-` or `1.` item joins at the indentation its marker implies. In a quote, prose that opens right after the quote marker joins behind it. What the tool preserves in both is the container, not the line breaks within it. A label row and an inline speaker turn keep their own line while a value wrapped underneath joins onto it, so what survives there is the row rather than the breaks inside it — a whole file that reads as a transcript is a different matter and is skipped untouched. A single-letter enumerator is structural, so those lines do stay as written.

The two hard-break syntaxes are not interchangeable outside this tool. Every renderer treats two trailing spaces as a break, but ordinary tooling deletes them and treats the deletion as a cleanup rather than an error, so a break can lose its marker and be joined by the next run. A backslash survives that tooling and can be read in the source, but it is a CommonMark addition rather than original Markdown syntax, and Python-Markdown [does not implement CommonMark](https://python-markdown.github.io/#goals), so it renders the backslash literally and no break at all. [Alongside `trailing-whitespace`](#alongside-trailing-whitespace) covers the hook here that removes them, and the flag that stops it.

### Known limitations

A **bare** pipe in running prose is treated as table syntax, so the line carrying it is left as written and the prose on either side of it joins separately. This is deliberate. The line may belong to a table that GitHub does not recognize, such as one without a delimiter row, and corrupting a table is a worse outcome than declining to join a line. A pipe inside an inline code span does **not** block unwrapping — code spans are masked before the test.

GitHub reads every line directly below a table as one more row, with or without a pipe, up to a blank line or the start of another block. Prose there is therefore left as written, and a blank line above it lets it join. The same goes for some places where GitHub reads no row, such as directly below a quote or a list item that ends in a table, in a quote directly below a table, and below a delimiter row with another number of cells than its header row.

An inline code span opened on one line and closed on the next is not recognized, since the matcher works a line at a time.

When a list item ends before the code fence inside it closes, every line below stays as written until a quote around the item ends, because a renderer and the author can disagree about which of them are code. The usual cause is a closing fence at the margin. Indent it to match the item, and the prose below unwraps.

A renderer can read a code fence directly below an HTML tag as HTML, where its author means a fence. A line that is code in either reading stays as written, so prose further down can stay wrapped. A blank line between the tag and the fence settles it.

## Documentation [![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/michen00/markdown-prose-hooks)

- [Releases](https://github.com/michen00/markdown-prose-hooks/releases) — what changed in each version
- [CONTRIBUTING.md](https://github.com/michen00/markdown-prose-hooks/blob/main/CONTRIBUTING.md) — setup, the check gate, the version floor, and the release flow
- [SECURITY.md](https://github.com/michen00/markdown-prose-hooks/blob/main/SECURITY.md) — supported versions, reporting a vulnerability, and what to check about a release before you run it
- [corpus/README.md](https://github.com/michen00/markdown-prose-hooks/blob/main/corpus/README.md) — the conformance corpus, which is the specification both implementations answer to
- [docs/design/rust-port.md](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/design/rust-port.md) — why there is a second implementation, and how it is decomposed
- [docs/design/unwrap-pr-body.md](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/design/unwrap-pr-body.md) — why a pull request body is a different surface from a file, and what measuring real bodies settles
- [docs/notebooks/benchmarks/benchmarks.ipynb](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/notebooks/benchmarks/benchmarks.ipynb) — what each implementation costs to install and to run, and how long Prettier takes on the same documents
- [docs/notebooks/prettier-parity/prettier-parity.ipynb](https://github.com/michen00/markdown-prose-hooks/blob/main/docs/notebooks/prettier-parity/prettier-parity.ipynb) — where this tool and `prettier --prose-wrap never` agree, and every case where they do not
