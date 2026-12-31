"""Conservatively remove manual line breaks from Markdown prose."""

from __future__ import annotations

__all__ = (
    'FileReport',
    'UnwrapResult',
    'main',
    'match_blockquote',
    'match_list_marker',
    'match_opening_fence',
    'match_opening_html_block',
    'unwrap_markdown_prose',
)

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from re import Match, Pattern
from re import compile as re_compile
from typing import Final, Literal

Matcher = Callable[[str], Match[str] | None]

# A line with another backtick after its opening backticks is text, not a fence.
_MATCH_FENCE: Final[Matcher] = re_compile(
    r'^(?P<indent> {0,3})(?P<fence>`{3,}(?![^`]*`)|~{3,})'
).match
# `[0-9]` and not `\d`, in every pattern here that counts. CommonMark defines an
# ordered list marker as "a sequence of 1-9 arabic digits (0-9)", so no renderer
# reads another script's digit as a marker, and matching one only declined to
# unwrap prose that renders as prose. `\d` was also not stable across the
# interpreters this hook supports -- 650 code points on 3.10's Unicode 13.0
# against 680 on 3.13's 15.1 -- so the tool did not agree with itself, and a
# second implementation would have had to pin a Unicode version to agree with
# either.
_MATCH_LIST: Final[Matcher] = re_compile(r'^(?:[-+*]|[0-9]+[.)])\s+').match
# Past four spaces, the content starts one space after the marker and the rest
# indents a code block.
_MATCH_LIST_MARKER: Final[Matcher] = re_compile(
    r'^(?P<indent> {0,3})(?P<marker>[-+*]|[0-9]+[.)])(?P<sp> {1,4}(?! )| )',
).match
# Single-letter alphabetic enumerators (`a.`, `b)`) are not CommonMark ordered
# markers (those require digits), so the list patterns above skip them. They are
# still load-bearing visual sub-enumerations — folding `a.`/`b.`/`c.` lines into
# a parent item's prose mangles them — so they count as structural, not prose.
_MATCH_ALPHA_LIST: Final[Matcher] = re_compile(r'^[a-zA-Z][.)]\s').match
_MATCH_BLOCKQUOTE: Final[Matcher] = re_compile(r'^(?P<indent> {0,3})>(?P<sp> ?)').match
# Peels the whole marker stack rather than one level, for the line-shape scan that
# asks what a line *is* regardless of what quotes it; matched rather than
# substituted, it also answers whether a line is quoted at all. The container
# logic uses `_MATCH_BLOCKQUOTE` above instead, because it takes one level per pass.
_BLOCKQUOTE_PREFIX_PATTERN: Final = re_compile(r'^(?: {0,3}> ?)+')
_MATCH_BLOCKQUOTE_PREFIX: Final[Matcher] = _BLOCKQUOTE_PREFIX_PATTERN.match
_SUB_BLOCKQUOTE_PREFIX = _BLOCKQUOTE_PREFIX_PATTERN.sub
_MATCH_SETEXT: Final[Matcher] = re_compile(r'^(?:=+|-+)\s*$').match
_MATCH_THEMATIC: Final[Matcher] = re_compile(r'^(?:[-*_]\s*){3,}$').match
_MATCH_LINK_REFERENCE: Final[Matcher] = re_compile(r'^\[[^\]]+\]:').match
# CommonMark's own thematic break, which does not mix characters the way
# `_MATCH_THEMATIC` does, and its ATX heading.
_MATCH_STRICT_THEMATIC: Final[Matcher] = re_compile(
    r'^ {0,3}([-*_])(?: *\1){2,} *$'
).match
_MATCH_ATX_HEADING: Final[Matcher] = re_compile(r'^#{1,6}(?: |$)').match
# A blockquote's entry in a container stack, where a list item's is the number of
# columns that indent its content.
_QUOTE: Final = 0
# The list markers that may interrupt a paragraph, leading zeros aside.
_INTERRUPTING_MARKERS: Final = frozenset({'-', '+', '*', '1.', '1)'})
# The comment delimiters, which the multi-line form splits lines on.
_COMMENT_OPEN: Final = '<!--'
_COMMENT_CLOSE: Final = '-->'
# The one directive, matched exactly rather than parsed: a single word needs no
# grammar, and without one the two implementations cannot disagree about a form
# neither was asked about. It exempts the next paragraph and nothing more,
# whether the comment holding it takes one line or several.
_IGNORE_DIRECTIVE: Final = 'unwrap-ignore'
# The region form, spelled after prettier's `prettier-ignore-start` pair so a
# reader who knows one knows this one. Exact matching is what keeps the three
# spellings apart without a grammar: `unwrap-ignore-start` is not a prefix
# question, it is a different word from `unwrap-ignore`.
_IGNORE_BLOCK_START: Final = 'unwrap-ignore-start'
_IGNORE_BLOCK_END: Final = 'unwrap-ignore-end'
# A badge block is a list that happens not to use list markers: every line is
# nothing but links, so joining the run turns "add one badge" into a whole-line
# diff, which is the opposite of what unwrapping is for. The fragments below
# spell one link or image token — `[text](url)`, `![alt](src)`,
# `[![alt](src)][ref]` — each admitting a single level of nesting, so a linked
# image reads as one token and a destination may carry a parenthesised tail
# such as `/wiki/Ruby_(rock)`.
_LINK_TARGET: Final = r'\((?:[^()]|\([^()]*\))*\)'
_LINK_TEXT: Final = r'\[(?:[^\[\]]|\[[^\[\]]*\])*\]'
_LINK_TOKEN: Final = rf'!?{_LINK_TEXT}(?:{_LINK_TARGET}|\[[^\[\]]*\])'
_MATCH_LINK_ONLY_LINE: Final[Matcher] = re_compile(
    rf'^\s*{_LINK_TOKEN}(?:\s+{_LINK_TOKEN})*\s*$',
).match
# Two, because one link-only line is more often a wrap point inside a paragraph
# than a block of its own, and one standing between blank lines is already
# emitted verbatim as a single-line paragraph. Only a run needs protecting.
_LINK_BLOCK_FLOOR: Final = 2
# A pipe inside an inline code span is literal text, not table syntax, so the
# table guards below blank code spans out before looking for one. Per CommonMark
# a span opens on a backtick run and closes on a run of the same length, so the
# body admits shorter runs — ``a | b` c`` is one span, not two. An unterminated
# run matches nothing and masks nothing, which leaves that ambiguous case
# structural. A real table's own delimiters sit outside backticks and survive
# masking, so the guards keep protecting tables.
_SUB_CODE_SPAN = re_compile(r'(`+)(?:(?!\1).)*\1').sub
_MATCH_DELIMITER_ROW: Final[Matcher] = re_compile(
    r'^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$',
).match
_MATCH_HEADING: Final[Matcher] = re_compile(r'^#{1,6}(?:\s|$)').match
_MATCH_HTML_TAG_NAME: Final[Matcher] = re_compile(r'^<([a-zA-Z][a-zA-Z0-9-]*)').match
_MATCH_GFM_ALERT: Final[Matcher] = re_compile(r'^\[![A-Z][A-Z0-9_-]*\][+-]?$').match
_RAW_HTML_TAGS: Final = frozenset({'pre', 'script', 'style', 'textarea'})
# The tags that start a CommonMark HTML block wherever they stand. Version 0.31
# dropped `source` and added `search`, and renderers follow either list.
_MATCH_HTML_BLOCK_TAG: Final[Matcher] = re_compile(
    r'(?ai)^</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|'
    r'col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|'
    r'form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|'
    r'menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|source|summary|'
    r'table|tbody|td|tfoot|th|thead|title|tr|track|ul)(?=[ >]|/>|$)'
).match
# Any other tag starts one only when it is complete and alone on its line.
_HTML_TAG_NAME: Final = '[a-zA-Z][a-zA-Z0-9-]*'
_HTML_ATTRIBUTE: Final = (
    r'[a-zA-Z_:][a-zA-Z0-9_.:-]*'
    r"""(?: *= *(?:[^ "'=<>`]+|"[^"]*"|'[^']*'))?"""
)
_MATCH_LONE_HTML_TAG: Final[Matcher] = re_compile(
    rf'^<(?:/{_HTML_TAG_NAME} *|{_HTML_TAG_NAME}(?: +{_HTML_ATTRIBUTE})* */?)>$'
).match
# Each front matter opener, mapped to the lines that close it: `---` opens YAML
# and `+++` opens TOML, the form Hugo writes.
_FRONT_MATTER_CLOSERS: Final = {
    '---': frozenset({'---', '...'}),
    '+++': frozenset({'+++'}),
}
_NO_CLOSERS: Final[frozenset[str]] = frozenset()
# Visual-layout-preserving patterns. GFM renders softbreaks inside a
# paragraph as <br>, so the author's choice to leave certain lines on
# their own is load-bearing. A paragraph where every line matches one
# of the label shapes below emits each line raw rather than joining.
_MATCH_WHOLE_LINE_BOLD: Final[Matcher] = re_compile(r'^\s*\*\*[^*]+\*\*\s*$').match
# Bold-label key/value row with the colon inside the bold (**Label:** value)
# or just outside it (**Label**: value); both are load-bearing label rows.
# The label text is required (`[^*]+`), so a bare `**:**` is not a label.
_MATCH_BOLD_COLON_PREFIX: Final[Matcher] = re_compile(
    r'^\*\*[^*]+(?::\*\*|\*\*:)'
).match
_MATCH_SPEAKER_PREFIX: Final[Matcher] = re_compile(
    r'^[A-Z][a-zA-Z0-9_.-]*(?: [A-Z][a-zA-Z0-9_.-]*){0,3}:\s',
).match
_MATCH_BARE_SPEAKER_HEADING: Final[Matcher] = re_compile(
    r'^[A-Z][a-zA-Z0-9_. -]{0,39}:$'
).match
# Speaker-turn label carrying an inline timestamp on its own line, e.g.
# `MC 0:15` directly above the utterance line. Unlike the bare heading these
# do not end in a colon and sit above a non-blank line, so they need their own
# shape to keep transcript source evidence out of the unwrap path. `[0-9]` for
# the reason given at `_MATCH_LIST`, and here the pattern was already internally
# inconsistent: its speaker half is `[A-Z]`, which is ASCII by construction.
_MATCH_TIMESTAMPED_SPEAKER_HEADING: Final[Matcher] = re_compile(
    r'^[A-Z][a-zA-Z0-9_.-]{0,19} [0-9]{1,2}:[0-9]{2}$',
).match
_MATCH_BRACKETED_LINE: Final[Matcher] = re_compile(r'^\[[^\[\]]*\]\.?\s*$').match
_TRANSCRIPT_HEADING_FLOOR: Final = 2
# Genuine transcripts are dense with speaker turns; a prose document with a few
# incidental `Capitalized:` intro lines is not. Require a minimum
# heading-to-content ratio so a long design doc is never skipped wholesale over
# a couple of colon-terminated standalone lines (observed: real transcripts run
# 0.12-0.49, a prose doc with two stray colon intros ~0.004).
_TRANSCRIPT_HEADING_RATIO: Final = 0.05
# Read from the working directory rather than from the tool's install root,
# because the working directory is the repository in every channel that matters:
# `pre-commit` runs a hook there, the composite action runs there, and a person
# runs the CLI there.
_IGNORE_FILE: Final = '.unwrapignore'
# Candidate separators are normalized on Windows and nowhere else, so a pattern
# stays one spelling across platforms while a path written the local way still
# matches. A backslash in a *pattern* is an escape everywhere, never a
# separator, which is why this governs only the candidate side.
_WINDOWS: Final = sys.platform == 'win32'


@dataclass(frozen=True, slots=True)
class UnwrapResult:
    """Result of applying the Markdown prose unwrap pass."""

    content: str
    paragraphs_unwrapped: int
    line_breaks_removed: int
    # 1-based line of an opening region marker that was never closed, or
    # ``None``. Carried out of the transform rather than warned about here:
    # this function knows the line number and nothing about which file it
    # came from, and the caller knows the path.
    unclosed_ignore_start: int | None = None


@dataclass(frozen=True, slots=True)
class FileReport:
    """Per-file report emitted by the command-line interface."""

    path: str
    changed: bool
    paragraphs_unwrapped: int
    line_breaks_removed: int


@dataclass(slots=True)
class _Paragraph:
    """In-progress paragraph buffer for top-level, blockquote, or list-item prose."""

    # Spelled out rather than left as `str`, because these three values are the
    # whole domain and a typo in one of the constructor calls below is otherwise
    # silent: the container branch that reads it never fires, and the symptom is
    # a paragraph that quietly stops unwrapping. A checker rejects the typo at
    # the call site. It does not catch a typo on the *comparison* side, which
    # needs `reportUnnecessaryComparison`; that is off here, so the guard is
    # one-directional and worth knowing as such.
    kind: Literal['top', 'blockquote', 'list_item']
    first_line: str
    first_prefix: str
    first_content: str
    last_eol: str
    content_col: int = 0
    # Set from the directive armed when this paragraph opened, rather than read
    # at flush time: the directive is spent by the line that opens the
    # paragraph, so by the time the paragraph ends the flag is already gone. A
    # quoted paragraph is also exempt when its first line is indented past the
    # marker.
    exempt: bool = False
    # Each entry is (raw_line, post_prefix_content). The raw is needed when
    # flush() detects a label-row layout and emits each line verbatim
    # instead of joining their content.
    extras: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class _FenceTracker:
    """The containers around the current line, and the code fence open in them.

    A fence belongs to the quotes and list items it opens in, and it closes on a
    fence line inside them. A line outside its quote ends it unclosed. A line
    outside its list item leaves it in doubt: a renderer ends the fence there,
    and an author who writes the code at the margin does not. Every line below
    stays as written, until a quote around that item ends. When a line is outside
    several containers, the outermost of them decides.
    """

    # Outermost first: `_QUOTE`, or the columns that indent a list item's content.
    containers: tuple[int, ...] = ()
    fence: tuple[str, int] | None = None
    in_doubt: bool = False
    # A paragraph may continue on a line outside its containers.
    in_paragraph: bool = False
    # A list item that holds nothing yet ends at a blank line.
    in_empty_item: bool = False
    # Whether HTML that runs to a blank line hides the fence lines in it.
    reads_html: bool = False
    in_html: bool = False

    def holds(self, body: str) -> bool:
        """Return whether ``body`` is inside the open fence or closes it."""
        if self.fence is None:
            return False
        depth, inner = _peel_containers(body.expandtabs(4), self.containers)
        if depth < len(self.containers):
            if self.containers[depth] == _QUOTE:
                self.fence = None
                self.in_doubt = False
                return False
            while depth and self.containers[depth - 1] != _QUOTE:
                depth -= 1
            self.containers = self.containers[:depth]
            self.in_doubt = True
        elif not self.in_doubt and _is_closing_fence(inner, *self.fence):
            self.fence = None
        # A renderer reads a line in doubt as text, so a paragraph may be open.
        self.in_paragraph = self.in_doubt and bool(inner.strip(' '))
        return True

    def opens(self, body: str) -> bool:
        """Read ``body``, a line outside any fence, and return whether it opens one."""
        if self.in_html:
            return False
        depth, inner = _peel_containers(body.expandtabs(4), self.containers)
        inside = depth == len(self.containers)
        after_paragraph, self.in_paragraph = self.in_paragraph, False
        after_empty_item, self.in_empty_item = self.in_empty_item, False
        containers = [*self.containers[:depth]]
        while (
            opening := _match_container(inner, interrupts=after_paragraph and inside)
        ) is not None:
            width, inner = opening
            containers.append(width)
            after_paragraph = after_empty_item = False
        if not (stripped := inner.strip(' ')):
            if after_empty_item and inside:
                containers.pop()
            self.in_empty_item = len(containers) > depth and containers[-1] != _QUOTE
        elif (fence := match_opening_fence(inner)) is not None:
            self.fence = fence
        elif inner.startswith('    '):
            self.in_paragraph = after_paragraph
        else:
            html = stripped.startswith('<')
            if html and self.reads_html:
                # Renderers differ on a lone tag below a list item or a quote that
                # ends there, so it counts as HTML.
                html = _starts_html_block(
                    stripped, interrupts=after_paragraph and inside
                )
                self.in_html = html and not _is_html_literal(stripped)
            self.in_paragraph = not (
                html
                # Some renderers read a lone tag below one of these as HTML.
                or (
                    self.reads_html
                    and (
                        '|' in _masked_code_spans(stripped)
                        or _MATCH_LINK_REFERENCE(stripped)
                    )
                )
                or _MATCH_ATX_HEADING(stripped)
                or _MATCH_STRICT_THEMATIC(stripped)
                or (after_paragraph and inside and _MATCH_SETEXT(stripped))
            )
        if not (after_paragraph and self.in_paragraph):
            self.containers = tuple(containers)
        return self.fence is not None

    def leave_html(self, body: str) -> None:
        """End the HTML if ``body`` is blank or outside its containers."""
        if self.in_html:
            depth, inner = _peel_containers(body.expandtabs(4), self.containers)
            self.in_html = depth == len(self.containers) and bool(inner.strip(' '))


@dataclass(slots=True)
class _Fences:
    """The code fences as a renderer reads them, and as their author wrote them.

    A fence line between an HTML tag and the next blank line is HTML to a renderer
    and a fence to its author, and every fence line below can then differ. A line
    is code when either reading says so.
    """

    rendered: _FenceTracker = field(
        default_factory=lambda: _FenceTracker(reads_html=True)
    )
    written: _FenceTracker = field(default_factory=_FenceTracker)

    @property
    def in_doubt(self) -> bool:
        """Whether either reading holds a fence in doubt."""
        return self.rendered.in_doubt or self.written.in_doubt

    def holds(self, body: str) -> bool:
        """Return whether ``body`` is inside an open fence or closes it."""
        rendered, written = self.rendered.holds(body), self.written.holds(body)
        if written and not rendered:
            self.rendered.opens(body)
        elif rendered and not written:
            self.written.opens(body)
        return rendered or written

    def opens(self, body: str) -> bool:
        """Read ``body``, a line outside any fence, and return whether it opens one."""
        rendered, written = self.rendered.opens(body), self.written.opens(body)
        return rendered or written


# The three complexity rules are suppressed here and nowhere else in this
# module. This function is one state machine over a document, and its
# branches are the specification: each one is a context the corpus pins.
# Splitting it to satisfy a metric would spread that behavior across call
# sites without making any of it clearer, and the corpus is what actually
# verifies it. A second complex function in this file still reports.
def unwrap_markdown_prose(text: str) -> UnwrapResult:  # noqa: C901, PLR0912, PLR0915
    """Return Markdown with soft wraps in paragraph contexts joined."""
    mark, marked = _split_byte_order_mark(text)
    link_block_lines = _link_block_indexes(lines := _split_lines(marked, keepends=True))
    output = [mark]
    append_to_output = output.append
    paragraph: _Paragraph | None = None
    paragraphs_unwrapped = 0
    line_breaks_removed = 0
    front_matter_closers = _front_matter_closers(lines)
    in_front_matter = bool(front_matter_closers)
    directive_armed = False
    # The opening marker's 1-based line while a region is open, 0 otherwise.
    # A line number rather than a flag so an unclosed region can be reported
    # against the marker that opened it.
    ignore_block_line = 0
    fences = _Fences()
    fences_hold = fences.holds
    fences_open = fences.opens
    fences_leave_html = fences.rendered.leave_html
    html_literal_terminator = ''
    in_html_block = False
    html_block_tag = ''
    bq_html_literal_terminator = ''
    in_bq_html_block = False
    bq_html_block_tag = ''
    # How many blockquote levels the line that armed the quoted HTML block or the
    # quoted HTML literal carried. One field serves both because only one is ever
    # armed. Nothing reads it while neither is, so it is never cleared.
    bq_depth = 0
    # The content of a comment that opened on an earlier line, one entry per
    # line so far, or ``None`` when no comment is open or the open literal is not
    # a comment. A multi-line directive is read when the comment closes, because
    # its content is not known before then.
    comment_parts: list[str] | None = None
    # The 1-based line the open comment began on. A region that a multi-line
    # marker opens is reported against this line.
    comment_line = 0
    # How many blockquote levels the open comment's first line carried. A
    # comment whose lines carry different depths is no marker.
    comment_depth = 0
    in_table = False

    def flush() -> None:
        """Emit the buffered paragraph, joining multi-line buffers into one line."""
        nonlocal paragraph, paragraphs_unwrapped, line_breaks_removed
        if paragraph is None:
            return
        # An exempt paragraph goes back exactly as it arrived, and neither
        # counter moves: a file whose only paragraph is exempt has to report as
        # unchanged, or `--fail-on-change` would fail on a document the tool
        # leaves alone.
        if paragraph.exempt:
            append_to_output(paragraph.first_line)
            for raw, _ in paragraph.extras:
                append_to_output(raw)
            paragraph = None
            return
        if not paragraph.extras:
            append_to_output(paragraph.first_line)
            paragraph = None
            return
        # Preserve label-row layout: when the paragraph opens with one of the
        # label shapes (bold-colon like **Remove:**, speaker prefix like
        # `Alex:`, bracketed annotation like `[All agreed.]`), the author is
        # using GFM softbreak-as-<br> rendering for visual rows. Each label
        # line opens a row of its own; a line carrying no label is the
        # soft-wrapped tail of the row above and joins it. Requiring *every*
        # line to be a label instead collapsed the whole block as soon as one
        # value wrapped, which is the common shape for the last field.
        if _is_label_line(paragraph.first_content):
            rows: list[list[tuple[str, str]]] = [
                [(paragraph.first_line, paragraph.first_content)],
            ]
            append_to_rows = rows.append
            for raw, content in paragraph.extras:
                if _is_label_line(content):
                    append_to_rows([(raw, content)])
                else:
                    rows[-1].append((raw, content))
            joined_any = False
            for row in rows:
                if len(row) == 1:
                    append_to_output(row[0][0])
                    continue
                # Join onto the head's raw line so its prefix — blockquote
                # marker, list indent — carries over without rebuilding it,
                # which keeps every container shape working the same way.
                joined = _split_eol(row[0][0])[0].rstrip()
                for _, content in row[1:]:
                    if tail := content.strip():
                        joined = f'{joined} {tail}'
                append_to_output(joined + _split_eol(row[-1][0])[1])
                line_breaks_removed += len(row) - 1
                joined_any = True
            if joined_any:
                paragraphs_unwrapped += 1
            paragraph = None
            return
        joined = paragraph.first_content.strip()
        for _, content in paragraph.extras:
            if content_stripped := content.strip():
                joined = f'{joined} {content_stripped}'
        append_to_output(paragraph.first_prefix + joined + paragraph.last_eol)
        paragraphs_unwrapped += 1
        line_breaks_removed += len(paragraph.extras)
        paragraph = None

    def open_comment_run(terminator: str) -> None:
        """Begin accumulating the content of a comment opened on this line."""
        nonlocal comment_parts, comment_line, comment_depth
        if terminator != _COMMENT_CLOSE:
            # A processing instruction, CDATA section or declaration carries no
            # directive. Dropping the buffer keeps a stale one from being read
            # when that literal closes.
            comment_parts = None
            return
        # `body` and `index` are the loop's, read rather than passed, so this
        # sees the whole line rather than what a container branch peeled.
        comment_depth, inner = _split_blockquote_stack(body)
        comment_parts = [inner.lstrip().removeprefix(_COMMENT_OPEN)]
        comment_line = index + 1

    def continue_comment_run() -> None:
        """Add this line to the open comment, or give up on it being a marker."""
        nonlocal comment_parts
        if comment_parts is None:
            return
        depth, inner = _split_blockquote_stack(body)
        if depth != comment_depth:
            # A line quoted more deeply is not this comment's content, so the
            # comment is no marker. The run still goes on to its delimiter,
            # which closes it at any depth.
            comment_parts = None
            return
        comment_parts.append(inner)

    def close_comment_run() -> None:
        """Act on a comment closing here whose whole content is a marker."""
        nonlocal comment_parts, directive_armed, ignore_block_line
        parts, comment_parts = comment_parts, None
        if parts is None:
            return
        depth, inner = _split_blockquote_stack(body)
        if depth != comment_depth:
            return
        stripped = inner.strip()
        if not stripped.endswith(_COMMENT_CLOSE):
            # Text follows the delimiter, so the comment is no marker. The
            # one-line form rejects a trailing tail the same way.
            return
        parts.append(stripped[: -len(_COMMENT_CLOSE)])
        # Joined on newlines and trimmed once: a marker alone on its line
        # matches with blank lines around it, and fragments that spell a marker
        # only when run together do not.
        marker = '\n'.join(parts).strip()
        if ignore_block_line:
            # Inside a region, only the closing marker counts, as for the
            # one-line form.
            if marker == _IGNORE_BLOCK_END:
                ignore_block_line = 0
            return
        if marker == _IGNORE_BLOCK_START:
            ignore_block_line = comment_line
        elif marker == _IGNORE_DIRECTIVE:
            directive_armed = True

    def arm_blockquote_state() -> None:
        """Arm container-scoped state for an HTML run opened inside a quote."""
        nonlocal bq_html_literal_terminator, in_bq_html_block, bq_html_block_tag
        nonlocal bq_depth
        # The tests read the line with the whole marker stack off, although the
        # calling branch peeled one level. Under a single peel, a comment opened
        # two levels down would still begin with `>` and arm nothing, leaving a
        # marker inside it live. `body` and `index` are the loop's, read rather
        # than passed.
        depth, inner = _split_blockquote_stack(body)
        if (terminator := _match_opening_html_literal_terminator(inner)) is not None:
            bq_html_literal_terminator = terminator
            bq_depth = depth
            open_comment_run(terminator)
        elif (tag := match_opening_html_block(inner)) is not None:
            in_bq_html_block = True
            bq_html_block_tag = tag
            bq_depth = depth

    def emit_pass_through(raw: str, body: str) -> None:
        """Emit ``raw`` unchanged and arm any HTML literal/block state it opens."""
        nonlocal html_literal_terminator, in_html_block, html_block_tag
        append_to_output(raw)
        if (terminator := _match_opening_html_literal_terminator(body)) is not None:
            html_literal_terminator = terminator
            open_comment_run(terminator)
            return
        if (tag := match_opening_html_block(body)) is not None:
            in_html_block = True
            html_block_tag = tag

    for index, line in enumerate(lines):
        body, eol = _split_eol(line)

        # Above the guards, because the blank line that ends a table may stand in
        # an HTML run they consume.
        if in_table and _ends_table(body):
            in_table = False

        if index == 0 and in_front_matter:
            flush()
            append_to_output(line)
            continue
        if in_front_matter:
            flush()
            append_to_output(line)
            if body in front_matter_closers:
                in_front_matter = False
            continue
        fences_leave_html(body)
        if html_literal_terminator:
            flush()
            append_to_output(line)
            if html_literal_terminator in body:
                html_literal_terminator = ''
                # A comment's content is known only once it closes, so a
                # multi-line directive is armed here and a multi-line closing
                # marker ends a region here.
                close_comment_run()
            else:
                continue_comment_run()
            continue
        if in_html_block:
            flush()
            append_to_output(line)
            # A tag with raw text in it hides a fence from its author too.
            if html_block_tag not in _RAW_HTML_TAGS and (
                fences_hold(body) or fences_open(body)
            ):
                continue
            if f'</{html_block_tag}>' in body.lower() or (
                html_block_tag not in _RAW_HTML_TAGS and not body.strip()
            ):
                in_html_block = False
                html_block_tag = ''
            continue
        if fences_hold(body):
            flush()
            append_to_output(line)
            if fences.in_doubt and _is_ignore_block_end(body):
                ignore_block_line = 0
            continue
        if bq_html_literal_terminator or in_bq_html_block:
            # Container-scoped HTML state armed by an opener inside a blockquote
            # (`> <!--` or `> <tag>`). While armed, every blockquote body line
            # passes through raw instead of being buffered, so multi-line HTML
            # bodies survive intact. A line carrying no blockquote prefix, or
            # fewer markers than the container was armed at, means that quote
            # ended without a closer — drop state and reprocess.
            if match_blockquote(body) is not None:
                # An HTML block closes only at the depth that armed it. A literal
                # closes on its delimiter at that depth or deeper, as in
                # CommonMark, and the delimiter is read under the armed depth:
                # see `_peel_blockquote_levels`.
                depth, inner = _split_blockquote_stack(body)
                # A line quoted less deeply than the container ends it, as a
                # line with no marker does, and CommonMark ends every container
                # there, comments included. Otherwise a live marker under that
                # line is read as content and the break it marks is joined. A
                # deeper line is content, so only `<` drops.
                if depth >= bq_depth:
                    append_to_output(line)
                    if (
                        in_bq_html_block
                        and bq_html_block_tag not in _RAW_HTML_TAGS
                        and fences_open(body)
                    ):
                        continue
                    if bq_html_literal_terminator:
                        if bq_html_literal_terminator in _peel_blockquote_levels(
                            body, bq_depth
                        ):
                            bq_html_literal_terminator = ''
                            close_comment_run()
                        else:
                            continue_comment_run()
                    elif (
                        in_bq_html_block
                        and depth == bq_depth
                        and (
                            f'</{bq_html_block_tag}>' in inner.lower()
                            or (
                                bq_html_block_tag not in _RAW_HTML_TAGS
                                and not inner.strip()
                            )
                        )
                    ):
                        in_bq_html_block = False
                        bq_html_block_tag = ''
                    continue
            bq_html_literal_terminator = ''
            in_bq_html_block = False
            bq_html_block_tag = ''
            # The quote ended before the comment closed, so what it holds is
            # no marker.
            comment_parts = None

        opens_fence = fences_open(body)

        # All three markers are looked for below the fence, front-matter and HTML
        # guards on purpose, which is what makes any of them inert inside any of
        # those without a test of its own for each combination.
        if ignore_block_line:
            # Inside a region every line goes back as the bytes it arrived as,
            # so nothing buffers and nothing counts. No `flush()` here: the
            # opening marker flushed, and no branch below this one runs while
            # the region is open.
            if _is_ignore_block_end(body):
                append_to_output(line)
                ignore_block_line = 0
                continue
            # A fence or HTML run opened inside a region is still tracked, and
            # that is the whole of why a closing marker quoted inside one does
            # not close the region: the guards above consume those lines before
            # this branch sees them. Without this the three inert contexts
            # would hold for the line form and not for the region form.
            if opens_fence:
                append_to_output(line)
                continue
            # And a quoted HTML run, or the rule would read "inert inside HTML,
            # unless the HTML is inside a blockquote". The closing marker is
            # tested above this, so `> <!-- unwrap-ignore-end -->` still closes
            # the region -- what this guards is a marker quoted inside a
            # container opened within one.
            if (bq := match_blockquote(body)) is not None and (
                _is_container_structural_break(bq[1])
            ):
                arm_blockquote_state()
                append_to_output(line)
                continue
            emit_pass_through(line, body)
            continue

        # A row needs no pipe. One that leaves an HTML tag open takes its usual
        # path, and the table goes on once the tag closes.
        if in_table and (
            match_opening_html_block(_split_blockquote_stack(body)[1]) is None
        ):
            flush()
            append_to_output(line)
            continue

        if _is_ignore_block_start(body):
            flush()
            append_to_output(line)
            # A second opening marker inside a region never reaches here, so
            # the line recorded is the one that opened the region rather than
            # the last one seen -- a flag rather than a depth counter, which is
            # what every tool measured does.
            ignore_block_line = index + 1
            # The marker is a non-blank line, so it spends an armed line-level
            # directive the way any other structural line does.
            directive_armed = False
            continue

        if _is_ignore_directive(body):
            flush()
            append_to_output(line)
            directive_armed = True
            continue

        if not body.strip():
            flush()
            append_to_output(line)
            continue

        # Any other non-blank line spends the directive, whether or not it opens
        # a paragraph. Taken once here rather than cleared in each structural
        # branch below: there are six of those and a seventh would otherwise
        # have to remember to do it. Spending it on a heading is deliberate --
        # a directive that stayed armed would reach a paragraph further down
        # that nobody meant to exempt, and acting at a distance is worse than
        # doing nothing visibly.
        armed = directive_armed
        directive_armed = False

        # A header row may carry no pipe either, so only the line below tells it
        # from prose.
        if index + 1 < len(lines) and (
            _opens_table(body, _split_eol(lines[index + 1])[0])
        ):
            flush()
            in_table = True

        # A line inside a run of link-only lines is structure, not prose, so it
        # neither joins its neighbors nor absorbs the prose either side of it.
        # The guards above run first, which keeps a badge-shaped line inside a
        # fence, front matter, or an HTML block on its existing path.
        if index in link_block_lines:
            flush()
            append_to_output(line)
            continue

        if opens_fence:
            flush()
            append_to_output(line)
            continue

        # Hard-break-terminated lines and whole-line-bold "labels" both
        # carry visual-layout intent that joining would destroy. Emit raw.
        if _has_hard_break(body) or _is_whole_line_bold(body):
            flush()
            emit_pass_through(line, body)
            continue

        if (bq := match_blockquote(body)) is not None:
            prefix, rest = bq
            if _is_container_structural_break(rest):
                flush()
                append_to_output(line)
                # Arm container-scoped state when the structural break opens an
                # HTML block. Without it, the next `> ...` body lines would be
                # folded back into a new blockquote paragraph and joined.
                arm_blockquote_state()
                continue
            if (
                paragraph is not None
                and paragraph.kind == 'blockquote'
                and _MATCH_SPEAKER_PREFIX(rest) is None
            ):
                paragraph.extras.append((line, rest))
                paragraph.last_eol = eol
            else:
                flush()
                paragraph = _Paragraph(
                    kind='blockquote',
                    first_line=line,
                    first_prefix=prefix,
                    first_content=rest,
                    last_eol=eol,
                    # One line cannot show whether its indentation past the marker
                    # is a list item's, code's, or the author's own.
                    exempt=armed or rest != rest.lstrip(),
                )
            continue

        if (lst := match_list_marker(body)) is not None:
            prefix, content_col, rest = lst
            flush()
            if _is_container_structural_break(rest):
                append_to_output(line)
                continue
            paragraph = _Paragraph(
                kind='list_item',
                first_line=line,
                first_prefix=prefix,
                first_content=rest,
                last_eol=eol,
                content_col=content_col,
                exempt=armed,
            )
            continue

        if _is_prose_line(body):
            if paragraph is None or _MATCH_SPEAKER_PREFIX(body) is not None:
                flush()
                paragraph = _Paragraph(
                    kind='top',
                    first_line=line,
                    first_prefix='',
                    first_content=body,
                    last_eol=eol,
                    exempt=armed,
                )
            else:
                paragraph.extras.append((line, body))
                paragraph.last_eol = eol
            continue

        if paragraph is not None and paragraph.kind == 'list_item':
            leading_spaces = len(body) - len(body.lstrip(' '))
            if leading_spaces >= paragraph.content_col:
                inner = body[leading_spaces:]
                if not _is_container_structural_break(inner):
                    paragraph.extras.append((line, inner))
                    paragraph.last_eol = eol
                    continue

        flush()
        emit_pass_through(line, body)

    flush()
    return UnwrapResult(
        content=''.join(output),
        paragraphs_unwrapped=paragraphs_unwrapped,
        line_breaks_removed=line_breaks_removed,
        unclosed_ignore_start=ignore_block_line or None,
    )


def _front_matter_closers(lines: Sequence[str]) -> frozenset[str]:
    """Return the lines that close the front matter ``lines`` opens, if any."""
    # A bare `---` at the start of a file is ambiguous: it can be either YAML
    # front-matter open or a Markdown thematic break. Only treat it as front
    # matter when a closing `---`/`...` is reachable anywhere later in the
    # file (a bounded scan would corrupt legitimate long YAML headers); when
    # no closer exists the main loop is free to unwrap the rest of the
    # document. `+++` takes the same test, and only `+++` closes it.
    if not lines:
        return _NO_CLOSERS
    opener = _split_eol(lines[0])[0]
    if (closers := _FRONT_MATTER_CLOSERS.get(opener)) is None:
        return _NO_CLOSERS
    if any(_split_eol(line)[0] in closers for line in lines[1:]):
        return closers
    return _NO_CLOSERS


def match_opening_fence(body: str) -> tuple[str, int] | None:
    """Return ``(fence_char, fence_len)`` if ``body`` opens a fenced code block."""
    if (match := _MATCH_FENCE(body)) is None:
        return None
    fence = match.group('fence')
    return fence[0], len(fence)


def match_opening_html_block(body: str) -> str | None:
    """Return the tag name if ``body`` opens a multi-line HTML block."""
    # Rejects comments / PIs / doctypes / closing tags / self-closing forms,
    # and tags that already close on the same line (e.g. `<div>x</div>`).
    stripped = body.strip()
    if not stripped.startswith('<'):
        return None
    if stripped.startswith(('<!--', '-->', '<?', '<![', '<!', '</')):
        return None
    if stripped.endswith('/>'):
        return None
    if (match := _MATCH_HTML_TAG_NAME(stripped)) is None:
        return None
    name = match.group(1).lower()
    if f'</{name}>' in stripped.lower():
        return None
    return name


def _is_html_literal(stripped: str) -> bool:
    """Return whether ``stripped`` starts HTML that ends at a delimiter of its own."""
    tag = _MATCH_HTML_TAG_NAME(stripped)
    return stripped.startswith(('<!', '<?')) or (
        tag is not None and tag.group(1).lower() in _RAW_HTML_TAGS
    )


def _starts_html_block(stripped: str, *, interrupts: bool) -> bool:
    """Return whether CommonMark starts an HTML block at ``stripped``."""
    return (
        _is_html_literal(stripped)
        or _MATCH_HTML_BLOCK_TAG(stripped) is not None
        or (not interrupts and _MATCH_LONE_HTML_TAG(stripped) is not None)
    )


def _match_opening_html_literal_terminator(body: str) -> str | None:
    """Return the terminator for a multi-line CommonMark HTML literal block."""
    stripped = body.lstrip()
    for opener, terminator in (
        (_COMMENT_OPEN, _COMMENT_CLOSE),
        ('<?', '?>'),
        ('<![CDATA[', ']]>'),
    ):
        if stripped.startswith(opener) and terminator not in stripped[len(opener) :]:
            return terminator
    if (
        len(stripped) > 2
        and stripped.startswith('<!')
        and stripped[2].isascii()
        and stripped[2].isupper()
        and '>' not in stripped[3:]
    ):
        return '>'
    return None


def _comment_directive(body: str) -> str | None:
    """Return the inner word of a single-line HTML comment, else ``None``."""
    # This reads a comment that opens and closes on one line. The main loop
    # reads one written across lines by the same three clauses. The whole
    # blockquote stack comes off every line, and every line carries the same
    # depth. The content, joined and trimmed, is the marker. The closing
    # delimiter ends its trimmed line. The caller compares the result exactly, so
    # a sentence about the directive is not a use of it and `unwrap-ignore-start`
    # is not `unwrap-ignore`. Taking the whole stack off lets a directive inside
    # a quote exempt a quoted paragraph, and makes the two forms agree at every
    # depth.
    content = _SUB_BLOCKQUOTE_PREFIX('', body).strip()
    if not content.startswith(_COMMENT_OPEN) or not content.endswith(_COMMENT_CLOSE):
        return None
    # `<!-->` and `<!---->` satisfy both tests above with the delimiters
    # overlapping, and the slice answers '' for them rather than raising.
    return content[len(_COMMENT_OPEN) : -len(_COMMENT_CLOSE)].strip()


def _is_ignore_directive(body: str) -> bool:
    """Return ``True`` if ``body`` is exactly the line-level ignore directive."""
    return _comment_directive(body) == _IGNORE_DIRECTIVE


def _is_ignore_block_start(body: str) -> bool:
    """Return ``True`` if ``body`` is exactly the region-opening marker."""
    return _comment_directive(body) == _IGNORE_BLOCK_START


def _is_ignore_block_end(body: str) -> bool:
    """Return ``True`` if ``body`` is exactly the region-closing marker."""
    return _comment_directive(body) == _IGNORE_BLOCK_END


def _is_closing_fence(body: str, fence_char: str, fence_len: int) -> bool:
    """Return ``True`` if ``body`` closes a fence of the given char and length."""
    stripped = body.lstrip(' ')
    if len(body) - len(stripped) > 3:
        return False
    closing = fence_char * fence_len
    if not stripped.startswith(closing):
        return False
    # Not a bare `strip`, which would take a no-break space off as well.
    return not stripped.lstrip(fence_char).strip(' \t')


def match_blockquote(body: str) -> tuple[str, str] | None:
    """Return ``(prefix, rest)`` if ``body`` opens with a blockquote marker."""
    if (match := _MATCH_BLOCKQUOTE(body)) is None:
        return None
    return body[: match.end()], body[match.end() :]


def _split_blockquote_stack(body: str) -> tuple[int, str]:
    """Return how many blockquote levels ``body`` opens with, and what follows."""
    # Depth rather than the prefix text, because `>x`, `> x` and `  >  > x` are
    # one quote to every renderer. Counting `>` is exact, since the pattern
    # admits nothing else but spaces.
    if (match := _MATCH_BLOCKQUOTE_PREFIX(body)) is None:
        return 0, body
    return match.group().count('>'), body[match.end() :]


def _peel_blockquote_levels(body: str, levels: int) -> str:
    """Return ``body`` with up to ``levels`` blockquote levels taken off."""
    # A literal's delimiter is read under the depth that armed it rather than
    # under the whole stack, because `>` closes a declaration and is also a
    # marker.
    for _ in range(levels):
        if (match := _MATCH_BLOCKQUOTE(body)) is None:
            break
        body = body[match.end() :]
    return body


def match_list_marker(body: str) -> tuple[str, int, str] | None:
    """Return ``(prefix, content_col, rest)`` if ``body`` opens with a list marker."""
    if (match := _MATCH_LIST_MARKER(body)) is None:
        return None
    return body[: match.end()], match.end(), body[match.end() :]


def _match_container(body: str, *, interrupts: bool) -> tuple[int, str] | None:
    """Return the container that ``body`` opens with, and what follows its marker."""
    if (quote := match_blockquote(body)) is not None:
        return _QUOTE, quote[1]
    # The added space lets a marker end its line.
    if (item := match_list_marker(f'{body} ')) is None or _MATCH_STRICT_THEMATIC(body):
        return None
    prefix, width, rest = item
    if not (content := rest.strip(' ')):
        width = len(prefix.rstrip(' ')) + 1
    if interrupts and not (content and prefix.strip(' 0') in _INTERRUPTING_MARKERS):
        return None
    return width, body[width:]


def _peel_containers(body: str, containers: Iterable[int]) -> tuple[int, str]:
    """Return how many of ``containers`` hold ``body``, and what is left inside them."""
    depth = 0
    for width in containers:
        if width == _QUOTE:
            if (quote := match_blockquote(body)) is None:
                break
            body = quote[1]
        elif body[:width].strip(' '):
            break
        else:
            body = body[width:]
        depth += 1
    return depth, body


def _masked_code_spans(body: str) -> str:
    """Return ``body`` with every inline code span blanked out to spaces."""
    # Same length out as in, so a caller may still reason about columns.
    return _SUB_CODE_SPAN(lambda match: ' ' * len(match.group()), body)


def _opens_table(header: str, delimiter: str) -> bool:
    """Return ``True`` if these two lines are the first two rows of a table."""
    # GitHub also wants as many cells in one as in the other, but an author who
    # drops a cell still means a table.
    row = _split_blockquote_stack(delimiter)[1].strip()
    if _MATCH_DELIMITER_ROW(row) is None:
        return False
    # Hyphens alone underline a heading, and a hyphen before a space is a bullet.
    if _MATCH_SETEXT(row) is not None or _MATCH_LIST(row) is not None:
        return False
    content = _split_blockquote_stack(header)[1]
    while (match := _MATCH_LIST_MARKER(content)) is not None:
        content = _split_blockquote_stack(content[match.end() :])[1]
    return not _ends_table(content)


def _ends_table(body: str) -> bool:
    """Return ``True`` if ``body`` ends the table above it."""
    # Every line named here ends a paragraph too, so a table never lets lines
    # join that would stay apart without it. A line that only resembles another
    # block is still a row, and a change of quote depth does not end the table.
    content = _split_blockquote_stack(body)[1]
    stripped = content.strip()
    return (
        # A pipe alone holds no cell, and a no-break space is one.
        content.strip(' \t') in {'', '|'}
        or stripped.startswith(('<!', '<?'))
        or _MATCH_HEADING(stripped) is not None
        or _MATCH_LIST(stripped) is not None
        or _MATCH_THEMATIC(stripped) is not None
        or match_opening_fence(content) is not None
    )


def _is_container_structural_break(content: str) -> bool:
    """Return ``True`` for container content that should not unwrap as prose."""
    # Headings, nested lists, tables, HTML, admonitions, nested blockquotes,
    # link references, setext/thematic break markers, whole-line-bold labels,
    # and fenced code openers (``` / ~~~) — anything that carries its own
    # block-level grammar or layout intent inside a blockquote or list item.
    # The tracker takes every line that opens a fence. The fence test here is for
    # a line that only looks like one: a tab or a no-break space indents it, or
    # its list marker cannot interrupt the paragraph above.
    return (
        True
        if (
            not (stripped := content.strip())
            or content.startswith(('    ', '\t'))
            or stripped.startswith(
                ('#', '<', '>', ':', '!!!', '???', '{%', '{{', '%}', '}}'),
            )
            or _MATCH_GFM_ALERT(stripped) is not None
            or '|' in _masked_code_spans(stripped)
            or _MATCH_LIST(stripped) is not None
            or _MATCH_ALPHA_LIST(stripped) is not None
            or _MATCH_SETEXT(stripped) is not None
            or _MATCH_THEMATIC(stripped) is not None
            or _MATCH_FENCE(stripped) is not None
            or _is_whole_line_bold(stripped)
        )
        else _MATCH_LINK_REFERENCE(stripped) is not None
    )


def _is_whole_line_bold(body: str) -> bool:
    """Return ``True`` when ``body`` is entirely one bold token (e.g. ``**Title**``)."""
    return _MATCH_WHOLE_LINE_BOLD(body) is not None


def _is_label_line(content: str) -> bool:
    """Return ``True`` when ``content`` matches a visual-layout label shape."""
    # Bold-colon prefix: `**Remove:** content`, `**On X**: "quote"`.
    # Speaker prefix:    `Alex: "utterance"`, `Jordan: "Mhm."`.
    # Bracketed line:    `[All agreed.]`, `[stage direction]`.
    # Whole-line bold:   `**1. Title**` (rare here; handled in main loop too).
    stripped = content.lstrip()
    return not (
        _MATCH_BOLD_COLON_PREFIX(stripped) is None
        and _MATCH_SPEAKER_PREFIX(stripped) is None
        and _MATCH_BRACKETED_LINE(stripped) is None
        and _MATCH_WHOLE_LINE_BOLD(stripped) is None
    )


def _is_prose_line(body: str) -> bool:
    """Return ``True`` when ``body`` is a top-level prose line eligible for unwrap."""
    return (
        False
        if (
            not (stripped := body.strip())
            or body != body.lstrip()
            or _has_hard_break(body)
            or stripped.startswith(
                ('#', '<', '>', ':', '!!!', '???', '{%', '{{', '%}', '}}', '-->'),
            )
            or '|' in _masked_code_spans(stripped)
            or _MATCH_LIST(stripped) is not None
            or _MATCH_ALPHA_LIST(stripped) is not None
            or _MATCH_SETEXT(stripped) is not None
            or _MATCH_THEMATIC(stripped) is not None
        )
        else _MATCH_LINK_REFERENCE(stripped) is None
    )


def _is_link_only_line(body: str) -> bool:
    """Return ``True`` when ``body`` holds links and images and nothing else.

    Any blockquote markers come off first, so a quoted badge block is recognized
    the same way a bare one is; leaving them on made ``> [![A](a.svg)][ref]``
    prose, and a quoted run then joined into one line. Every level comes off,
    because a deeper marker still leaves a line that is nothing but links, and a
    line quoted deeper than its neighbors must not split the run they share. A
    line carrying no marker at all answers ``True`` as well, since it may be a
    lazy continuation of a quoted paragraph, which CommonMark renders inside the
    quote. Whether such a line shares a run with a quoted neighbor turns on
    which of the two comes first, so that belongs to ``_link_block_indexes``
    rather than to a test that is shown one line and no order.

    What the markers leave behind is read the way the container logic reads it:
    four spaces or a tab past the marker is indented code, so a lone link inside
    it is not a badge and answers ``False``. That test applies only once a marker
    has come off, because the same indentation with no marker in front of it may
    be a list item's content column, which the list branch consumes as content
    rather than as code — and the whole point of a badge run is to hold together
    a block indented under an item.
    """
    if (rest := _SUB_BLOCKQUOTE_PREFIX('', body)) != body and rest.startswith(
        ('    ', '\t'),
    ):
        return False
    return _MATCH_LINK_ONLY_LINE(rest) is not None


def _link_block_indexes(lines: Iterable[str]) -> frozenset[int]:
    """Return the indexes of every line sitting inside a run of link-only lines."""
    # A run is what makes a badge block structural, and the main loop sees one
    # line at a time, so the runs are measured up front. The trailing sentinel
    # closes a run that reaches the end of the file.
    indexes: set[int] = set()
    update_indexes = indexes.update
    run_start = 0
    run_quoted = False

    def close_run(end: int) -> None:
        """Record the run ending just below ``end`` when it clears the floor."""
        if end - run_start >= _LINK_BLOCK_FLOOR:
            update_indexes(range(run_start, end))

    for index, line in enumerate((*lines, '')):
        body = _split_eol(line)[0]
        if not _is_link_only_line(body):
            close_run(index)
            run_start = index + 1
            continue
        # A marker-less line reads as a lazy continuation of the quoted
        # paragraph above it, which is why a run may lose its markers partway
        # through. It cannot gain them: a quoted line arriving on top of an
        # unquoted run is a blockquote interrupting a paragraph, and the lines
        # above it are outside the quote, so the run ends and a new one opens
        # with the quoted line.
        quoted = _MATCH_BLOCKQUOTE_PREFIX(body) is not None
        if index == run_start:
            run_quoted = quoted
        elif quoted and not run_quoted:
            close_run(index)
            run_start = index
            run_quoted = True
    return frozenset(indexes)


def _has_hard_break(body: str) -> bool:
    """Return ``True`` if ``body`` ends with a Markdown hard-break marker."""
    return body.endswith(('\\', '  '))


def _split_eol(line: str) -> tuple[str, str]:
    r"""Return ``(body, eol)``; ``eol`` is ``\\r\\n``, ``\\n``, ``\\r``, or ``''``."""
    if line.endswith('\r\n'):
        return line[:-2], '\r\n'
    if line.endswith('\n'):
        return line[:-1], '\n'
    if line.endswith('\r'):
        return line[:-1], '\r'
    return line, ''


def _split_byte_order_mark(text: str) -> tuple[str, str]:
    """Return the byte order mark that ``text`` starts with, if any, and the rest."""
    rest = text.removeprefix('\ufeff')
    return text[: len(text) - len(rest)], rest


def _split_lines(text: str, *, keepends: bool = False) -> list[str]:
    r"""Split ``text`` on ``\r\n``, ``\n`` and ``\r``, and on nothing else.

    Deliberately not ``str.splitlines``, which recognizes ten boundaries. The
    seven extra ones — ``\v``, ``\f``, ``U+001C``-``U+001E``, ``U+0085``,
    ``U+2028``, ``U+2029`` — do not merely over-unwrap here, they lose data:
    a paragraph carrying one is read as two soft-wrapped lines and joined, and
    because the join calls ``strip()`` and Python counts every one of the seven
    as whitespace, the separator is deleted rather than preserved between the
    halves. Declining to unwrap is a judgment call; deleting a character the
    author wrote is not.

    No Markdown renderer treats any of the seven as a line break, so nothing is
    given up. The narrow set is also the stable one: which code points
    ``splitlines`` accepts is a property of the interpreter, and pinning
    behavior to that makes a second implementation chase a moving target in a
    language whose standard library draws the line somewhere else entirely.

    ``corpus/cases/a-vertical-tab-is-not-a-line-boundary`` and its ``U+2028``
    twin pin both halves of this.

    Returns:
        The lines, with their endings if ``keepends`` is set.
    """
    lines: list[str] = []
    append_to_lines = lines.append
    start = index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if character == '\r':
            end = index + 2 if text[index + 1 : index + 2] == '\n' else index + 1
        elif character == '\n':
            end = index + 1
        else:
            index += 1
            continue
        append_to_lines(text[start:end] if keepends else text[start:index])
        index = start = end
    if start < length:
        append_to_lines(text[start:])
    return lines


class _DoubleStar:
    """Sentinel for a `**` segment, which is the only one crossing separators."""

    __slots__ = ()

    def __repr__(self) -> str:
        """Return the pattern text this stands for."""
        return '**'


_DOUBLE_STAR: Final = _DoubleStar()
_Segment = _DoubleStar | str


@dataclass(frozen=True, slots=True)
class _IgnorePattern:
    """One parsed line of a `.unwrapignore` file or one ``--exclude`` glob."""

    negated: bool
    dir_only: bool
    anchored: bool
    segments: tuple[_Segment, ...]


def _collapse_segment(segment: str) -> _Segment:
    """Return one path segment as `**`, or with its star runs collapsed.

    A segment made of nothing but stars is `**` however many were typed, which
    keeps `***` from being a third thing nobody can predict. Stars adjacent to
    other characters cannot cross a separator whatever their number, so a run
    inside a segment collapses to one — `a**b` and `a*b` are the same pattern,
    and writing them differently must not make them behave differently.
    """
    if set(segment) == {'*'}:
        return _DOUBLE_STAR if len(segment) > 1 else '*'
    collapsed: list[str] = []
    for character in segment:
        if character != '*' or not collapsed or collapsed[-1] != '*':
            collapsed.append(character)
    return ''.join(collapsed)


def _parse_ignore_pattern(line: str) -> _IgnorePattern | None:
    """Return the pattern ``line`` describes, or ``None`` if it describes none."""
    # Trailing whitespace goes, because it is almost always an editing accident
    # and a pattern that silently depends on an invisible character is a bad
    # trade. `\ ` keeps a genuinely intended one, and `\#` / `\!` keep a leading
    # character that would otherwise be a comment marker or a negation.
    while line.endswith((' ', '\t')) and not line.endswith('\\ '):
        line = line[:-1]
    if not line or line.startswith('#'):
        return None
    negated = line.startswith('!')
    if negated:
        line = line[1:]
    line = line.replace('\\#', '#').replace('\\!', '!').replace('\\ ', ' ')
    dir_only = line.endswith('/')
    if dir_only:
        line = line[:-1]
    anchored = line.startswith('/')
    if anchored:
        line = line[1:]
    segments = tuple(
        _collapse_segment(segment)
        for segment in line.split('/')
        if segment not in {'', '.'}
    )
    if not segments:
        return None
    return _IgnorePattern(
        negated=negated,
        dir_only=dir_only,
        anchored=anchored,
        segments=segments,
    )


def _match_glob_segment(pattern: str, text: str) -> bool:
    """Return whether one path component matches one glob segment."""
    # The classic single-saved-star backtracking walk. The wildcard branch is
    # tested BEFORE the literal branch, and that order is load-bearing rather
    # than stylistic: with the literal branch first, a text character that
    # happens to be `*` matches the pattern's `*` as a literal, no backtrack
    # point is recorded, and `*x.md` stops matching a file genuinely named
    # `*ax.md`. A star is a legal filename character everywhere this runs
    # except Windows, which is why the vector is a unit test rather than a
    # corpus fixture — the fixture could not survive a Windows checkout.
    star_pattern: int | None = None
    star_text = 0
    p = t = 0
    while t < len(text):
        if p < len(pattern) and pattern[p] == '*':
            star_pattern = p
            star_text = t
            p += 1
        elif p < len(pattern) and pattern[p] in {'?', text[t]}:
            p += 1
            t += 1
        elif star_pattern is not None:
            star_text += 1
            t = star_text
            p = star_pattern + 1
        else:
            return False
    return all(character == '*' for character in pattern[p:])


def _match_segments(
    segments: tuple[_Segment, ...], components: tuple[str, ...]
) -> bool:
    """Return whether ``segments`` matches ``components`` exactly and entirely."""
    if not segments:
        return not components
    head, tail = segments[0], segments[1:]
    if isinstance(head, _DoubleStar):
        # Zero or more components, stated once and applied everywhere rather
        # than one rule for a leading `**`, another for a trailing one, and a
        # third in the middle. The zero case is the one a naive implementation
        # misses: `a/**/b.md` has to match `a/b.md`.
        return any(
            _match_segments(tail, components[index:])
            for index in range(len(components) + 1)
        )
    return bool(
        components
        and _match_glob_segment(head, components[0])
        and _match_segments(tail, components[1:]),
    )


def _pattern_matches(pattern: _IgnorePattern, components: tuple[str, ...]) -> bool:
    """Return whether ``pattern`` selects the candidate split into ``components``."""
    # Only a leading slash anchors. Gitignore also anchors any pattern holding a
    # non-trailing slash, which is two rules for one question; this subset keeps
    # one, because full gitignore fidelity across two hand-written
    # implementations is a parity liability rather than a feature.
    starts = (0,) if pattern.anchored else range(len(components))
    for start in starts:
        rest = components[start:]
        if not pattern.dir_only:
            if _match_segments(pattern.segments, rest):
                return True
            continue
        # A trailing slash restricts to directories, and the tool is handed
        # files, so it matches when a *proper* prefix does — `fixtures/` covers
        # `fixtures/wrapped.md` and not a file named `fixtures`.
        if any(
            _match_segments(pattern.segments, rest[:length])
            for length in range(1, len(rest))
        ):
            return True
    return False


def _split_components(raw: str) -> tuple[str, ...]:
    """Split a candidate path into components, resolving ``.`` and ``..``."""
    # Never routed through `Path` first: `Path('a/../b.md').as_posix()` keeps
    # the `..`, so a pattern spelled like the resolved path would not match it.
    components: list[str] = []
    for component in raw.replace('\\', '/').split('/') if _WINDOWS else raw.split('/'):
        if component in {'', '.'}:
            continue
        if component == '..':
            if components:
                components.pop()
            continue
        components.append(component)
    return tuple(components)


@dataclass(frozen=True, slots=True)
class _IgnoreRules:
    """Every pattern in force, in the order that decides a tie."""

    patterns: tuple[_IgnorePattern, ...]

    def excludes(self, raw_path: str) -> bool:
        """Return whether ``raw_path`` is out of scope."""
        # Last match wins, so a broad pattern can be narrowed by a later
        # negation. Without it a pattern could only ever be widened, and the
        # file would have to be written in an order nobody expects.
        components = _split_components(raw_path)
        excluded = False
        for pattern in self.patterns:
            if _pattern_matches(pattern, components):
                excluded = not pattern.negated
        return excluded


def _build_ignore_rules(
    args: argparse.Namespace,
) -> tuple[_IgnoreRules, list[str]]:
    """Return the rules in force and any error reading an explicit ignore file."""
    errors: list[str] = []
    lines: list[str] = []
    # A missing default is silent because nobody asked for it. A missing
    # `--ignore-file` was named on the command line, and honoring the default
    # instead would format every file the caller meant to protect.
    source = args.ignore_file if args.ignore_file is not None else Path(_IGNORE_FILE)
    if args.ignore_file is not None or source.is_file():
        try:
            with source.open(encoding='utf-8', newline='') as handle:
                lines = _split_lines(_split_byte_order_mark(handle.read())[1])
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(
                f'{source.as_posix()}: cannot read --ignore-file '
                f'({_describe_error(exc)})',
            )
    patterns = (
        pattern
        for line in (*lines, *args.exclude)
        if (pattern := _parse_ignore_pattern(line)) is not None
    )
    return _IgnoreRules(patterns=tuple(patterns)), errors


def _describe_error(exc: OSError | UnicodeDecodeError | ValueError) -> str:
    """Return the tool's own name for a read failure.

    Error strings travel in the ``--json`` payload on stdout, and stdout is the
    half of the parity boundary that must match byte for byte. Quoting the
    runtime makes that impossible: Python renders ``[Errno 2] No such file or
    directory: 'x'`` where Rust renders ``No such file or directory (os error
    2)``, and neither survives a change of platform or locale — the same errno
    carries different prose on Linux, macOS and Windows.

    So the tool says what happened in words it owns. The vocabulary is
    deliberately neither language's: ``PermissionError`` would privilege Python
    and force Rust to spell out a class name it does not have, and
    ``PermissionDenied`` would do the reverse. A phrase maps cleanly from
    Python's exception classes and from Rust's ``io::ErrorKind`` alike.

    Anything unrecognized answers ``unreadable`` rather than leaking a message,
    because an open-ended tail is an open-ended parity risk.

    The condition is resolved before the class, because for one case the class
    is itself platform-dependent: opening a directory raises
    ``IsADirectoryError`` (EISDIR) on POSIX and ``PermissionError`` (EACCES) on
    Windows. Keying on the class alone therefore let the platform back into the
    payload one level above the message this function exists to suppress, and
    the CLI tier caught it — ``is a directory`` on the runners that agree with
    the fixture, ``permission denied`` on Windows, for the identical act.
    """
    filename = getattr(exc, 'filename', None)
    try:
        if filename is not None and Path(filename).is_dir():
            return 'is a directory'
    except OSError:
        # Asking the condition can fail for precisely the paths this function
        # exists to describe: `Path.is_dir` re-raises anything outside its own
        # ignore list, so a name too long for the filesystem crashed here while
        # being described. A stat that cannot answer is not a directory answer,
        # so fall through to the class and let an unrecognized one say
        # `unreadable` — which is what the vocabulary's open end is for.
        pass
    return {
        FileNotFoundError: 'not found',
        IsADirectoryError: 'is a directory',
        NotADirectoryError: 'not a directory',
        PermissionError: 'permission denied',
        UnicodeDecodeError: 'not valid UTF-8',
    }.get(type(exc), 'unreadable')


def _collect_input_paths(
    args: argparse.Namespace,
) -> tuple[list[str], list[str]]:
    """Resolve target paths from positional args and an optional ``--files-from``."""
    # Raw strings rather than `Path`, because these are matched against ignore
    # patterns before anything opens them and `Path` normalizes on the way in:
    # `Path('a/../b.md').as_posix()` keeps the `..`, so a pattern spelled like
    # the resolved path would silently fail to match.
    paths = list(args.paths)
    errors: list[str] = []
    if args.files_from is not None:
        try:
            contents = args.files_from.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(
                f'{args.files_from.as_posix()}: cannot read --files-from '
                f'({_describe_error(exc)})',
            )
        else:
            append_to_paths = paths.append
            # The same three boundaries the transform uses. A list entry holding a
            # vertical tab is one path with an odd character in it, not two paths.
            for line in _split_lines(_split_byte_order_mark(contents)[1]):
                if not line.strip():
                    continue
                if line == _STDIN_ARG:
                    # A list names paths, and the pipe is not one. Left alone it
                    # became a path that does not exist, which is skipped in
                    # silence -- the caller asked for a document to be read and
                    # got an exit 0 that read nothing. That is the failure the
                    # refusals beside the pipe already name, one level down.
                    errors.append(
                        f'{args.files_from.as_posix()}: {_STDIN_ARG} names the '
                        f'pipe; use ./{_STDIN_ARG} for a file named that',
                    )
                    continue
                append_to_paths(line)
    return paths, errors


def _process_file(path: Path, *, write: bool, warnings: list[str]) -> FileReport:
    """Read ``path``, apply the unwrap, optionally rewrite, and return a report."""
    # `newline=''` disables Python's universal-newlines translation on both
    # read and write so the file's original `\r\n` / `\r` / `\n` style is
    # passed through to `splitlines(keepends=True)` and back. The default
    # mode normalizes CRLF to LF on read, which would silently rewrite the
    # entire file with LF endings on the first unwrap that lands.
    # `Path.open` rather than `Path.read_text`, which only grew `newline` in
    # 3.13. This module also ships as a standalone pre-commit hook, which
    # cannot impose an interpreter on the repositories that install it.
    with path.open(encoding='utf-8', newline='') as handle:
        original = handle.read()
    if _is_transcript_like_markdown(original):
        return FileReport(
            path=path.as_posix(),
            changed=False,
            paragraphs_unwrapped=0,
            line_breaks_removed=0,
        )
    result = unwrap_markdown_prose(original)
    # An unclosed region exempts the rest of the file, which is the safer of
    # the two possible failures but also the silent one: nothing changed, so
    # `--fail-on-change` stays quiet and the file simply stopped being
    # processed. Saying so is what makes the wide exemption a decision the
    # author can see. A warning rather than an error on purpose -- the exit
    # code is unchanged, because a document with one marker missing still
    # renders correctly and a formatter must not fail it.
    if (unclosed := result.unclosed_ignore_start) is not None:
        warnings.append(
            f'{path.as_posix()}:{unclosed}: unclosed unwrap-ignore-start, '
            'exempting the rest of the file',
        )
    changed = result.content != original
    if write and changed:
        with path.open('w', encoding='utf-8', newline='') as handle:
            handle.write(result.content)
    return FileReport(
        path=path.as_posix(),
        changed=changed,
        paragraphs_unwrapped=result.paragraphs_unwrapped,
        line_breaks_removed=result.line_breaks_removed,
    )


def _is_transcript_like_markdown(text: str) -> bool:
    """Return whether ``text`` uses repeated speaker-heading turns."""
    lines = _split_lines(_split_byte_order_mark(text)[1])
    headings = 0
    non_blank = 0
    for index, line in enumerate(lines):
        body = line.strip()
        if body:
            non_blank += 1
        next_body = lines[index + 1].strip() if index + 1 < len(lines) else ''
        if _MATCH_BARE_SPEAKER_HEADING(body) is not None:
            # A bare heading (`MC:`) stands alone above a blank line.
            if next_body:
                continue
        elif _MATCH_TIMESTAMPED_SPEAKER_HEADING(body) is not None:
            # A timestamped heading (`MC 0:15`) sits directly above its utterance.
            if not next_body:
                continue
        else:
            continue
        headings += 1
    if headings < _TRANSCRIPT_HEADING_FLOOR or not non_blank:
        return False
    # Density gate: a couple of colon-terminated intro lines in a long prose
    # document must not classify the whole file as a transcript and skip it.
    return headings / non_blank >= _TRANSCRIPT_HEADING_RATIO


# A lone hyphen names the pipe, which is the convention every tool that
# reads one uses, and which until now was silently skipped as a path that
# does not exist.
_STDIN_ARG = '-'

# What counts as a negative number, and so as a path rather than an option.
#
# A `-`-leading token is an option unless argparse reads it as a negative
# number, which it decides with `_negative_number_matcher`. That pattern is not
# one rule across the interpreters this package supports. Through 3.13 it is
# `^-\d+$|^-\d*\.\d+$`, requiring the whole token to be digits or digits around
# a point. 3.14 replaced it with `-\.?\d`, which stops at the first digit and
# never looks at the rest, so `-1a` and `-5.` are unknown options on one
# supported interpreter and paths on another -- and `--write -1a` formats a tree
# on the second where it reports an error on the first. `\d` is Unicode `Nd`
# besides, which is a different set of code points on each of them.
#
# Both halves are the defect the specification removed from this tool's own
# patterns: a rule that moves with the runtime is not a rule two implementations
# can share, and parity is the point. So the pattern is stated here, anchored
# and ASCII, and the corpus pins what it decides.
# The end anchor is `\Z` rather than `$`, which matches before a token's final
# newline as well as at the end of it. The Rust reads every byte of the token,
# so under `$` a digit run followed by a newline is a path here and an unknown
# option there -- and `--write` beside a real path formats the tree on this side
# where the other reports an error and opens nothing.
# The compiled pattern rather than a bound `.match`, because argparse calls
# `.match` on this itself.
_NEGATIVE_NUMBER: Final[Pattern[str]] = re_compile(r'^-[0-9]+\Z|^-[0-9]*\.[0-9]+\Z')


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description='Detect or remove manual line breaks in Markdown prose.',
    )
    # Assigned rather than read, and the corpus is what keeps the assignment
    # honest. An interpreter that renames this attribute would take its own rule
    # back and leave this line writing somewhere nothing reads, which no
    # exception here could describe better than a red tier: the cases naming
    # `-1a`, `-5.` and a non-ASCII digit fail on exactly that interpreter, in
    # both implementations' terms, which is what the tier is for.
    parser._negative_number_matcher = _NEGATIVE_NUMBER  # noqa: SLF001
    parser.add_argument(
        'paths',
        nargs='*',
        help=f'Markdown files to inspect, or {_STDIN_ARG} to read one from stdin.',
    )
    parser.add_argument(
        '--files-from',
        type=Path,
        help='Read additional newline-delimited Markdown paths from this file.',
    )
    parser.add_argument(
        '--write',
        action='store_true',
        help='Rewrite files in place instead of only reporting changes.',
    )
    parser.add_argument(
        '--json',
        action='store_true',
        help='Emit a machine-readable summary.',
    )
    parser.add_argument(
        '--fail-on-change',
        action='store_true',
        help='Exit non-zero when any file changed or would change.',
    )
    parser.add_argument(
        '--ignore-file',
        type=Path,
        metavar='PATH',
        help=f'Read ignore patterns from PATH instead of ./{_IGNORE_FILE}.',
    )
    parser.add_argument(
        '--exclude',
        action='append',
        default=[],
        metavar='GLOB',
        help='Skip paths matching GLOB. Repeatable; applied after the ignore file.',
    )
    return parser


def _pin_stream_newlines() -> None:
    r"""Stop the platform deciding what a newline is on stdout and stderr.

    Text streams translate ``\n`` on write, so on Windows every report line
    and the whole ``--json`` payload leave as CRLF. That makes this program's
    output the one thing in the repository whose line endings the platform
    chooses, in a tool that exists to take that choice away — and it breaks the
    CLI corpus, whose ``stdout.txt`` fixtures are byte-exact precisely so a
    second implementation has something exact to match. A Rust port emitting
    ``\\n`` there would be judged against a Python run emitting ``\\r\\n``.

    Guarded rather than assumed: ``reconfigure`` arrives with ``TextIOWrapper``,
    and a replaced stream — ``pytest``'s capture, a redirect in a caller
    embedding ``main`` — need not provide it. Nothing here is worth failing a
    run over, and a stream that cannot be reconfigured is one whose newlines
    are not ours to pin anyway.
    """
    for stream in (sys.stdout, sys.stderr):
        if (reconfigure := getattr(stream, 'reconfigure', None)) is not None:
            reconfigure(newline='\n')


def _write_document(content: str) -> bool:
    """Write an unwrapped document to stdout, and say whether all of it left.

    The document is the result on this path rather than a report about one, so
    a write that fails partway is a truncated answer delivered as a whole one.
    Discarding the failure would report success over it, which is the outcome
    this tool exists to prevent one level up.

    Returns:
        False if the write failed. A reader that closed the pipe early is no failure.
    """
    # Through the byte buffer, so nothing between here and the pipe can decide
    # what a newline is. A replaced stream -- `pytest`'s capture, a caller
    # embedding `main` -- need not have one, and its newlines are not ours to
    # pin anyway, which is the reasoning `_pin_stream_newlines` already uses.
    buffer = getattr(sys.stdout, 'buffer', None)
    try:
        if buffer is None:
            sys.stdout.write(content)
            sys.stdout.flush()
        else:
            sys.stdout.flush()
            buffer.write(content.encode('utf-8'))
            buffer.flush()
    except BrokenPipeError:
        # How `| head` ends. The consumer stopped reading on purpose, so the
        # rest of the document not arriving is its decision and not a failure
        # of this run.
        return True
    except (OSError, ValueError) as exc:
        # `ValueError` because writing to a stream someone else closed raises
        # that rather than `OSError`, and the two are the same event here.
        sys.stderr.write(f'{_STDIN_ARG}: cannot write ({exc})\n')
        return False
    return True


def _run_stdin(args: argparse.Namespace) -> Literal[0, 1]:
    """Unwrap one document read from standard input and write it to stdout."""
    write_to_stderr = sys.stderr.write
    # stdout carries the document on this path, so it cannot also carry a
    # report. Both flags that would put one there are refused rather than
    # ignored, and `--write` has no file to rewrite in the first place.
    refused = [
        flag
        for flag, given in (('--write', args.write), ('--json', args.json))
        if given
    ]
    if refused:
        write_to_stderr(f'{" and ".join(refused)} cannot be used with {_STDIN_ARG}\n')
        return 1
    if len(args.paths) > 1 or args.files_from is not None:
        write_to_stderr(
            f'{_STDIN_ARG} reads one document and excludes every other path\n'
        )
        return 1
    # `sys.stdin.buffer` rather than `sys.stdin`, and refused outright when
    # there is no buffer to read. A replaced stream -- a caller embedding
    # `main`, a harness swapping in `StringIO` -- may carry only text, and text
    # arrives through a layer that has already translated CRLF to LF. Declining
    # is the honest answer: a document that quietly lost its endings is worse
    # than one this run said it could not read.
    stream = getattr(sys.stdin, 'buffer', None)
    if stream is None:
        write_to_stderr(f'{_STDIN_ARG}: cannot read (no byte stream)\n')
        return 1
    try:
        original = stream.read().decode('utf-8')
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        # All three, for the reason the file path catches the first two: a read
        # that failed left through a traceback rather than the diagnostic and
        # the exit code every other unreadable input gets. `ValueError` because
        # a stream someone else closed raises that rather than `OSError`, which
        # `_write_document` already accounted for on the way out.
        write_to_stderr(f'{_STDIN_ARG}: cannot read ({_describe_error(exc)})\n')
        return 1
    if _is_transcript_like_markdown(original):
        content, removed, unclosed = original, 0, None
    else:
        result = unwrap_markdown_prose(original)
        content = result.content
        removed = result.line_breaks_removed
        unclosed = result.unclosed_ignore_start
    if unclosed is not None:
        write_to_stderr(
            f'{_STDIN_ARG}:{unclosed}: unclosed unwrap-ignore-start, '
            'exempting the rest of the document\n',
        )
    changed = content != original
    if changed:
        # To stderr, because stdout is the document. The report is still worth
        # emitting: a caller piping into a file wants to know something moved.
        write_to_stderr(f'{_STDIN_ARG}: removed {removed} manual line break(s)\n')
    if not _write_document(content):
        return 1
    return 1 if args.fail_on_change and changed else 0


def main(argv: Sequence[str] | None = None) -> Literal[0, 1]:
    """Run the Markdown prose unwrap command."""
    _pin_stream_newlines()
    args = _build_parser().parse_args(argv)
    if _STDIN_ARG in args.paths:
        return _run_stdin(args)
    reports: list[FileReport] = []
    warnings: list[str] = []
    raw_paths, errors = _collect_input_paths(args)
    rules, ignore_errors = _build_ignore_rules(args)
    errors.extend(ignore_errors)
    append_to_reports = reports.append
    append_to_errors = errors.append
    for raw in raw_paths:
        # Filtered here rather than inside any one discovery path, so exclusion
        # means the same thing whether the name arrived as an argument, through
        # `--files-from`, or from a walk. An excluded file leaves no report and
        # no error and so cannot trip `--fail-on-change`: exclusion is a
        # statement about scope, and a file that was never in scope has nothing
        # to fail about.
        if rules.excludes(raw):
            continue
        path = Path(raw)
        try:
            if path.is_symlink() or not path.exists() or not path.is_file():
                continue
        except OSError:
            # A path the tool cannot stat cannot be shown to be a regular file,
            # so it is out of scope the way a missing one is. Not merely
            # defensive: `Path.is_symlink` re-raises anything outside its own
            # ignore list of ENOENT, ENOTDIR, EBADF and ELOOP, so a name too
            # long for the filesystem left through a traceback with empty
            # stdout — abandoning every path after it, which is the exact
            # failure the errors list exists to prevent one level down.
            # Reporting it instead was the alternative and was declined,
            # because nothing here can tell an over-long name from a name that
            # simply does not exist, and the second is already silent.
            continue
        try:
            append_to_reports(
                _process_file(path, write=args.write, warnings=warnings),
            )
        except (OSError, UnicodeDecodeError) as exc:
            # Reported rather than raised. Only `UnicodeDecodeError` was caught
            # here, so a file the process could not open — mode 000, a dangling
            # mount, a name too long for the filesystem — left through a
            # traceback, abandoning every other path in the same run. A
            # formatter given twenty files must not decline to format nineteen
            # of them because the first was unreadable.
            append_to_errors(f'{path.as_posix()}: cannot read ({_describe_error(exc)})')

    payload = {
        'changed': any(report.changed for report in reports),
        'files': [asdict(report) for report in reports],
        'errors': errors,
        # Its own key rather than an entry in `errors`, because the two decide
        # different things: a non-empty `errors` is an exit code, and this is
        # not. Formatted strings rather than a line number per file, so the
        # payload carries the sentence a reader gets instead of asking every
        # consumer to compose one.
        'warnings': warnings,
    }
    write_to_stdout = sys.stdout.write
    if args.json:
        write_to_stdout(json.dumps(payload, indent=2, sort_keys=True))
        write_to_stdout('\n')
    else:
        for report in reports:
            if report.changed:
                write_to_stdout(
                    f'{report.path}: removed {report.line_breaks_removed} '
                    'manual line break(s)\n',
                )
        write_to_stderr = sys.stderr.write
        for warning in warnings:
            write_to_stderr(f'{warning}\n')
        for error in errors:
            write_to_stderr(f'{error}\n')
    # `pre-commit` notices a hook rewriting a file and fails the run itself, so
    # the framework path needs no help. A GitHub Action has no such wrapper:
    # without this, a workflow step that reformatted every file still reports
    # success, which is the one outcome a check must never produce.
    if args.fail_on_change and payload['changed']:
        return 1
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
