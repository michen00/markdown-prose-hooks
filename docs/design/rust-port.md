# Rust port design

A second implementation of the unwrap, in Rust, answering to the same conformance corpus as the Python one. Both are maintained; neither is a throwaway.

This record shows how decisions were made step by step, rather than just the final outcome. Old arguments sit next to the new ones that replaced them, and each decision shows the exact measurements used when it was made.

## Contents

- [Why](#why)
- [Constraints established by measurement](#constraints-established-by-measurement)
- [Decisions](#decisions)
  - [Zero dependencies](#zero-dependencies)
  - [Parity means matching Python, not matching CommonMark](#parity-means-matching-python-not-matching-commonmark)
  - [The naming is symmetric](#the-naming-is-symmetric)
  - [The symmetry stops at the Action: one, not two](#the-symmetry-stops-at-the-action-one-not-two)
  - [Ignore configuration is first class](#ignore-configuration-is-first-class)
  - [The Python floor is pegged to pre-commit's](#the-python-floor-is-pegged-to-pre-commits)
  - [Publishing, and the mirror repositories](#publishing-and-the-mirror-repositories)
- [Layout](#layout)
- [Modules](#modules)
- [Known hazards](#known-hazards)
- [Four specification changes the port found](#four-specification-changes-the-port-found)
- [The fifth specification change, which an accepted divergence had been standing in for](#the-fifth-specification-change-which-an-accepted-divergence-had-been-standing-in-for)
- [Parity architecture](#parity-architecture)
  - [The CLI tier's format](#the-cli-tiers-format)
  - [The parity boundary](#the-parity-boundary)
- [Error handling](#error-handling)
- [CI](#ci)
- [Sequence](#sequence)
- [Shipping, and the three channels](#shipping-and-the-three-channels)
- [Roadmap, and the one non-goal](#roadmap-and-the-one-non-goal)

## Why

Two reasons, and they are different in kind. The first is that the corpus was written to be a language-neutral specification and has never been tested as one — a spec with a single implementation is a description of that implementation wearing a spec's clothes. A second implementation is the only thing that proves the corpus says what it means. The second reason is learning Rust, which argues for writing more of it by hand rather than less.

Those two reasons point the same direction more often than not, and where they conflict this document says which one wins.

## Constraints established by measurement

These were verified against the installed `pre-commit` 4.6.0 and the local toolchain rather than assumed, because each one decides part of the design.

**Both manifests must sit at the repository root.** `pre-commit` installs a `language: python` hook with `python -mpip install .` and a `language: rust` hook with `cargo install --bins --root <env> --path .`, both run with `cwd` set to the repository root. Moving `pyproject.toml` into a `python/` directory would break the existing hook, and `Cargo.toml` cannot live in `rust/`. This turns out to cost nothing at all: with both manifests at the root, both languages simply share `src/` and `tests/`, and every Cargo target is autodiscovered.

**One pattern constant cannot be a regex in Rust.** A scan of every one of them found a single exception, using constructs the `regex` crate excludes by design: `_SUB_CODE_SPAN`, which needs both a backreference and a negative lookahead. It must be hand-written whatever else is decided.

**Dependencies are expensive for consumers.** A crate with `regex = "1"` compiles ten crates in 6.6 s; an empty crate compiles one in 0.12 s. `pre-commit` does not pass `--locked`, so a consumer does not even get lockfile-pinned versions in exchange.

**A lib-only crate cannot back a mirror repository.** `cargo install --bins --path .` on a crate with no binary fails with `error: no packages found with binaries or examples`, and `pre-commit` always installs the hook repository's own crate.

## Decisions

### Zero dependencies

The Rust crate takes no dependencies, matching the Python package's own promise. All the other pattern constants are mostly anchored, mostly literal matches that hand-write in a few lines each and run faster than a regex engine can dispatch; the exception above cannot use the crate anyway. Argument parsing is hand-written for the same reason.

This is the decision where learning and shipping agree. Hand-written scanners are where the Rust actually is — slices, `char_indices`, `strip_prefix`, exhaustive `match` — and they are also what keeps the hook cheap to install.

The cost is honest: the port stops being mechanical. With `regex` it would be a transliteration. Without it, every matcher is a small design problem, and the corpus is what makes that trade safe.

### Parity means matching Python, not matching CommonMark

`_SUB_CODE_SPAN` is an approximation. Against `` `a``` `` it matches `` `a` ``, closing on the first backtick of a three-run, where CommonMark requires a span opened with a one-backtick run to close on a run of exactly one. The corpus pins the Python's behavior, so the Rust scanner reproduces the approximation rather than correcting it.

Correcting it is a separate change to the specification, made in the corpus first and then in both implementations. Doing it silently inside the port turns a spec question into what looks like a Rust bug.

### The naming is symmetric

Hook ids become `unwrap-markdown-prose-py` and `unwrap-markdown-prose-rs`, each with a `-check` variant. The Rust binary is `unwrap-markdown-prose-rs`, distinct from the Python console script — otherwise `cargo install` shadows the Python one on `PATH` and the parity harness has no unambiguous way to name each.

The rename landed with the four ids, before the first tag. It was free at that point and is a breaking change from the first one: a consumer pinning a `rev` pins the ids at that rev, so an id that changes afterward breaks their configuration rather than theirs changing under them.

### The symmetry stops at the Action: one, not two

Four hook ids and one action is not an oversight, and the question is worth answering here because the shape of the hooks invites the opposite conclusion.

The hooks are split because the install cost differs per consumer and persists. `pre-commit` is itself a Python application, so a `language: python` hook reuses an interpreter every consumer of the framework already has; a `language: rust` hook runs `cargo install` from source into pre-commit's cache, and a consumer without cargo pays a full toolchain download before the first commit is checked. Which side of that a repository sits on is knowable only to that repository, so exposing both and recommending one is the honest arrangement.

None of that survives the move to a runner. The runner is provisioned fresh for every job, so nothing is already there in the sense that matters; a prebuilt binary under half a megabyte at the largest of the six targets installs faster than either toolchain provisions; and there is no cache persisting between runs for a from-source build to amortize against. The Rust path is not a trade in this channel, it is dominant — which is the same observation that makes rewriting `action.yml` worth doing at all.

So a second action would offer a choice that is strictly worse on one side, and — because the corpus guarantees both implementations emit the same bytes — carries no behavioral meaning on either. That is the worst kind of option: real maintenance cost, no information content. A repository's root `action.yml` is also the repository's action, so a second one needs a subdirectory that consumers have to know about, for nothing.

What the channel does need is a fallback rather than a choice. A runner on a platform with no published binary must still work, so the action detects and falls back to `pip install` of the Python package. An `implementation` input taking `auto`, `rust` or `python` sits on top of that, defaulting to `auto`: the explicit values exist for pinning behavior deliberately or for isolating a suspected divergence, not for routine use. The `python-version` input then governs only the Python path, and says so. All of it ships. `action.yml` resolves the input, downloads the binary for the runner's target, and declines to run one it cannot verify -- a manifest that is absent, or one that does not name the asset, is an uncovered platform and takes the fallback, while past that point a download that fails or a digest that disagrees is fatal, because the manifest named the asset and so a broken or tampered release is the remaining explanation. Step 14 below records the switch, which retired the `DEVIATION` comment that had named this paragraph as the shape it was waiting for.

### Ignore configuration is first class

Skipping files must work the same way no matter how the tool was reached. `pre-commit` offers a per-hook `exclude:` regex, but that covers exactly one of the three channels, and a repository configuring exclusions there gets nothing when the same files are processed through the Action or the CLI. Exclusion therefore belongs to the tool.

Two mechanisms, both language-neutral:

- **`.unwrapignore`**, a gitignore-style file read from the working directory, overridable with `--ignore-file PATH`
- **`--exclude GLOB`**, repeatable, applied after the file

Exclusion filters the file list however that list was produced — explicit arguments, `--files-from`, or directory discovery. This is what makes it invocation-independent: `pre-commit` passes filenames explicitly, so a tool that only honored exclusions during its own discovery would ignore them precisely where they are most used. An excluded file is skipped silently and does not trip `--fail-on-change`; exclusion is a statement about scope, not an error.

The format is a deliberately small subset of gitignore, because full fidelity across two hand-written implementations is a parity liability rather than a feature. Blank lines and `#` comments are skipped. `*` matches a run of non-separator characters, `**` matches across separators, `?` matches one non-separator character. A leading `/` anchors to the top level of the candidate path as it was given, not to the ignore file's own directory, which is what keeps the rule the same for an `--exclude` glob that has no ignore file behind it; without it a pattern matches at any depth. A trailing `/` restricts to directories. A leading `!` negates, and the last matching pattern wins. Character classes are excluded from the subset.

Nested per-directory ignore files are deferred. Git supports them, and supporting them means specifying precedence between levels in a way both implementations must agree on — worth doing deliberately later, not smuggled in now.

TOML was considered and rejected, on the same grounds `corpus/README.md` rejects YAML for the corpus, but for one reason rather than the two first offered. Rust's standard library has no TOML parser, so a TOML config file costs a dependency in Rust whatever Python does. That is sufficient on its own. The observation that `tomllib` arrived in 3.11 while this floor is 3.10 is true and irrelevant: raising the Python floor would not unlock TOML here, because the Rust side blocks it either way. A line-oriented glob file costs a few lines in any language.

### The Python floor is pegged to pre-commit's

The floor stays at 3.10, and stops being a judgment call: it tracks whatever `pre-commit` itself supports.

The mechanism makes this the right rule rather than a cautious one. `pre-commit` builds a `language: python` hook's environment from the interpreter `pre-commit` is running under — `get_default_version` reads `sys.version_info` of its own process — and `pre-commit` declares `Requires-Python: >=3.10`. A consumer running it under 3.10 therefore gets a 3.10 hook environment by default, and a hook requiring 3.11 fails to install for them. Anything below pre-commit's floor is unreachable; anything above it breaks consumers pre-commit still serves. The floor is checkable rather than arguable, and it moves on its own when pre-commit moves.

Raising it was considered and does not pay. 3.11 buys nothing this codebase uses, now that `tomllib` is known not to unlock TOML. 3.13 buys `Path.read_text(newline=...)`, which removes one `with` block at one call site, and costs 3.12 — the most widely deployed version at the time of writing. One nicer call site is not worth a supported version of reach for a tool that wants adoption.

There is also an answer now for a consumer stuck below the floor, which there was not before: the Rust hook needs no interpreter at all.

### Publishing, and the mirror repositories

Publishing to PyPI and to crates.io was worth doing on its own merits: `pip install`, `cargo install`, discoverability, and consumers not using `pre-commit` at all. `v0.0.1` published to both, each through Trusted Publishing, and no registry token is held as a repository secret.

**Two mirror repositories, one per implementation, and this repository stops serving hook ids when they land.** `markdown-prose-hooks-py` carries the two `-py` ids and the Python package; `markdown-prose-hooks-rs` carries the two `-rs` ids and a thin wrapper crate depending on the published crate, whose binary calls into that crate's library — a shape that works only because this design keeps `lib.rs` separate from the binary, and one that could not exist until there was a crate to depend on. `v0.0.1` published that crate, so what remains is the generator rather than the dependency.

Neither mirror publishes to a registry of its own. `pre-commit` resolves a hook repository's package by path in both languages, so an entry under either mirror name would serve no channel that `markdown-prose-hooks` does not already serve on both registries, and both would collide over the one binary name and the one import package the `entry:` lines require. What settles it is neither of those: publishing puts an irreversible act behind a generated commit, and being regenerable is the property the mirrors are designed around. `publish = false` in the `-rs` wrapper makes that a guarantee rather than an intention.

The measurement that decides it is what `pre-commit` downloads, and it is not what an earlier draft of this section assumed. `pre-commit` shallow-clones a hook repository at `--depth=1` for a tag rev, so history is not the cost and the tree at that rev is. That tree was 1224K when this was written, 1442K across 432 files when it was next measured, 1481K across 434 files on 2026-08-21, and 1560K across 612 files on 2026-09-03, of which 532 are corpus fixtures. The notebook and the corpus are what grew it, and every re-measurement so far has strengthened the same conclusion rather than weakening it. A Python shop pinning this repository takes 188K of Rust it will never read; a Rust shop takes the Python package and the same fixtures. The mirrors deliver 75K and 12K, built from this tree on the same date.

That earlier draft argued the opposite — defer, and one mirror rather than two — and both arguments are recorded here as errors, because the shape of each generalizes. The first answered *is the gain large?* when the question was *what does the gain cost?*; a lighter delivery is a gain, and forgoing one needs a sacrifice on the other side rather than a small numerator. The second held that a single mirror is less to keep in sync, which is a claim about our convenience wearing the clothes of a claim about the consumer's — and it still hands a Rust user the Python files, which is the one thing a mirror exists to prevent.

Retiring this repository's own `.pre-commit-hooks.yaml` is the part carrying an expiry date. `repo:` is a URL rather than a version, so a consumer who adopts this repository and later finds the ids gone has a configuration edit rather than a `rev` bump. While nobody is pinned that costs nothing, which is what the `0.0.x` series is for; after `v0.1.0` it is a breaking change to somebody real. The same reasoning that put the id rename before the first tag puts this before the first tag anybody is asked to trust.

The order is therefore forced rather than chosen, though the numbers along it are not. The first tag that publishes cleanly proves the release machinery, and is also the first moment a crate exists for the `-rs` mirror to depend on — that was `v0.0.1`, which reached both registries at the first attempt; the mirrors are then built and the next patch tag exercises them end to end; `v0.1.0` is the first tag anybody is pointed at, with the ids served only from the mirrors and this repository's manifest gone. How many `0.0.x` tags that takes is a question about how many attempts the machinery needs, and the `0.0.x` series exists so that the answer can be more than one; naming a number here would only produce a document that disagrees with the tags.

What this repository is afterward is then unambiguous: the specification, both implementations, the action, and the generator that produces the mirrors. The mirrors are generated on tag and never hand-edited, because a hook manifest maintained in two places is a manifest that eventually disagrees with itself.

The crate's `include` key is load-bearing for the `-rs` mirror rather than a tidiness measure. Without it, the crate ships the whole repository — hundreds of corpus fixtures, the Python package, the docs and the workflows, well over a megabyte — so a consumer who cloned a mirror that small would pull all of it down at `cargo install` time, and the mirror would have bought them nothing.

## Layout

```text
Cargo.toml                  no target tables: [package] with an include list, a release profile, a lints table
pyproject.toml              unchanged
.pre-commit-hooks.yaml      four ids when written; since deleted, two per mirror
corpus/cases/<slug>/        transform tier, 51 cases when written; more now
corpus/cli/<slug>/          CLI tier, new
src/                        lib.rs, bin/unwrap-markdown-prose-rs.rs, and the Rust modules
src/markdown_prose_hooks/   the Python package, unchanged
tests/                      both languages, cargo and pytest each seeing only their own
```

**The two languages share `src/` and `tests/`, and the payoff is a manifest with no paths in it.** Every target is autodiscovered: `src/lib.rs`, the modules it declares, the binary under `src/bin/`, and the integration tests under `tests/`. `Cargo.toml` needs no `[lib]`, no `[[bin]]`, no `[[test]]`, and no `autotests` key. A manifest that says nothing cannot say anything wrong.

The binary lives at `src/bin/unwrap-markdown-prose-rs.rs` rather than at `src/main.rs`, and that is what buys the bare manifest rather than a stylistic preference. An autodiscovered `src/main.rs` takes the *package* name, so it would build `markdown-prose-hooks` and the symmetric naming would need a `[[bin]]` block to override it. A file under `src/bin/` takes its own filename instead. Verified against the command `pre-commit` actually runs: `cargo install --bins --root <env> --path .` installs exactly `unwrap-markdown-prose-rs` and nothing else.

Both directions were verified rather than assumed, because the opposite was asserted first and turned out to be false. Cargo's target discovery is extension-scoped: it takes `lib.rs`, `main.rs`, and whatever they `mod`, and a sibling directory named `markdown_prose_hooks` is invisible to it. Hatchling's `packages = ["src/markdown_prose_hooks"]` names its directory explicitly, so a built wheel contains the three Python files and no `.rs` at all. In `tests/`, cargo sees one target and pytest sees one test.

The crowding argument does not survive contact with the actual file count. The Python package is `unwrap.py`, `__init__.py` and `__main__.py`, and it is one directory in `src/`; `ls src/` prints what sits beside it. A dozen Rust files beside one package directory is a normal `src/`, and separating them would buy tidiness at the cost of five manifest lines that can drift.

## Modules

The Python is one long module: `unwrap.py` was 1204 lines when this was written and is 1517 on 2026-09-03. That suits Python and does not suit learning Rust, so the port decomposes into units that can each be understood and tested alone.

| module | responsibility |
| -- | -- |
| `scan.rs` | the structural matchers: fence, blockquote and its prefix, list markers, setext, ATX heading, thematic break, link reference, HTML tag name, HTML block start, GFM alert |
| `code_span.rs` | the backreference matcher, alone, because it is the subtle one |
| `label.rs` | label, speaker, and bracketed-line classification |
| `links.rs` | link-only lines and link-block indexes |
| `container.rs` | the quotes and list items around a line, and the fence open in them |
| `table.rs` | the two rows that open a GFM table, and the lines that end it |
| `paragraph.rs` | the accumulator and the row-wise flush |
| `transcript.rs` | `is_transcript_like_markdown` |
| `ignore.rs` | the glob subset and the `.unwrapignore` reader |
| `cli.rs`, `bin/unwrap-markdown-prose-rs.rs` | argument parsing, file walking, exit codes |
| `fuzz.rs` | the seeded generator and its fragment bank, which `examples/fuzz.rs` drives |

`scan.rs` carries most of the learning: small `fn(&str) -> Option<_>` functions, each independently testable, none of them interesting enough to hide a bug in.

## Known hazards

Each of these was established by running the reference interpreter, and two of them correct an earlier draft of this section that named the wrong pattern.

**Character counts versus byte offsets.** The hazard is real and the example first given for it was not. `_MATCH_BARE_SPEAKER_HEADING` is `^[A-Z][a-zA-Z0-9_. -]{0,39}:$`, and `{0,39}` does count characters — but it counts them over an ASCII-only class, so a non-ASCII heading is rejected by the character class and never reaches the quantifier. `'A' + 'é' * 39 + ':'` does not match, and neither would a byte-counting port.

The one pattern that carried both halves was `_MATCH_TIMESTAMPED_SPEAKER_HEADING`, `^[A-Z][a-zA-Z0-9_.-]{0,19} \d{1,2}:\d{2}$`, whose counted quantifiers ranged over `\d` — Unicode `Nd` on a `str` pattern — so `MC ٠:١٥` and `MC १२:३३` both matched, and a Devanagari digit is three bytes to one character. The fourth specification change below removes it: with the digits narrowed to `[0-9]`, **every counted quantifier over a character class in this tool now ranges over an ASCII class**, which is what makes a byte-counting port safe rather than merely lucky. The remaining `{n,m}` quantifiers count *group repetitions* (`_MATCH_THEMATIC`, `_MATCH_STRICT_THEMATIC`, `_MATCH_SPEAKER_PREFIX`), which is not a character count in either language.

Character-versus-byte reasoning still applies where the port slices rather than counts, and one place is worth naming because the narrowing quietly fixed it too: `match_list_marker` returns `content_col` from `match.end()`, a character index. Its pattern is now ASCII throughout — a bounded run of ASCII spaces, then `[-+*]|[0-9]+[.)]`, then one to four ASCII spaces, or one where more follow — so the index is the same number either way. Before the narrowing it was not.

**`\s` is Unicode, and Rust's nearest equivalent is the wrong set.** `\s` and `str.strip()` share one definition of 29 code points, which is the Unicode `White_Space` property *plus* the four C0 separators `U+001C`–`U+001F`. Rust's `char::is_whitespace` omits those four, so `str::trim` is not `str.strip()` and must not be used to port it. Unlike `\d`, this set is stable: it is byte-identical on 3.10 and 3.13, so it is ported as written rather than narrowed.

**Line endings, and what counts as a line at all.** The tool exists partly to not rewrite CRLF into LF. `split_inclusive('\n')` keeps the terminator attached and slices without allocating, but the `\r` needs handling explicitly, and Windows is in the test matrix for this reason.

The larger trap is that `split_inclusive('\n')` and `str.splitlines(keepends=True)` are not the same function, which an earlier draft of this document assumed they were. `splitlines` breaks on eleven boundaries — `\n`, `\r`, `\r\n`, `\v`, `\f`, `U+001C`, `U+001D`, `U+001E`, `U+0085`, `U+2028`, `U+2029` — of which a `\n` splitter breaks on only two, `\n` itself and the `\n` inside `\r\n`. The divergence is not theoretical: `alpha wrapped\vbeta wrapped\n\ntail\n` is two prose lines to Python, which joins them *and deletes the `\v`*, because the join runs `strip()` and `\v` is whitespace to Python. A `\n`-splitting port sees one line and emits the input unchanged. Silent deletion of a character is the worse of the two behaviors, so this is a specification question and not a porting detail.

## Four specification changes the port found

Deriving the port turned up four places where the Python's behavior is not what anyone would specify, and each had to be settled before the Rust could be written against it. Each is a change to the specification, so each goes into the corpus first and into both implementations after — the same discipline the code-span approximation is held to, applied to cases where the answer is that the current behavior is wrong.

That these surfaced before a line of Rust exists is the second implementation paying for itself early. None of them is a porting detail; each is a question the single implementation never had to answer.

**A line boundary is `\n`, `\r\n`, or `\r`.** `str.splitlines` recognizes eleven, and the extra eight produce a bug rather than a feature: `alpha wrapped\vbeta wrapped` becomes `alpha wrapped beta wrapped`, joined as two prose lines *and* with the `\v` deleted, because the join calls `strip()` and `\v` is whitespace. Silent character deletion is worse than not unwrapping. The Python narrows to the three Markdown boundaries, which was measured against the whole corpus before being chosen: over the 51 cases the tree held then — inputs and expected outputs both — plus every tracked Markdown file in the repository, 106 distinct files at that point, the narrowed splitter produced byte-identical output and identical counts. Two cases have since pinned the narrowing from the other side, naming a vertical tab and a line separator as characters that are not boundaries, so the corpus now states the rule rather than merely not contradicting it. The narrow rule is also the version-stable one, since the boundary set is a property of the interpreter rather than of this tool.

**An ordered list marker is ASCII `0-9`.** `\d` on a `str` pattern is the runtime's `Nd` category, and the fourth change is the one the port could not have merely ported: the Python did not agree with itself. `\d` selects 650 code points on 3.10's Unicode 13.0, 680 on 3.13's 15.1 and 760 on 3.14's 16.0, and all three interpreters are in this repository's own test matrix, so "match the Python" was not a defined target — a second implementation would have had to pin a Unicode version to agree with any one of them. CommonMark settles it in the other direction anyway: an ordered list marker is "a sequence of 1–9 arabic digits (0-9)", so no renderer ever read `١. x` as a list, and matching one only declined to unwrap prose that renders as prose. Measured over every distinct line in both corpus tiers, narrowing `_MATCH_LIST`, `_MATCH_LIST_MARKER` and `_MATCH_TIMESTAMPED_SPEAKER_HEADING` to `[0-9]` changes nothing the corpus already pins. It also deletes a 61-range table from the Rust in favor of one comparison, and the timestamp pattern was internally inconsistent before it: its speaker half is `[A-Z]`, ASCII by construction.

**An unreadable file is reported, not raised.** `main` catches `UnicodeDecodeError` and nothing else, so a file the process cannot open exits 1 through a traceback with empty stdout — verified against a mode-`000` file. A formatter must not do that, and a traceback is not specifiable in the CLI tier except as a case asserting a crash. Both implementations gain an `errors[]` entry and keep exit 1.

That fix wrapped the read and not the three stat calls in front of it, and the port found the gap it left. `Path.is_symlink` re-raises anything outside its own ignore list of `ENOENT`, `ENOTDIR`, `EBADF` and `ELOOP`, so a path too long for the filesystem still escaped through a traceback — abandoning every path after it, which is the precise failure the errors list exists to prevent one level down. The Rust skipped it silently, because a failed `symlink_metadata` is just a path it cannot show to be a regular file. That reading is now the specification: **a path the tool cannot stat is out of scope the way a missing one is**, skipped silently and with the files named beside it still formatted. Reporting it instead was the alternative and was declined, because nothing at that point can tell an over-long name from a name that simply does not exist, and the second is already silent. `corpus/cli/a-path-too-long-to-stat-is-skipped-silently` pins it.

**Error strings are the tool's vocabulary, not the operating system's.** They travel in the `--json` payload on stdout, which the parity boundary requires to match byte for byte, and they cannot: Python renders `[Errno 2] No such file or directory: 'x'` where Rust's `io::Error` renders `No such file or directory (os error 2)`. Neither is portable across platforms or locales either — the same errno carries different prose on Linux, macOS and Windows. Both implementations therefore emit a fixed string naming the condition rather than quoting the OS, which is what lets the corpus pin it at all.

The vocabulary belongs to neither language, and that is deliberate. `PermissionError` would privilege Python and make Rust spell out a class name it does not have; `PermissionDenied` would do the reverse. A phrase maps cleanly from Python's exception classes and from Rust's `io::ErrorKind` alike:

| condition | phrase | Python | Rust |
| -- | -- | -- | -- |
| the path does not exist | `not found` | `FileNotFoundError` | `ErrorKind::NotFound` |
| the process may not open it | `permission denied` | `PermissionError` | `ErrorKind::PermissionDenied` |
| it is a directory | `is a directory` | `IsADirectoryError` | `ErrorKind::IsADirectory` |
| a path component is not a directory | `not a directory` | `NotADirectoryError` | `ErrorKind::NotADirectory` |
| the bytes are not UTF-8 | `not valid UTF-8` | `UnicodeDecodeError` | `Utf8Error` |
| anything else | `unreadable` | any other `OSError` | any other `ErrorKind` |

The three messages carrying it are `{path}: cannot read ({phrase})`, `{path}: cannot read --files-from ({phrase})` and `{path}: cannot read --ignore-file ({phrase})`. Anything unrecognized answers `unreadable` rather than leaking a message, because an open-ended tail is an open-ended parity risk — one unmapped errno on one platform and the tier goes red for a reason that has nothing to do with the tool.

`ErrorKind::IsADirectory` and `NotADirectory` stabilized in Rust 1.83, which is below the 1.86 floor, so the mapping costs nothing at the MSRV.

## The fifth specification change, which an accepted divergence had been standing in for

The four changes above all end the same way: the specification moves, both implementations follow, and the corpus pins the result. This section recorded one question that was held not to be able to end that way, and the holding was wrong. It is kept because the shape of the error generalizes further than the case does.

argparse decides whether a `-`-leading token is an option or a positional partly by asking whether it looks like a negative number, and it asks its own `_negative_number_matcher`. Through 3.13 that pattern is `^-\d+$|^-\d*\.\d+$`, whose `\d` is the same Unicode `Nd` category the fourth change removed from this tool's own patterns, carrying the same defect: a different set of code points on every interpreter in the matrix. So `--json -١٢` bound `-١٢` as a *path* under CPython and rejected it as an unknown option under the Rust, whose class is ASCII.

That was accepted rather than closed. The pattern belongs to the standard library, so narrowing it the way `_MATCH_LIST` was narrowed looked unavailable; overwriting it was considered, because it is an instance attribute, and was rejected as trading a rare documented divergence for a silent breakage on any interpreter that renamed or restructured a private attribute. The boundary was then stated in prose — every ASCII spelling agrees, only a non-ASCII digit differs — with one corpus case pinning the accepting half and nothing pinning the boundary itself.

**The rejected risk was a rename, and what happened was a value.** 3.14 kept the attribute and replaced its pattern with `-\.?\d`, which stops at the first digit and never reads the rest of the token. `-1a` and `-5.` are ASCII spellings, named in this section as agreeing, and they stopped agreeing: each is a path under 3.14 and an unknown option under 3.13 and under the Rust. `--write -1a note.md` therefore reported an error on one supported interpreter and silently formatted the named file on another. Nothing went red, because the section that promised those tokens agreed had pinned no case naming them.

So the divergence was not narrow, and it was not stable, and its width was a property of whichever interpreter was installed. The resolution is the one the other four changes take: the rule is the specification's rather than the runtime's. It is a dash followed by ASCII digits, or by ASCII digits around a point, and nothing else in the token; the Rust already held it, and the Python sets `_negative_number_matcher` to `^-[0-9]+\Z|^-[0-9]*\.[0-9]+\Z` at parser construction. That end anchor is `\Z` rather than `$` because `$` in Python matches before a token's final newline as well as at the end of it, which left a digit run ending in a newline a path there and an unknown option here. Every spelling now agrees, ASCII and not, and four cases pin both directions — `a-negative-number-argument-is-a-path` for the accepting half, and `a-number-like-token-with-a-letter-is-an-option`, `a-number-like-token-with-a-bare-point-is-an-option` and `a-non-ascii-digit-token-is-an-option` for the rejecting one. The last of those is the case that had been called unwritable. The newline tokens are not among them, because `argv` in that tier splits on whitespace and so cannot name one; they are pinned in both unit suites instead, over the same vectors — `test_the_negative_number_rule_is_the_tools_own` and `the_negative_number_rule_is_ascii_and_says_so`.

The private attribute is still a private attribute, and the original objection to touching it is answered rather than dismissed: an interpreter that renames it takes its own rule back, and the three rejecting cases are what say so — on that interpreter, in both implementations' terms, at the tier whose job is to notice. That is the generalizable part. A rule deferred to the runtime is not a rule two implementations share, whatever is written about how narrow the deferral is, and a boundary stated only in prose moves without anything noticing. The corpus is what makes the difference between a divergence that is documented and one that is merely described.

The practical reach was always small — a file literally named `-١٢` or `-1a` passed as a bare argument, unreachable through the `pre-commit` and Action channels, which never pass a `-`-leading token, and reachable past either implementation with `--` in front of it. Small reach is why it survived four releases, and is not a reason it should have.

## Parity architecture

Five layers, each covering what the one before it cannot.

1. **Rust unit tests** for `scan.rs` and friends. Below the specification's altitude — they pin the matchers, not the behavior — so they stay Rust-native and out of the corpus.
2. **`corpus/cases/`**, run unchanged by both implementations. This is the specification.
3. **`corpus/cli/`**, new, covering the layer the corpus has never reached: argument parsing, file walking, `--write`, `--fail-on-change`, and the ignore rules. Same philosophy as the existing tier — `key: value` metadata, literal files, a `why` that surfaces in the failure.
4. **Differential fuzzing.** A seeded generator assembles documents from a bank of fragments — fence openers, blockquote prefixes, list markers, label lines, table rows, code spans, mixed line endings, hard breaks — and both binaries run each one. Divergence is minimized and **promoted into the corpus**, which is what makes the corpus grow where drift actually lives rather than where it was anticipated.
5. **Published artifacts.** Every other layer runs against a checkout, so none of them would notice a wheel that omits a module or a crate that will not compile from its own package. `smoke.yml` runs the CLI tier against the three things a consumer installs — the wheel from PyPI, the crate from crates.io, and a released binary checked against `SHA256SUMS` first. It gates nothing, because a version exists only once it is published.

### The CLI tier's format

The format is documented in [corpus/cli/README.md](../../corpus/cli/README.md), which owns it.

A case exercising the ignore rules simply puts a `.unwrapignore` in its `tree/`, which needs no new format: the tier already copies an arbitrary file tree and runs in it. That is the whole reason the ignore semantics are specifiable at all.

The run happens with the working directory set to the copied tree, so `argv` holds relative paths and needs no substitution. It splits on whitespace with no quoting rules, which every language does in one line; a case needing a path with a space in it is a reason to extend the format deliberately rather than to smuggle in a shell.

### The parity boundary

Exit codes and stdout must match byte for byte. **stderr need only match in meaning.** Byte-identical error prose across two languages is maintenance cost with no user-visible payoff, so the CLI tier asserts the first two and leaves the third free. Stating the boundary is the point; an unstated one gets litigated at every divergence.

## Error handling

No `anyhow` or `thiserror`, per the dependency decision. What that came to is smaller than the plan: a `Copy` error enum deriving only comparison and debug, `Result` through the IO layer, `main` returning `ExitCode`, and a `describe` function mapping the enum to the fixed vocabulary above. No `Display` or `From` impl was written, because nothing formats the error directly -- every path renders it through that one function, and the vocabulary is the tool's rather than the type's.

## CI

The existing `pre-commit`, `test`, `hook`, `action`, and `build` jobs stay. Added:

- `rust-lint`: `cargo fmt --check` and `cargo clippy -- -D warnings`
- `rust-test`: `cargo test` on Linux, macOS, and Windows, matching the Python matrix's reasoning about line endings
- `parity`: build both, run the CLI tier over the two binaries on all three platforms, then run the differential fuzzer over a fixed seed range and a second range derived from the run number so CI keeps exploring
- `hook`: extended to resolve the two new Rust ids through `pre-commit try-repo`

MSRV is pinned at 1.86 in `rust-version`, matching the local toolchain. Notably that predates if-let chains, which stabilized in 1.88.

## Sequence

One commit per step. From step six onward the corpus is the gate.

**Ignore rules come before the port, not after it.** They are needed as soon as this repository dogfoods its own tool across more than one channel, which it already does and which is already failing, and a formatter that rewrites its own fixtures turns a suite green against nothing.

1. Broaden the hook config's `exclude` from `^corpus/cases/` to `^corpus/`, ahead of any case tier that does not exist yet
2. The CLI corpus tier: format, harness, and cases covering today's behavior, run against Python alone
3. The three specification changes above — cases in both tiers first, then the Python
4. Ignore rules — cases in the corpus first, then the Python implementation, then a root `.unwrapignore` holding `corpus/` — **`main` goes green here**
5. Cargo scaffold, `.gitignore` for `target/`, CI skeleton, and one deliberately failing corpus test that proves the harness reads the corpus at all
6. `scan.rs` and its unit tests
7. `code_span.rs`, including the approximation
8. `label.rs` and `links.rs`
9. `paragraph.rs` and the line state machine — **the transform tier turns green here**
10. `transcript.rs`
11. `cli.rs`, `ignore.rs`, and the binary
12. The CLI tier parameterized over both binaries — **the CLI tier turns green here**
13. The differential fuzzer
14. Release plumbing: a per-architecture build matrix publishing prebuilt binaries for six targets, `action.yml` switched to download one instead of provisioning Python, and the four hook ids. The matrix and the ids shipped at `v0.0.1`, and the `action.yml` switch followed, which retired the `DEVIATION` comment that had named it.

Step one is first because the gap was real and open when this was written: the `exclude` named `corpus/cases/` specifically, so the CLI tier's fixture Markdown would have been rewritten by this repository's own hook the moment it landed. Widening the pattern before the directory exists costs one character and closes a window rather than discovering it.

What it does not do is close the *other two* windows, and the first push to the remote proved it by turning `main` red on two jobs the same afternoon this was written. `pre-commit try-repo` synthesizes a configuration holding nothing but the hook id, so `.pre-commit-config.yaml` — and therefore its `exclude` — is never read; the `hook` job rewrote twenty-six `input.md` files. The `action` job defaults to `git ls-files '*.md'`, has no exclusion mechanism at all, and reported the same twenty-six, whereupon its `fail-on-change` gate did exactly what it exists to do.

So step one governs `pre-commit run` in this repository and nothing else, which is one channel of three and neither of the two that are failing. That is the ignore-configuration decision above restated as a bug report, and it is worth recording as evidence rather than as principle: the design claimed a per-hook `exclude` reaches one channel, and the first thing that ever exercised the other two agreed. `main` stays red until step four, which is the correct amount of time — a stopgap would be a commit written to be reverted, and the real fix is three steps away.

Step one keeps its place regardless, because `exclude` is what holds the corpus back from the *other* hooks in `.pre-commit-config.yaml`. Those know nothing about `.unwrapignore` and would still normalize a CRLF fixture or eat the two trailing spaces a hard-break case is made of.

Step four is the first feature this project builds the way it intends to build all of them, and the ordering is the point rather than a formality. Everything around it ports or ships behavior that already exists, where the corpus is a regression net. Ignore rules exist nowhere yet, so the cases are written against nothing, fail, and are then made to pass — twice, months apart, by two languages that never see each other. What was lost by moving it earlier is only that the two failures are no longer simultaneous, which was never the part that mattered. Specified-before-implemented is.

It also lands in the right order relative to publishing. The glob subset became a compatibility promise when `v0.0.1` published, and settling it beforehand, while there were no consumers, cost nothing.

Building the CLI tier at step two against one implementation and generalizing it at step twelve is deliberate. A harness that must serve two implementations before it has served one is being designed against a guess.

Step fourteen is gated on the fuzzer rather than on the corpus. Enumerated cases prove the implementations agree about what was anticipated; only the fuzzer speaks to what was not, and shipping a second implementation means shipping the claim that they agree.

## Shipping, and the three channels

The Rust implementation ships. What it ships *through* differs by channel, and conflating them produced a wrong answer once already, so they are separated here.

Measured over twenty runs each, a Rust binary starts in 8.4 ms, a bare interpreter in 12.8 ms, and the interpreter plus this module in 28.2 ms. These were re-measured properly in [benchmarks.ipynb](../notebooks/benchmarks/benchmarks.ipynb), which reproduces them and is the place to look for current figures; the numbers here are left as the estimate the design was made on rather than updated, because two places quoting a measurement is how one of them goes stale. Shell process creation is common to all three, so the per-invocation saving is about 20 ms, on top of a throughput difference that only shows up on `--all-files` runs. Twenty milliseconds against a hundred commits a day is two seconds a day per developer. That is real, it compounds across a team, and agent-driven work commits far more often than human-driven work does — but it is not on its own the argument for a second implementation.

**Through `pre-commit`, Python stays the default.** `pre-commit` is itself a Python application, so every consumer of it already has an interpreter; a `language: python` hook is close to free for everyone, including Rust shops. A `language: rust` hook builds from source, and a consumer without cargo pays a full rustup toolchain download first. The Rust ids are offered, not recommended, and the audience for them is a repository that already has cargo — where `language: rust` resolves to the system toolchain and the hook costs one small crate build. The ids are served from the two mirror repositories rather than from here, so the choice is made once in the `repo:` line rather than per id, and a consumer never downloads the implementation they did not pick.

**Through the GitHub Action, Rust is strictly better, and the action should use it.** `action.yml` provisioned Python when this was written. Because this project controls that channel it could instead publish prebuilt binaries to GitHub Releases and have the action download one, which is what it now does: under half a megabyte at the largest of the six targets, no toolchain, no build. That is faster to *install* as well as faster to run, which removes the install-cost objection rather than trading against it. Prebuilt binaries were therefore a planned artifact rather than a later optimization, and they shipped at `v0.0.1`: one for each of six targets, plus a `SHA256SUMS` manifest. What the release workflow gained is not a cross-compilation matrix but a per-architecture one, so every artifact came from a toolchain that could also run its own tests — the exception being `x86_64-apple-darwin`, which cross-compiles on the same macOS runner because the SDK carries both slices.

**Through direct installation the choice is the consumer's, which is the point of the symmetric naming.** `pip install` and `cargo install` reach the same tool, and a deployment carrying only one of the two runtimes can still have it.

## Roadmap, and the one non-goal

**Comment directives, the line-level half, have landed.** `<!-- unwrap-ignore -->` on a line of its own exempts the paragraph after it. It was specified in `corpus/cases/` and in one case in `corpus/cli/` before either implementation was touched, and then implemented twice against those cases, which is the steady state the second implementation exists to create. `README.md` documents the behavior; what belongs here is what the sequencing turned out to be worth.

Two of the four questions named above before any of it was written were already answered by behavior the loop had. A directive inside a fenced code block is inert because the fence guard runs before the directive is looked for, and the comment survives into the output because a single-line comment was always a pass-through line that ends the paragraph above it. Neither needed a decision, only a case saying so.

The line form raised two of its own instead, and both were settled in the corpus rather than in prose. The match is exact, so a comment carrying more than the one word is not a directive. And anything other than a blank line spends the directive, so it cannot reach past a heading to a paragraph nobody meant to exempt — a directive that visibly does nothing is the better failure.

**The region form owned the two hard questions, and both were decided against measurement.** `<!-- unwrap-ignore-start -->` and `<!-- unwrap-ignore-end -->` are named after prettier's pair, which is what made shipping the line form first safe: the region form needed no rename when it arrived. Neither question reached the line form, which is why the halves had been taken in this order.

Four tools were run rather than remembered, because what each one does here is exactly the kind of claim that decays into a plausible memory. An unclosed marker exempts to the end of the file in `markdownlint`, to the end of the enclosing block in `ruff`, and **nothing at all** in `prettier` — which was the surprise, since `prettier` is the closest precedent and the source of the naming. It pairs the markers as siblings in a tree, so with no partner there is no range; an unclosed opener there protects nothing, as does one whose partner sits inside a fence or one level deeper in a quote. On nesting, all three agree, and `markdownlint` demonstrates it twice: one closing marker undoes any number of openings.

This tool exempts to the end of the file, against its closest precedent, and reports the unclosed marker on stderr, or in the `warnings` array under `--json`. The two failures are not equal, and that is the whole of the argument: exempting too much declines to improve a file, while exempting too little joins lines an author marked as unjoinable, and the region form exists for content where joining destroys meaning. It cuts the other way from the line form's own rule, where over-reach costs one extra paragraph rather than the remainder of a document. What the report buys is the one thing wrong with the end-of-file answer, which is that nothing changed, so `--fail-on-change` has nothing to say and the file quietly stopped being processed. It is a warning and not an error: `errors` decides the exit code and `warnings` does not, which is why the payload grew a key rather than an entry.

Nesting is a switch and not a counter, following all three. A counter would turn one missing inner marker into the end-of-file exemption this design is trying to make rare, and regions in a hand-written document are not composed from independent sources the way a counter would pay for.

Inertness cost one fix the corpus could not have found, and then cost it again one quote level down. Both markers are inert inside a fence, inside front matter, and inside a comment carrying anything besides the marker, and the region form gets that from guard order the way the line form does -- but a fence opened *inside* a region has to be tracked for the ordering to hold, and the first version tracked only an unquoted one. A closing marker inside a blockquoted fence therefore ended the region early, joining text an author had marked as unjoinable, which is the damaging direction. Both implementations agreed on it, so parity could never have caught it and neither could the fuzzer; it was found by probing the built binaries against inputs no case named. A case names it now.

The second time was the same shape with one more `>`. A quoted fence was armed from a line with a single blockquote marker peeled off, while every marker is read with the whole stack off, so two levels down no fence was tracked at all and everything the guard order was supposed to make inert was live inside quoted code -- a closing marker ending its region early again, and now a bare directive exempting a paragraph from inside a printed example. Arming reads the whole stack now, the way the markers do, and what closes a quoted fence or a quoted HTML block is read at the depth that armed it: a closing fence one level deeper is the code it looks like. A line quoted *less* deeply than the container ends it outright instead, the way a line carrying no marker at all already did — that is the same event written with one marker rather than with none, and gating the close on the container's depth without gating the drop the same way left the two meaning different things, with a live marker under the shallower one read as code and an author's break joined away. CommonMark ends the inner quote at such a line too, so a fence line one level up opens a fence of its own there in both readings, and the drop reproduces that by reprocessing the line. A quoted HTML literal drops the same way, a comment included: CommonMark ends every container at such a line, and exempting the comment let a directive under it close the old comment instead of being read. A literal still closes on its delimiter at its own depth or deeper, as CommonMark closes it, and the delimiter is read under the depth that armed it rather than under the whole stack, because `>` closes a declaration and is also a marker. A raw HTML block is the one place that rule knowingly parts from CommonMark, which ends such a block at its closing tag however deeply that line is quoted and would have the prose below it joined; a container model coarser than CommonMark's should spend the difference on declining rather than on joining, and a case records the choice rather than leaving it to read as an oversight. The drop at a shallower line adds a second coarseness, and it falls the way that principle asks: a line such as `> </div>` opens a block of its own in CommonMark and arms nothing here, so a marker under it is live here and dead there, and the paragraph below is left alone rather than joined -- measured over every depth pair for a fence, a raw and a non-raw HTML block and each literal kind, with a plain line or a closer quoted less deeply, as deeply or more deeply, where the joining direction is the raw block and nothing else. Both depths and both directions carry cases, and the fragment bank gained a fence and an HTML block two levels down, each also with a line quoted less deeply under it, and the same shape opened by a processing instruction, which is the one hazard class neither parity nor the fuzzer can reach on its own: the implementations agree on the wrong answer, so only a document somebody wrote down finds it.

A fence has a container model of its own. `container.rs`, and `_FenceTracker` in the Python, follow CommonMark through quotes and list items, so a fence that opens on a list marker line closes inside its item. When the item ends first, the fence is in doubt: a renderer ends it there, and an author who wrote the code at the margin meant it to go on. Both implementations then leave every line below as written, until a quote around that item ends. When a line is outside several containers, the outermost of them decides. The coarser model above covers the HTML blocks and the HTML literals.

Below HTML, the fences are read twice. CommonMark runs an HTML block to the next blank line, so a fence line under a tag is markup to a renderer and a fence to its author. When that fence holds a blank line, the two readings disagree about every fence line below it, until one fence line closes both. `Fences`, and `_Fences` in the Python, hold a tracker for each reading, and a line stays as written when either of them takes it for code. Where renderers disagree about a tag, such as one directly below a table or a list item, the renderer's tracker takes it for HTML. A line that only looks like a tag, such as a placeholder inside a paragraph or a component tag with a quote inside a braced attribute, starts no HTML block in CommonMark. The main loop still leaves the lines under it alone as HTML, down to the next blank line, and both trackers find the fences among them.

Container scoping was declined for a reason the line form had already settled: it is unscoped, exempting the next paragraph in whatever container that paragraph turns out to be in, so a region that counted markers only against their own container would have made the two halves disagree about containers for no gain. `ruff` is the one tool measured that scopes structurally, and at a document's top level that answer collapses into the end-of-file one anyway.

The single non-goal is **correcting the code-span approximation**. It is a change to the specification rather than to either implementation, and folding it into the port would disguise a deliberate behavior change as a translation.
