//! Structural line matchers: what a line *is*, before anything decides what to
//! do with it.
//!
//! Each function ports one compiled pattern or one small helper from
//! `src/markdown_prose_hooks/unwrap.py`, and the pattern it answers to is named
//! in its documentation. Nothing here holds state or reads more than the line it
//! is given.
//!
//! Every expected value in the tests below was produced by running the Python
//! rather than by reading the pattern. Reading a regex and writing down what it
//! ought to do reproduces the reader's misunderstanding in a second language,
//! which is the one failure a second implementation is supposed to catch.

use std::ops::Range;

/// Python's `str.isspace()`, `str.strip()`, and `\s` on a `str` pattern.
///
/// One set of 29 code points, verified identical across all three on 3.10, 3.11,
/// 3.12, 3.13 and 3.14, re-measured 2026-09-04: the Unicode `White_Space`
/// property plus the four C0 separators
/// `U+001C`-`U+001F`. Rust's `char::is_whitespace` is `White_Space` alone, 25
/// points, so `str::trim` is not `str.strip()` and is never used to port it.
///
/// Written out rather than delegated to `char::is_whitespace` plus the four,
/// because this predicate decides parity and should not depend on which Unicode
/// version the compiler shipped with. `python_whitespace_matches_rusts_view`
/// below is the drift detector for that choice.
#[must_use]
pub fn is_python_space(c: char) -> bool {
    matches!(c,
        '\u{9}'..='\u{d}'        // tab, newline, vertical tab, form feed, return
        | '\u{1c}'..='\u{1f}'    // file, group, record, unit separator
        | '\u{20}'               // space
        | '\u{85}'               // next line
        | '\u{a0}'               // no-break space
        | '\u{1680}'             // ogham space mark
        | '\u{2000}'..='\u{200a}'
        | '\u{2028}'             // line separator
        | '\u{2029}'             // paragraph separator
        | '\u{202f}'             // narrow no-break space
        | '\u{205f}'             // medium mathematical space
        | '\u{3000}'             // ideographic space
    )
}

/// Python's `str.strip()`.
#[must_use]
pub fn py_trim(s: &str) -> &str {
    s.trim_matches(is_python_space)
}

/// Python's `str.lstrip()`.
#[must_use]
pub fn py_trim_start(s: &str) -> &str {
    s.trim_start_matches(is_python_space)
}

/// Python's `str.rstrip()`.
#[must_use]
pub fn py_trim_end(s: &str) -> &str {
    s.trim_end_matches(is_python_space)
}

/// `_split_eol`: return `(body, eol)` where `eol` is `\r\n`, `\n`, `\r` or empty.
#[must_use]
pub fn split_eol(line: &str) -> (&str, &str) {
    // `\r\n` first, or a CRLF line reports a `\n` terminator and keeps the `\r`
    // as the last byte of its body.
    for eol in ["\r\n", "\n", "\r"] {
        if let Some(body) = line.strip_suffix(eol) {
            return (body, eol);
        }
    }
    (line, "")
}

/// `_split_byte_order_mark`: the mark `text` starts with, if any, and the rest.
#[must_use]
pub fn split_byte_order_mark(text: &str) -> (&str, &str) {
    let rest = text.strip_prefix('\u{feff}').unwrap_or(text);
    text.split_at(text.len() - rest.len())
}

/// `_split_lines(keepends=True)`: split on `\r\n`, `\n` and `\r`, and nothing else.
///
/// Deliberately not `str::lines` and deliberately not `str.splitlines`. Task 3
/// narrowed the specification to these three boundaries in both languages; a
/// vertical tab is content, and joining across one deleted it.
#[must_use]
pub fn py_splitlines_keepends(text: &str) -> Vec<&str> {
    // Scanning bytes is safe for exactly these two: `\r` and `\n` are ASCII, so
    // they never occur inside a multi-byte UTF-8 sequence and every index this
    // slices at is a character boundary.
    let bytes = text.as_bytes();
    let mut lines = Vec::new();
    let mut start = 0;
    let mut index = 0;
    while index < bytes.len() {
        let end = match bytes[index] {
            b'\r' if bytes.get(index + 1) == Some(&b'\n') => index + 2,
            b'\r' | b'\n' => index + 1,
            _ => {
                index += 1;
                continue;
            }
        };
        lines.push(&text[start..end]);
        index = end;
        start = end;
    }
    if start < bytes.len() {
        lines.push(&text[start..]);
    }
    lines
}

/// `_has_hard_break`: a trailing backslash or two trailing spaces.
#[must_use]
pub fn has_hard_break(body: &str) -> bool {
    body.ends_with('\\') || body.ends_with("  ")
}

/// `_front_matter_closers`: the lines that close the front matter on line one.
///
/// `---` opens YAML, closed by `---` or `...`, and `+++` opens TOML, closed only
/// by `+++`. A bare `---` is ambiguous between front matter and a thematic break,
/// so an opener only counts when one of its closers exists somewhere later, and
/// the slice is empty otherwise. The scan is unbounded on purpose: a bounded one
/// corrupts a long YAML header.
#[must_use]
pub fn front_matter_closers(lines: &[&str]) -> &'static [&'static str] {
    let Some(first) = lines.first() else {
        return &[];
    };
    let closers: &'static [&'static str] = match split_eol(first).0 {
        "---" => &["---", "..."],
        "+++" => &["+++"],
        _ => return &[],
    };
    if lines[1..]
        .iter()
        .any(|line| closers.contains(&split_eol(line).0))
    {
        closers
    } else {
        &[]
    }
}

/// `_MATCH_FENCE`: return `(fence_char, fence_len)` for a fenced code opener.
///
/// A line with another backtick after its opening backticks is text, not a fence.
#[must_use]
pub fn match_opening_fence(body: &str) -> Option<(char, usize)> {
    let bytes = body.as_bytes();
    let indent = leading_spaces(bytes);
    if indent > 3 {
        return None;
    }
    let fence_char = match bytes.get(indent) {
        Some(b'`') => '`',
        Some(b'~') => '~',
        _ => return None,
    };
    let run = bytes[indent..]
        .iter()
        .take_while(|b| **b == fence_char as u8)
        .count();
    let is_text = fence_char == '`' && body[indent + run..].contains('`');
    (run >= 3 && !is_text).then_some((fence_char, run))
}

/// `_is_closing_fence`: does `body` close a fence of this character and length?
#[must_use]
pub fn is_closing_fence(body: &str, fence_char: char, fence_len: usize) -> bool {
    let stripped = body.trim_start_matches(' ');
    if body.len() - stripped.len() > 3 {
        return false;
    }
    // Both fence characters are ASCII, so the bytes of the run are its length.
    let rest = stripped.trim_start_matches(fence_char);
    stripped.len() - rest.len() >= fence_len && rest.chars().all(|c| matches!(c, ' ' | '\t'))
}

/// `_MATCH_BLOCKQUOTE`: return `(prefix, rest)` for one blockquote level.
#[must_use]
pub fn match_blockquote(body: &str) -> Option<(&str, &str)> {
    let end = match_blockquote_once(body)?;
    Some((&body[..end], &body[end..]))
}

/// `_MATCH_BLOCKQUOTE_PREFIX`: the byte length of the whole marker stack.
#[must_use]
pub fn match_blockquote_prefix(body: &str) -> Option<usize> {
    let mut end = 0;
    // Each level consumes at least the `>`, so this always makes progress.
    while let Some(step) = match_blockquote_once(&body[end..]) {
        end += step;
    }
    (end > 0).then_some(end)
}

/// `_SUB_BLOCKQUOTE_PREFIX('', body)`: peel every blockquote level, or none.
///
/// The Python calls `re.sub`, whose default is replace-all, but the pattern is
/// anchored with `^` and compiled without `re.MULTILINE`, so it can only fire at
/// offset 0. A line further down a multi-line string keeps its marker.
#[must_use]
pub fn strip_blockquote_prefix(body: &str) -> &str {
    match match_blockquote_prefix(body) {
        Some(end) => &body[end..],
        None => body,
    }
}

/// `_split_blockquote_stack`: how many levels `body` opens with, and the rest.
///
/// Depth rather than the prefix text, because `>x`, `> x` and `  >  > x` are
/// one quote to every renderer. Counting `>` is exact, since the pattern
/// admits nothing else but spaces.
#[must_use]
pub fn split_blockquote_stack(body: &str) -> (usize, &str) {
    match match_blockquote_prefix(body) {
        Some(end) => (body[..end].matches('>').count(), &body[end..]),
        None => (0, body),
    }
}

/// `_peel_blockquote_levels`: `body` with up to `levels` levels taken off.
///
/// A literal's delimiter is read under the depth that armed it rather than
/// under the whole stack, because `>` closes a declaration and is also a
/// marker.
#[must_use]
pub fn peel_blockquote_levels(body: &str, levels: usize) -> &str {
    let mut rest = body;
    for _ in 0..levels {
        let Some(end) = match_blockquote_once(rest) else {
            break;
        };
        rest = &rest[end..];
    }
    rest
}

/// `_MATCH_LIST_MARKER`: return `(prefix, content_col, rest)`.
///
/// `content_col` is a byte offset, and since the narrowing to ASCII digits the
/// whole prefix is ASCII -- a bounded run of spaces, the marker, then one to
/// four spaces -- so it is also the character offset the Python reports. That
/// was not true while the marker could be a Devanagari digit.
///
/// Past four spaces, the content starts one space after the marker and the rest
/// indents a code block.
///
/// The trailing run here is **ASCII spaces only**, where `is_list_line` takes
/// any Python whitespace. They look like one predicate and are not: a tab after
/// the marker gives `None` here and `true` there.
#[must_use]
pub fn match_list_marker(body: &str) -> Option<(&str, usize, &str)> {
    let after_marker = match_bare_list_marker(body)?.end;
    let spaces = body.as_bytes()[after_marker..]
        .iter()
        .take_while(|b| **b == b' ')
        .count();
    let content_col = after_marker
        + match spaces {
            0 => return None,
            1..=4 => spaces,
            _ => 1,
        };
    Some((&body[..content_col], content_col, &body[content_col..]))
}

/// Where the marker sits in a line that starts like a list item.
///
/// The marker alone, whatever comes after it, because a marker may also end its
/// line.
#[must_use]
pub fn match_bare_list_marker(body: &str) -> Option<Range<usize>> {
    let bytes = body.as_bytes();
    let indent = leading_spaces(bytes);
    if indent > 3 {
        return None;
    }
    Some(indent..match_marker(bytes, indent)?)
}

/// `_MATCH_LIST`: a marker at column zero followed by any Python whitespace.
#[must_use]
pub fn is_list_line(body: &str) -> bool {
    let bytes = body.as_bytes();
    // No indent is accepted at all, unlike `match_list_marker`: callers hand
    // this one an already-stripped line.
    let Some(after_marker) = match_marker(bytes, 0) else {
        return false;
    };
    body[after_marker..]
        .chars()
        .next()
        .is_some_and(is_python_space)
}

/// `_MATCH_ALPHA_LIST`: `a.` / `b)` sub-enumerators, which CommonMark does not
/// treat as list markers but which are still load-bearing layout.
#[must_use]
pub fn is_alpha_list_line(body: &str) -> bool {
    let bytes = body.as_bytes();
    if !bytes.first().is_some_and(u8::is_ascii_alphabetic) {
        return false;
    }
    if !matches!(bytes.get(1), Some(b'.' | b')')) {
        return false;
    }
    // Exactly one whitespace character is required, not one or more -- the
    // pattern ends `\s` rather than `\s+`. With nothing after it in the pattern
    // that is the same acceptance, but it is worth not "fixing".
    body[2..].chars().next().is_some_and(is_python_space)
}

/// `_MATCH_SETEXT`: a run of `=` or a run of `-`, then whitespace to the end.
#[must_use]
pub fn is_setext_line(body: &str) -> bool {
    let Some(first) = body.chars().next() else {
        return false;
    };
    if first != '=' && first != '-' {
        return false;
    }
    // The alternation is `=+|-+`, so the run may not mix: `=-=` matches neither
    // branch. Trimming the first character's own run reproduces that.
    body.trim_start_matches(first).chars().all(is_python_space)
}

/// `_MATCH_THEMATIC`: three or more `-`, `*` or `_`, whitespace permitted between.
///
/// Mixing the three is accepted, which CommonMark does not do; that is the
/// Python's shape and this is a port, not a correction.
#[must_use]
pub fn is_thematic_break(body: &str) -> bool {
    // Each repetition is marker-then-whitespace, so the line cannot start with
    // whitespace however much of it follows a marker.
    if !body.starts_with(['-', '*', '_']) {
        return false;
    }
    let mut markers = 0usize;
    for c in body.chars() {
        if matches!(c, '-' | '*' | '_') {
            markers += 1;
        } else if !is_python_space(c) {
            return false;
        }
    }
    markers >= 3
}

/// `_MATCH_STRICT_THEMATIC`: CommonMark's own thematic break.
///
/// One character throughout, unlike `is_thematic_break`, and up to three spaces
/// in front of it.
#[must_use]
pub fn is_strict_thematic_break(body: &str) -> bool {
    let indent = leading_spaces(body.as_bytes());
    let rest = &body[indent..];
    let Some(marker @ ('-' | '*' | '_')) = rest.chars().next() else {
        return false;
    };
    indent <= 3
        && rest.chars().all(|c| c == marker || c == ' ')
        && rest.matches(marker).count() >= 3
}

/// `_MATCH_ATX_HEADING`: one to six `#`, then a space or the end of the line.
#[must_use]
pub fn is_atx_heading(body: &str) -> bool {
    let rest = body.trim_start_matches('#');
    (1..=6).contains(&(body.len() - rest.len())) && (rest.is_empty() || rest.starts_with(' '))
}

/// `_MATCH_LINK_REFERENCE`: `[label]:` with a non-empty label.
#[must_use]
pub fn is_link_reference(body: &str) -> bool {
    let Some(rest) = body.strip_prefix('[') else {
        return false;
    };
    // `[^\]]+` is greedy but cannot cross a `]`, so it always ends at the first
    // one; backtracking never reaches a later `]`.
    match rest.find(']') {
        None | Some(0) => false,
        Some(index) => rest[index + 1..].starts_with(':'),
    }
}

/// `_MATCH_HTML_TAG_NAME`: the tag name of an opening tag, case preserved.
#[must_use]
pub fn match_html_tag_name(body: &str) -> Option<&str> {
    Some(split_tag_name(body.strip_prefix('<')?)?.0)
}

/// The tag name that `rest` starts with, and what follows it.
fn split_tag_name(rest: &str) -> Option<(&str, &str)> {
    if !rest.as_bytes().first()?.is_ascii_alphabetic() {
        return None;
    }
    let end = rest
        .as_bytes()
        .iter()
        .position(|b| !(b.is_ascii_alphanumeric() || *b == b'-'))
        .unwrap_or(rest.len());
    Some(rest.split_at(end))
}

/// `match_opening_html_block`: the tag name of a block that stays open.
///
/// Two different lowercasings, and they are not interchangeable. The tag *name*
/// comes from `[a-zA-Z][a-zA-Z0-9-]*` and is ASCII by construction, so
/// `to_ascii_lowercase` is exact and cheap. The *line* is lowercased with
/// Python's full-Unicode `str.lower()`, which can change length and can fold
/// non-ASCII onto ASCII, so it needs `to_lowercase`.
#[must_use]
pub fn match_opening_html_block(body: &str) -> Option<String> {
    let stripped = py_trim(body);
    if !stripped.starts_with('<') {
        return None;
    }
    // `-->` cannot reach here past the check above; it is carried because the
    // Python carries it, and a port that drops a redundant guard invites the
    // next reader to wonder which one of them was wrong.
    for prefix in ["<!--", "-->", "<?", "<![", "<!", "</"] {
        if stripped.starts_with(prefix) {
            return None;
        }
    }
    if stripped.ends_with("/>") {
        return None;
    }
    let name = match_html_tag_name(stripped)?.to_ascii_lowercase();
    if stripped.to_lowercase().contains(&format!("</{name}>")) {
        return None;
    }
    Some(name)
}

/// `_is_html_literal`: does `stripped` start HTML that ends at a delimiter of its
/// own?
#[must_use]
pub fn is_html_literal(stripped: &str) -> bool {
    stripped.starts_with("<!")
        || stripped.starts_with("<?")
        || match_html_tag_name(stripped)
            .is_some_and(|name| is_raw_html_tag(&name.to_ascii_lowercase()))
}

/// `_starts_html_block`: does CommonMark start an HTML block at `stripped`?
///
/// A complete tag of any other name starts one only when it is alone on its line
/// and `interrupts` no paragraph.
#[must_use]
pub fn starts_html_block(stripped: &str, interrupts: bool) -> bool {
    is_html_literal(stripped)
        || is_html_block_tag(stripped)
        || (!interrupts && is_lone_html_tag(stripped))
}

/// `_MATCH_HTML_BLOCK_TAG`: a tag that starts an HTML block wherever it stands.
fn is_html_block_tag(body: &str) -> bool {
    let Some(rest) = body.strip_prefix('<') else {
        return false;
    };
    let Some((name, rest)) = split_tag_name(rest.strip_prefix('/').unwrap_or(rest)) else {
        return false;
    };
    HTML_BLOCK_TAGS
        .split(' ')
        .any(|tag| name.eq_ignore_ascii_case(tag))
        && (rest.is_empty() || rest.starts_with([' ', '>']) || rest.starts_with("/>"))
}

/// `_MATCH_LONE_HTML_TAG`: one complete tag, and nothing after it.
fn is_lone_html_tag(body: &str) -> bool {
    if let Some(rest) = body.strip_prefix("</") {
        return split_tag_name(rest).is_some_and(|(_, rest)| rest.trim_start_matches(' ') == ">");
    }
    let Some((_, mut rest)) = body.strip_prefix('<').and_then(split_tag_name) else {
        return false;
    };
    loop {
        let next = rest.trim_start_matches(' ');
        if matches!(next, ">" | "/>") {
            return true;
        }
        if next.len() == rest.len() {
            return false;
        }
        let Some(after) = strip_html_attribute(next) else {
            return false;
        };
        rest = after;
    }
}

/// `_HTML_ATTRIBUTE`: what follows the attribute that `body` starts with.
fn strip_html_attribute(body: &str) -> Option<&str> {
    if !body.starts_with(|c: char| c.is_ascii_alphabetic() || matches!(c, '_' | ':')) {
        return None;
    }
    let rest = body.trim_start_matches(|c: char| {
        c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ':' | '-')
    });
    let Some(value) = rest.trim_start_matches(' ').strip_prefix('=') else {
        return Some(rest);
    };
    let value = value.trim_start_matches(' ');
    for quote in ['"', '\''] {
        if let Some(quoted) = value.strip_prefix(quote) {
            return Some(quoted.split_once(quote)?.1);
        }
    }
    let after =
        value.trim_start_matches(|c| !matches!(c, ' ' | '"' | '\'' | '=' | '<' | '>' | '`'));
    (after.len() < value.len()).then_some(after)
}

/// `_match_opening_html_literal_terminator`: what would close a raw HTML literal.
#[must_use]
pub fn match_opening_html_literal_terminator(body: &str) -> Option<&'static str> {
    let stripped = py_trim_start(body);
    for (opener, terminator) in [
        (COMMENT_OPEN, COMMENT_CLOSE),
        ("<?", "?>"),
        ("<![CDATA[", "]]>"),
    ] {
        if let Some(tail) = stripped.strip_prefix(opener) {
            if !tail.contains(terminator) {
                return Some(terminator);
            }
        }
    }
    // A declaration such as `<!DOCTYPE html`. Python asks for `isascii() and
    // isupper()` on the third character, which together are exactly A-Z.
    let mut chars = stripped.chars();
    if chars.next() != Some('<') || chars.next() != Some('!') {
        return None;
    }
    let third = chars.next()?;
    (third.is_ascii_uppercase() && !chars.as_str().contains('>')).then_some(">")
}

/// `_COMMENT_OPEN`: the delimiter a comment opens on.
pub const COMMENT_OPEN: &str = "<!--";

/// `_COMMENT_CLOSE`: the delimiter it closes on.
pub const COMMENT_CLOSE: &str = "-->";

/// `_IGNORE_DIRECTIVE`: the line-level comment directive.
pub const IGNORE_DIRECTIVE: &str = "unwrap-ignore";

/// `_IGNORE_BLOCK_START`: the marker that opens an exempt region.
pub const IGNORE_BLOCK_START: &str = "unwrap-ignore-start";

/// `_IGNORE_BLOCK_END`: the marker that closes one.
pub const IGNORE_BLOCK_END: &str = "unwrap-ignore-end";

/// `_comment_directive`: the inner word of a single-line HTML comment.
///
/// This reads a comment that opens and closes on one line. `paragraph.rs`
/// reads one written across lines by the same three clauses. The whole
/// blockquote stack comes off every line, and every line carries the same
/// depth. The content, joined and trimmed, is the marker. The closing
/// delimiter ends its trimmed line. The caller compares the result exactly, so
/// a sentence about the directive is not a use of it and `unwrap-ignore-start`
/// is not `unwrap-ignore`. Taking the whole stack off lets a directive inside a
/// quote exempt a quoted paragraph, and makes the two forms agree at every
/// depth.
///
/// Python answers `''` where this answers `None` for `<!-->`, whose delimiters
/// overlap. Both are compared against non-empty names, so the two agree on every
/// question actually asked.
#[must_use]
pub fn comment_directive(body: &str) -> Option<&str> {
    let content = py_trim(strip_blockquote_prefix(body));
    let inner = content
        .strip_prefix(COMMENT_OPEN)
        .and_then(|rest| rest.strip_suffix(COMMENT_CLOSE))?;
    Some(py_trim(inner))
}

/// `_is_ignore_directive`: is `body` exactly the line-level ignore directive?
#[must_use]
pub fn is_ignore_directive(body: &str) -> bool {
    comment_directive(body) == Some(IGNORE_DIRECTIVE)
}

/// `_is_ignore_block_start`: is `body` exactly the region-opening marker?
#[must_use]
pub fn is_ignore_block_start(body: &str) -> bool {
    comment_directive(body) == Some(IGNORE_BLOCK_START)
}

/// `_is_ignore_block_end`: is `body` exactly the region-closing marker?
#[must_use]
pub fn is_ignore_block_end(body: &str) -> bool {
    comment_directive(body) == Some(IGNORE_BLOCK_END)
}

/// `_MATCH_GFM_ALERT`: `[!NOTE]`, `[!TIP]-`, and the rest of the alert syntax.
#[must_use]
pub fn is_gfm_alert(body: &str) -> bool {
    let Some(rest) = body.strip_prefix("[!") else {
        return false;
    };
    let bytes = rest.as_bytes();
    if !bytes.first().is_some_and(u8::is_ascii_uppercase) {
        return false;
    }
    let end = bytes
        .iter()
        .position(|b| !(b.is_ascii_uppercase() || b.is_ascii_digit() || matches!(b, b'_' | b'-')))
        .unwrap_or(bytes.len());
    let Some(tail) = rest[end..].strip_prefix(']') else {
        return false;
    };
    let tail = tail.strip_prefix(['+', '-']).unwrap_or(tail);
    // Python's `$` outside MULTILINE matches at the end of the string or just
    // before a newline that *is* the last character -- and only `\n`. A
    // trailing `\r` therefore fails where a trailing `\n` passes.
    tail.is_empty() || tail == "\n"
}

/// `_RAW_HTML_TAGS`: tags whose content is literal and must not be reflowed.
#[must_use]
pub fn is_raw_html_tag(name: &str) -> bool {
    matches!(name, "pre" | "script" | "style" | "textarea")
}

/// The names in `_MATCH_HTML_BLOCK_TAG`. Version 0.31 of CommonMark dropped
/// `source` and added `search`, and renderers follow either list.
const HTML_BLOCK_TAGS: &str = "\
    address article aside base basefont blockquote body caption center col \
    colgroup dd details dialog dir div dl dt fieldset figcaption figure footer \
    form frame frameset h1 h2 h3 h4 h5 h6 head header hr html iframe legend li \
    link main menu menuitem nav noframes ol optgroup option p param search \
    section source summary table tbody td tfoot th thead title tr track ul";

/// Count leading ASCII spaces, stopping at four so the caller can reject `> 3`.
fn leading_spaces(bytes: &[u8]) -> usize {
    bytes.iter().take(4).take_while(|b| **b == b' ').count()
}

/// One blockquote level at `body`'s start: the byte length it occupies.
fn match_blockquote_once(body: &str) -> Option<usize> {
    let bytes = body.as_bytes();
    let indent = leading_spaces(bytes);
    if indent > 3 || bytes.get(indent) != Some(&b'>') {
        return None;
    }
    let mut end = indent + 1;
    // ` ?`, at most one, which is why `>  a` yields a rest of ` a`.
    if bytes.get(end) == Some(&b' ') {
        end += 1;
    }
    Some(end)
}

/// The marker itself -- `[-+*]` or a run of ASCII digits then `.` or `)`.
///
/// Shared by `match_list_marker` and `is_list_line` because the marker half of
/// the two patterns is identical. What follows it is not, and each caller spells
/// its own trailing rule rather than taking one from here.
fn match_marker(bytes: &[u8], start: usize) -> Option<usize> {
    let mut cursor = start;
    match bytes.get(cursor)? {
        b'-' | b'+' | b'*' => return Some(cursor + 1),
        b'0'..=b'9' => {
            while matches!(bytes.get(cursor), Some(b'0'..=b'9')) {
                cursor += 1;
            }
        }
        _ => return None,
    }
    // `[0-9]+` is greedy and backtracking cannot help: giving a digit back only
    // exposes another digit, never the `.` or `)` the pattern needs next.
    match bytes.get(cursor) {
        Some(b'.' | b')') => Some(cursor + 1),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_ignore_directive_is_matched_exactly() {
        // The same values the Python pins, in the same order. A matcher-level
        // pin rather than only a corpus case: this is the boundary, and the two
        // implementations have to agree on it character for character. The last
        // two are the comments whose opening and closing delimiters overlap,
        // which a naive slice reads as an empty body.
        assert!(is_ignore_directive("<!-- unwrap-ignore -->"));
        assert!(is_ignore_directive("<!--unwrap-ignore-->"));
        assert!(is_ignore_directive("  <!--  unwrap-ignore  -->  "));
        assert!(is_ignore_directive("> <!-- unwrap-ignore -->"));
        assert!(is_ignore_directive(">> <!-- unwrap-ignore -->"));
        assert!(!is_ignore_directive("<!-- unwrap-ignore for now -->"));
        assert!(!is_ignore_directive("<!-- unwrap-ignore --> trailing"));
        assert!(!is_ignore_directive("unwrap-ignore"));
        assert!(!is_ignore_directive("<!-- unwrap-ignore"));
        assert!(!is_ignore_directive("<!-->"));
        assert!(!is_ignore_directive("<!---->"));
        // The region markers are different words, not longer spellings of this
        // one, which is what exact matching buys and a prefix test would lose.
        assert!(!is_ignore_directive("<!-- unwrap-ignore-start -->"));
        assert!(!is_ignore_directive("<!-- unwrap-ignore-end -->"));
    }

    #[test]
    fn the_region_markers_are_matched_exactly() {
        // The same values the Python pins, in the same order. Written out per
        // marker rather than looped, because what is being pinned is which
        // string means which thing -- a loop over a table of names would pass
        // just as happily with the two swapped.
        assert!(is_ignore_block_start("<!-- unwrap-ignore-start -->"));
        assert!(is_ignore_block_start("<!--unwrap-ignore-start-->"));
        assert!(is_ignore_block_start("  <!--  unwrap-ignore-start  -->  "));
        assert!(is_ignore_block_start("> <!-- unwrap-ignore-start -->"));
        assert!(!is_ignore_block_start(
            "<!-- unwrap-ignore-start for now -->"
        ));
        assert!(!is_ignore_block_start("<!-- unwrap-ignore -->"));
        assert!(!is_ignore_block_start("<!-- unwrap-ignore-end -->"));
        assert!(!is_ignore_block_start("<!-- unwrap-ignore-started -->"));
        assert!(is_ignore_block_end("<!-- unwrap-ignore-end -->"));
        assert!(is_ignore_block_end("<!--unwrap-ignore-end-->"));
        assert!(is_ignore_block_end("  <!--  unwrap-ignore-end  -->  "));
        assert!(is_ignore_block_end("> <!-- unwrap-ignore-end -->"));
        assert!(!is_ignore_block_end("<!-- unwrap-ignore -->"));
        assert!(!is_ignore_block_end("<!-- unwrap-ignore-start -->"));
        assert!(!is_ignore_block_end("<!-- unwrap-ignore-ended -->"));
    }

    #[test]
    fn python_whitespace_matches_rusts_view_plus_four() {
        // The drift detector for writing the set out by hand. If a future Rust
        // ships a changed `White_Space`, this fails here rather than silently
        // changing what the tool considers a blank line.
        for cp in 0..=0x10_FFFFu32 {
            let Some(c) = char::from_u32(cp) else {
                continue;
            };
            let expected = c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}');
            assert_eq!(is_python_space(c), expected, "disagreed on U+{cp:04X}");
        }
        assert_eq!(
            (0..=0x10_FFFFu32)
                .filter_map(char::from_u32)
                .filter(|c| is_python_space(*c))
                .count(),
            29
        );
    }

    #[test]
    fn python_whitespace_includes_the_c0_separators() {
        assert!(is_python_space('\u{1c}'));
        assert!(is_python_space('\u{1f}'));
        assert!(!'\u{1c}'.is_whitespace());
        assert_eq!(py_trim("\u{1c}a\u{1e}"), "a");
        assert_eq!("\u{1c}a\u{1e}".trim(), "\u{1c}a\u{1e}");
        // A no-break space is whitespace to Python and to Rust alike.
        assert_eq!(py_trim("\u{a0}a\u{a0}"), "a");
        assert_eq!(py_trim_start("\u{1c}a\u{1e}"), "a\u{1e}");
        assert_eq!(py_trim_end("\u{1c}a\u{1e}"), "\u{1c}a");
    }

    #[test]
    fn the_characters_that_fold_into_ascii_have_not_moved() {
        // `match_opening_html_block` lowercases a whole line and looks for an ASCII needle such
        // as `</script>`, so a character whose lowercase *contains* ASCII can complete one.
        // Twenty-six of those are `A`-`Z`. The other two are why the line takes `to_lowercase`
        // and not `to_ascii_lowercase`, and why the set is worth pinning here: it comes from
        // the Unicode tables the compiler shipped with, and the Python side pins the same list
        // against its own runtime, so the two agree by both answering to this list rather than
        // by two runtimes happening to match.
        //
        // `U+0130` folds to two code points. That is safe here only because the
        // fold feeds a containment test and never an offset.
        let folded: Vec<u32> = (0..=0x10_FFFFu32)
            .filter_map(char::from_u32)
            .filter(|c| {
                // The whole mapping against the whole original, not the first code
                // point against the char: a fold that expands while keeping the
                // original first -- `X` -> `Xy` -- differs from the char but leaves
                // `next()` equal to it, so a `next()` test would drop it here and keep
                // it on the Python side, where the comparison is `c.lower() != c`.
                // Folded once and reused, since `to_lowercase` walks the tables.
                let lowered: String = c.to_lowercase().collect();
                lowered != c.to_string() && lowered.chars().any(|x| x.is_ascii())
            })
            .map(u32::from)
            .collect();
        let expected: Vec<u32> = (u32::from('A')..=u32::from('Z'))
            .chain([0x130, 0x212A])
            .collect();
        assert_eq!(
            folded, expected,
            "lowercasing now maps a different set onto ASCII"
        );
    }

    #[test]
    fn an_ordered_list_marker_is_ascii_digits_only() {
        // The specification narrowed to `[0-9]`; `\d` was 650 code points on
        // 3.10 and 680 on 3.13, so there was no one Python behavior to port.
        assert!(is_list_line("1. x"));
        assert!(!is_list_line("\u{661}. x")); // ARABIC-INDIC ONE
        assert!(!is_list_line("\u{967}. x")); // DEVANAGARI ONE
        assert!(match_list_marker("\u{661}. x").is_none());
    }

    #[test]
    fn a_list_marker_reports_its_content_column() {
        // ASCII throughout since the narrowing, so this index is the same
        // number in characters and in bytes. It was not before.
        assert_eq!(match_list_marker("12. x"), Some(("12. ", 4, "x")));
        assert_eq!(match_list_marker("- x"), Some(("- ", 2, "x")));
        assert_eq!(match_list_marker("-  x"), Some(("-  ", 3, "x")));
        assert_eq!(match_list_marker("   - x"), Some(("   - ", 5, "x")));
        assert_eq!(match_list_marker("-    x"), Some(("-    ", 5, "x")));
        assert_eq!(match_list_marker("-     x"), Some(("- ", 2, "    x")));
        assert_eq!(match_list_marker("    - x"), None);
        assert_eq!(match_list_marker("-x"), None);
        assert_eq!(match_list_marker("1.x"), None);
        assert_eq!(match_list_marker("1a. x"), None);
    }

    #[test]
    fn list_marker_needs_a_space_where_list_line_takes_any_whitespace() {
        assert!(match_list_marker("-\tx").is_none());
        assert!(is_list_line("-\tx"));
        // And any Unicode whitespace, not merely a tab.
        assert!(is_list_line("*\u{a0}x"));
        // `is_list_line` accepts no indent at all.
        assert!(!is_list_line(" - x"));
    }

    #[test]
    fn an_alpha_enumerator_needs_one_whitespace() {
        assert!(is_alpha_list_line("a. x"));
        assert!(is_alpha_list_line("a) x"));
        assert!(is_alpha_list_line("a.\tx"));
        assert!(is_alpha_list_line("A. x"));
        assert!(!is_alpha_list_line("a.x"));
        assert!(!is_alpha_list_line("ab. x"));
        assert!(!is_alpha_list_line("a."));
    }

    #[test]
    fn a_closing_fence_tolerates_only_spaces_and_tabs_after_it() {
        assert!(is_closing_fence("```", '`', 3));
        assert!(is_closing_fence("   ```", '`', 3));
        assert!(is_closing_fence("````", '`', 3));
        assert!(is_closing_fence("``` \t ", '`', 3));
        assert!(is_closing_fence("~~~~", '~', 3));
        assert!(!is_closing_fence("``` ```", '`', 3));
        assert!(!is_closing_fence("~~~ ~~", '~', 3));
        assert!(!is_closing_fence("```\u{1c}", '`', 3));
        assert!(!is_closing_fence("```\u{a0}", '`', 3));
        assert!(!is_closing_fence("    ```", '`', 3));
        assert!(!is_closing_fence("```x", '`', 3));
        assert!(!is_closing_fence("``", '`', 3));
    }

    #[test]
    fn an_opening_fence_reports_its_character_and_length() {
        assert_eq!(match_opening_fence("```"), Some(('`', 3)));
        assert_eq!(match_opening_fence("   ```"), Some(('`', 3)));
        assert_eq!(match_opening_fence("~~~~"), Some(('~', 4)));
        assert_eq!(match_opening_fence("```rust"), Some(('`', 3)));
        assert_eq!(match_opening_fence(" ~~~ "), Some(('~', 3)));
        assert_eq!(match_opening_fence("~~~ a `b`"), Some(('~', 3)));
        assert_eq!(match_opening_fence("```a``` b"), None);
        assert_eq!(match_opening_fence("```` a`"), None);
        assert_eq!(match_opening_fence("    ```"), None);
        assert_eq!(match_opening_fence("``"), None);
        assert_eq!(match_opening_fence("`~`"), None);
    }

    #[test]
    fn split_eol_recognizes_the_three_boundaries() {
        assert_eq!(split_eol("a\r\n"), ("a", "\r\n"));
        assert_eq!(split_eol("a\n"), ("a", "\n"));
        assert_eq!(split_eol("a\r"), ("a", "\r"));
        assert_eq!(split_eol("a"), ("a", ""));
        assert_eq!(split_eol("\r\n"), ("", "\r\n"));
        assert_eq!(split_eol(""), ("", ""));
    }

    #[test]
    fn splitlines_is_narrow_per_the_specification() {
        // Task 3 narrowed both implementations to three boundaries, so a
        // vertical tab and a line separator are both content.
        assert_eq!(py_splitlines_keepends("a\u{b}b\n"), vec!["a\u{b}b\n"]);
        assert_eq!(py_splitlines_keepends("a\u{2028}b\n"), vec!["a\u{2028}b\n"]);
        assert_eq!(py_splitlines_keepends("a\r\nb\n"), vec!["a\r\n", "b\n"]);
        assert_eq!(py_splitlines_keepends("a\rb"), vec!["a\r", "b"]);
        assert_eq!(py_splitlines_keepends("a\n\n"), vec!["a\n", "\n"]);
        assert_eq!(py_splitlines_keepends(""), [] as [&str; 0]);
        assert_eq!(py_splitlines_keepends("a"), vec!["a"]);
    }

    #[test]
    fn a_hard_break_is_a_backslash_or_two_spaces() {
        assert!(has_hard_break("a  "));
        assert!(has_hard_break("a\\"));
        assert!(has_hard_break("  "));
        assert!(!has_hard_break("a "));
        assert!(!has_hard_break("a"));
        assert!(!has_hard_break(""));
    }

    #[test]
    fn a_text_starts_with_at_most_one_byte_order_mark() {
        assert_eq!(split_byte_order_mark("\u{feff}a"), ("\u{feff}", "a"));
        assert_eq!(
            split_byte_order_mark("\u{feff}\u{feff}a"),
            ("\u{feff}", "\u{feff}a")
        );
        assert_eq!(split_byte_order_mark("a\u{feff}"), ("", "a\u{feff}"));
        assert_eq!(split_byte_order_mark(""), ("", ""));
    }

    #[test]
    fn front_matter_needs_a_reachable_closer() {
        let opens = |lines: &[&str]| !front_matter_closers(lines).is_empty();
        assert!(opens(&["---\n", "a: 1\n", "---\n"]));
        assert!(opens(&["---\n", "...\n"]));
        assert!(opens(&["---\r\n", "---\r\n"]));
        assert!(!opens(&["---\n", "a: 1\n"]));
        assert!(!opens(&[]));
        // A trailing space on the opener is not `---`.
        assert!(!opens(&["--- \n", "---\n"]));
    }

    #[test]
    fn toml_front_matter_closes_only_on_plus_signs() {
        let none: &[&str] = &[];
        assert_eq!(
            front_matter_closers(&["+++\n", "a = 1\n", "+++\n"]),
            ["+++"]
        );
        assert_eq!(front_matter_closers(&["+++\r\n", "+++\r\n"]), ["+++"]);
        assert_eq!(front_matter_closers(&["+++\n", "a = 1\n", "---\n"]), none);
        assert_eq!(front_matter_closers(&["+++\n", "a = 1\n", "...\n"]), none);
        assert_eq!(front_matter_closers(&["+++\n", "a = 1\n"]), none);
    }

    #[test]
    fn a_blockquote_takes_one_level_and_at_most_one_space() {
        assert_eq!(match_blockquote("> a"), Some(("> ", "a")));
        assert_eq!(match_blockquote(">a"), Some((">", "a")));
        assert_eq!(match_blockquote("   > a"), Some(("   > ", "a")));
        assert_eq!(match_blockquote(">"), Some((">", "")));
        assert_eq!(match_blockquote(">  a"), Some(("> ", " a")));
        assert_eq!(match_blockquote(">  \ta"), Some(("> ", " \ta")));
        assert_eq!(match_blockquote(">\ta"), Some((">", "\ta")));
        assert_eq!(match_blockquote("    > a"), None);
        assert_eq!(match_blockquote("a"), None);
    }

    #[test]
    fn a_blockquote_prefix_strip_fires_at_most_once() {
        // Anchored and not MULTILINE, so despite re.sub's replace-all default
        // it cannot fire past offset 0.
        assert_eq!(strip_blockquote_prefix("> > a"), "a");
        assert_eq!(strip_blockquote_prefix("a\n> b"), "a\n> b");
        assert_eq!(strip_blockquote_prefix(">>a"), "a");
        assert_eq!(strip_blockquote_prefix("   >   > a"), "a");
        assert_eq!(strip_blockquote_prefix("> "), "");
        assert_eq!(strip_blockquote_prefix("    > a"), "    > a");
        assert_eq!(match_blockquote_prefix("> > a"), Some(4));
        assert_eq!(match_blockquote_prefix("   >   > a"), Some(9));
        assert_eq!(match_blockquote_prefix("no marker"), None);
    }

    #[test]
    fn a_blockquote_depth_counts_markers_and_not_spaces() {
        // The three ways of writing two levels answer alike. Four leading spaces
        // is an indented code block and no quote, so it answers zero.
        assert_eq!(split_blockquote_stack("> > a"), (2, "a"));
        assert_eq!(split_blockquote_stack(">>a"), (2, "a"));
        assert_eq!(split_blockquote_stack("   >   > a"), (2, "a"));
        assert_eq!(split_blockquote_stack(">x"), (1, "x"));
        assert_eq!(split_blockquote_stack("> "), (1, ""));
        assert_eq!(split_blockquote_stack(">>> x"), (3, "x"));
        assert_eq!(split_blockquote_stack("    > a"), (0, "    > a"));
        assert_eq!(split_blockquote_stack("no marker"), (0, "no marker"));
    }

    #[test]
    fn a_peel_takes_only_the_levels_asked_for() {
        // The `>` a declaration closes on survives a one-level peel, where the
        // whole-stack split above reads it as a second marker.
        assert_eq!(peel_blockquote_levels("> >", 1), ">");
        assert_eq!(peel_blockquote_levels(">>> >", 2), "> >");
        assert_eq!(peel_blockquote_levels(">> a", 2), "a");
        assert_eq!(peel_blockquote_levels("> a", 3), "a");
        assert_eq!(peel_blockquote_levels("> a", 0), "> a");
    }

    #[test]
    fn a_setext_run_may_not_mix_its_character() {
        assert!(is_setext_line("==="));
        assert!(is_setext_line("---"));
        assert!(is_setext_line("=== "));
        assert!(is_setext_line("===\n"));
        assert!(is_setext_line("===\r\n"));
        assert!(is_setext_line("===\n\n"));
        // `\s*` absorbs a lone carriage return and `$` then matches at the end.
        assert!(is_setext_line("===\r"));
        assert!(!is_setext_line("=-="));
        assert!(!is_setext_line("= ="));
        assert!(!is_setext_line(""));
    }

    #[test]
    fn a_thematic_break_counts_three_markers_and_may_mix_them() {
        assert!(is_thematic_break("---"));
        assert!(is_thematic_break("***"));
        assert!(is_thematic_break("___"));
        assert!(is_thematic_break("- - -"));
        assert!(is_thematic_break("---\n"));
        // Mixing is accepted here where CommonMark rejects it; this is a port.
        assert!(is_thematic_break("-*_"));
        // The separator is Python whitespace, so a no-break space counts.
        assert!(is_thematic_break("-\u{a0}-\u{a0}-"));
        assert!(!is_thematic_break("--"));
        assert!(!is_thematic_break(" ---"));
        assert!(!is_thematic_break("---x"));
    }

    #[test]
    fn a_strict_thematic_break_may_not_mix_its_markers() {
        assert!(is_strict_thematic_break("---"));
        assert!(is_strict_thematic_break("   * * * "));
        assert!(is_strict_thematic_break("_  _  _"));
        assert!(!is_strict_thematic_break("-*_"));
        assert!(!is_strict_thematic_break("- * * *"));
        assert!(!is_strict_thematic_break("--"));
        assert!(!is_strict_thematic_break("    ---"));
        assert!(!is_strict_thematic_break("-\u{a0}-\u{a0}-"));
    }

    #[test]
    fn an_atx_heading_takes_one_to_six_hashes_and_a_space() {
        assert!(is_atx_heading("# a"));
        assert!(is_atx_heading("###### a"));
        assert!(is_atx_heading("#"));
        assert!(!is_atx_heading("#a"));
        assert!(!is_atx_heading("####### a"));
        assert!(!is_atx_heading("a"));
    }

    #[test]
    fn a_link_reference_needs_a_non_empty_label() {
        assert!(is_link_reference("[a]: b"));
        assert!(is_link_reference("[a]:"));
        // A backslash is not an escape to this pattern; the `]` still ends it.
        assert!(is_link_reference("[a\\]: b"));
        assert!(!is_link_reference("[]: b"));
        assert!(!is_link_reference("[a] b"));
        assert!(!is_link_reference("a]: b"));
    }

    #[test]
    fn a_tag_name_keeps_its_case_and_starts_with_a_letter() {
        assert_eq!(match_html_tag_name("<div>"), Some("div"));
        assert_eq!(match_html_tag_name("<my-tag x>"), Some("my-tag"));
        assert_eq!(match_html_tag_name("<DIV>"), Some("DIV"));
        assert_eq!(match_html_tag_name("<a"), Some("a"));
        assert_eq!(match_html_tag_name("<1div>"), None);
        assert_eq!(match_html_tag_name("< div>"), None);
        assert_eq!(match_html_tag_name("div"), None);
    }

    #[test]
    fn an_html_block_opener_rejects_what_closes_on_its_own_line() {
        assert_eq!(match_opening_html_block("<div>").as_deref(), Some("div"));
        assert_eq!(
            match_opening_html_block("  <div>  ").as_deref(),
            Some("div")
        );
        // No closing bracket is required: the pattern reads a name, not a tag.
        assert_eq!(match_opening_html_block("<div").as_deref(), Some("div"));
        assert_eq!(match_opening_html_block("<div>x</div>"), None);
        assert_eq!(match_opening_html_block("<br/>"), None);
        assert_eq!(match_opening_html_block("<!-- c -->"), None);
        assert_eq!(match_opening_html_block("</div>"), None);
        assert_eq!(match_opening_html_block("<?php"), None);
        assert_eq!(match_opening_html_block("<![CDATA["), None);
        assert_eq!(match_opening_html_block("<!DOCTYPE html>"), None);
        // Both lowercasings have to happen, in either direction of mismatch.
        assert_eq!(match_opening_html_block("<DIV>x</div>"), None);
        assert_eq!(match_opening_html_block("<div>x</DIV>"), None);
    }

    #[test]
    fn a_block_level_tag_starts_html_wherever_it_stands() {
        // The vectors `tests/test_unwrap.py` holds too, here and below.
        for line in [
            "<div>",
            "<DIV class=\"a\">",
            "</p>",
            "<hr/>",
            "<h1",
            "<td>a</td> b",
            "<search>",
            "<source src=\"a\">",
            "<pre>",
            "<!-- a",
            "<!DOCTYPE html>",
            "<?php",
        ] {
            assert!(starts_html_block(line, true), "{line}");
        }
    }

    #[test]
    fn any_other_tag_starts_html_only_alone_and_below_no_paragraph() {
        for line in [
            "<path>",
            "<divx>",
            "</pre>",
            "</path >",
            "<Foo />",
            "<a href=\"x > y\" b='c' d = e:f _g>",
            "<a b=c/>",
        ] {
            assert!(starts_html_block(line, false), "{line}");
            assert!(!starts_html_block(line, true), "{line}");
        }
        for line in [
            "<path> a",
            "<path",
            "<path/ >",
            "<https://a.example>",
            "<Tabs items={['a']}>",
            "<a b=>",
            "<a b=\"c>",
            "<a b=\"c\"d>",
            "<a 1b>",
            "</path a>",
            "<div:a>",
            "<1>",
            "< path>",
            "a <path>",
        ] {
            assert!(!starts_html_block(line, false), "{line}");
        }
    }

    #[test]
    fn an_html_literal_ends_at_a_delimiter_of_its_own() {
        for line in [
            "<!-- a -->",
            "<?php",
            "<!DOCTYPE html>",
            "<pre>",
            "<SCRIPT src=\"a\">",
        ] {
            assert!(is_html_literal(line), "{line}");
        }
        for line in ["<div>", "</div>", "</pre>", "<prefix>", "<Foo />"] {
            assert!(!is_html_literal(line), "{line}");
        }
    }

    #[test]
    fn a_literal_terminator_is_reported_only_while_it_is_still_open() {
        assert_eq!(
            match_opening_html_literal_terminator("<!-- open"),
            Some("-->")
        );
        assert_eq!(
            match_opening_html_literal_terminator("  <!-- open"),
            Some("-->")
        );
        assert_eq!(match_opening_html_literal_terminator("<?php"), Some("?>"));
        assert_eq!(
            match_opening_html_literal_terminator("<![CDATA[x"),
            Some("]]>")
        );
        assert_eq!(
            match_opening_html_literal_terminator("<!DOCTYPE html"),
            Some(">")
        );
        assert_eq!(
            match_opening_html_literal_terminator("<!-- closed -->"),
            None
        );
        assert_eq!(match_opening_html_literal_terminator("<?php ?>"), None);
        assert_eq!(match_opening_html_literal_terminator("<![CDATA[x]]>"), None);
        assert_eq!(
            match_opening_html_literal_terminator("<!DOCTYPE html>"),
            None
        );
        // The third character must be ASCII uppercase, so a lowercase one fails.
        assert_eq!(match_opening_html_literal_terminator("<!x"), None);
        assert_eq!(match_opening_html_literal_terminator("<!"), None);
    }

    #[test]
    fn a_gfm_alert_ends_at_the_end_or_before_one_trailing_newline() {
        assert!(is_gfm_alert("[!NOTE]"));
        assert!(is_gfm_alert("[!NOTE]+"));
        assert!(is_gfm_alert("[!NOTE]-"));
        assert!(is_gfm_alert("[!NOTE]\n"));
        assert!(is_gfm_alert("[!N0-T_E]"));
        // Python's `$` accepts one trailing `\n` and only `\n`.
        assert!(!is_gfm_alert("[!NOTE]\r"));
        assert!(!is_gfm_alert("[!NOTE]\n\n"));
        assert!(!is_gfm_alert("[!note]"));
        assert!(!is_gfm_alert("[!]"));
        assert!(!is_gfm_alert("[NOTE]"));
        assert!(!is_gfm_alert("[!NOTE]x"));
    }

    #[test]
    fn the_raw_html_tags_are_the_four_that_hold_literal_text() {
        for name in ["pre", "script", "style", "textarea"] {
            assert!(is_raw_html_tag(name));
        }
        assert!(!is_raw_html_tag("div"));
        assert!(!is_raw_html_tag("PRE"));
    }
}
