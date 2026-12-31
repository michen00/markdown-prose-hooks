//! The containers around a line, and the fenced code block open in them.
//!
//! Ports `_FenceTracker` and its two helpers. A fence belongs to the quotes and
//! list items it opens in, and it closes on a fence line inside them. A line
//! outside its quote ends it unclosed. A line outside its list item leaves it in
//! doubt: a renderer ends the fence there, and an author who writes the code at
//! the margin does not. Every line below stays as written, until a quote around
//! that item ends. When a line is outside several containers, the outermost of
//! them decides. The tracker reads every line that the front matter, HTML and
//! fence branches of the main loop leave to it.
//!
//! `Fences` holds two trackers, because a fence line between an HTML tag and the
//! next blank line is HTML to a renderer and a fence to its author.

use std::borrow::Cow;

use crate::code_span::contains_unmasked_pipe;
use crate::scan::{
    is_atx_heading, is_closing_fence, is_html_literal, is_link_reference, is_setext_line,
    is_strict_thematic_break, match_bare_list_marker, match_blockquote, match_list_marker,
    match_opening_fence, starts_html_block,
};

/// `_QUOTE`: a blockquote's entry in a container stack, where a list item's is
/// the number of columns that indent its content.
const QUOTE: usize = 0;

/// `_INTERRUPTING_MARKERS`: the list markers that may interrupt a paragraph,
/// leading zeros aside.
const INTERRUPTING_MARKERS: [&str; 5] = ["-", "+", "*", "1.", "1)"];

/// `_FenceTracker`: what the lines read so far leave open.
// Each flag is one fact about the lines read so far, as in the Python.
#[allow(clippy::struct_excessive_bools)]
#[derive(Default)]
struct FenceTracker {
    /// Outermost first: `QUOTE`, or the columns that indent a list item's content.
    containers: Vec<usize>,
    fence: Option<(char, usize)>,
    in_doubt: bool,
    /// A paragraph may continue on a line outside its containers.
    in_paragraph: bool,
    /// A list item that holds nothing yet ends at a blank line.
    in_empty_item: bool,
    /// Whether HTML that runs to a blank line hides the fence lines in it.
    reads_html: bool,
    in_html: bool,
}

impl FenceTracker {
    /// Is `body` inside the open fence, or the line that closes it?
    fn holds(&mut self, body: &str) -> bool {
        let Some((fence_char, fence_len)) = self.fence else {
            return false;
        };
        let line = expand_tabs(body);
        let (mut depth, inner) = peel_containers(&line, &self.containers);
        if depth < self.containers.len() {
            if self.containers[depth] == QUOTE {
                self.fence = None;
                self.in_doubt = false;
                return false;
            }
            while depth > 0 && self.containers[depth - 1] != QUOTE {
                depth -= 1;
            }
            self.containers.truncate(depth);
            self.in_doubt = true;
        } else if !self.in_doubt && is_closing_fence(inner, fence_char, fence_len) {
            self.fence = None;
        }
        // A renderer reads a line in doubt as text, so a paragraph may be open.
        self.in_paragraph = self.in_doubt && !inner.trim_matches(' ').is_empty();
        true
    }

    /// Read `body`, a line outside any fence. Does it open one?
    fn opens(&mut self, body: &str) -> bool {
        if self.in_html {
            return false;
        }
        let line = expand_tabs(body);
        let (depth, mut inner) = peel_containers(&line, &self.containers);
        let inside = depth == self.containers.len();
        let mut after_paragraph = std::mem::take(&mut self.in_paragraph);
        let mut after_empty_item = std::mem::take(&mut self.in_empty_item);
        let mut opened = Vec::new();
        while let Some((width, rest)) = match_container(inner, after_paragraph && inside) {
            opened.push(width);
            inner = rest;
            after_paragraph = false;
            after_empty_item = false;
        }
        let stripped = inner.trim_matches(' ');
        if stripped.is_empty() {
            self.in_empty_item = opened.last().is_some_and(|width| *width != QUOTE);
        } else if let Some(fence) = match_opening_fence(inner) {
            self.fence = Some(fence);
        } else if inner.starts_with("    ") {
            self.in_paragraph = after_paragraph;
        } else {
            let mut html = stripped.starts_with('<');
            if html && self.reads_html {
                // Renderers differ on a lone tag below a list item or a quote that
                // ends there, so it counts as HTML.
                html = starts_html_block(stripped, after_paragraph && inside);
                self.in_html = html && !is_html_literal(stripped);
            }
            self.in_paragraph = !(html
                // Some renderers read a lone tag below one of these as HTML.
                || (self.reads_html
                    && (contains_unmasked_pipe(stripped) || is_link_reference(stripped)))
                || is_atx_heading(stripped)
                || is_strict_thematic_break(stripped)
                || (after_paragraph && inside && is_setext_line(stripped)));
        }
        if !(after_paragraph && self.in_paragraph) {
            let ends_empty_item = stripped.is_empty() && after_empty_item && inside;
            self.containers
                .truncate(depth - usize::from(ends_empty_item));
            self.containers.append(&mut opened);
        }
        self.fence.is_some()
    }

    /// End the HTML if `body` is blank or outside its containers.
    fn leave_html(&mut self, body: &str) {
        if self.in_html {
            let line = expand_tabs(body);
            let (depth, inner) = peel_containers(&line, &self.containers);
            self.in_html = depth == self.containers.len() && !inner.trim_matches(' ').is_empty();
        }
    }
}

/// `_Fences`: the code fences as a renderer reads them, and as their author wrote
/// them. A line is code when either reading says so.
pub struct Fences {
    rendered: FenceTracker,
    written: FenceTracker,
}

impl Default for Fences {
    fn default() -> Self {
        Self {
            rendered: FenceTracker {
                reads_html: true,
                ..FenceTracker::default()
            },
            written: FenceTracker::default(),
        }
    }
}

impl Fences {
    /// Does either reading hold a fence in doubt?
    #[must_use]
    pub fn in_doubt(&self) -> bool {
        self.rendered.in_doubt || self.written.in_doubt
    }

    /// Is `body` inside an open fence, or the line that closes it?
    pub fn holds(&mut self, body: &str) -> bool {
        let (rendered, written) = (self.rendered.holds(body), self.written.holds(body));
        if written && !rendered {
            self.rendered.opens(body);
        } else if rendered && !written {
            self.written.opens(body);
        }
        rendered || written
    }

    /// Read `body`, a line outside any fence. Does it open one?
    pub fn opens(&mut self, body: &str) -> bool {
        let (rendered, written) = (self.rendered.opens(body), self.written.opens(body));
        rendered || written
    }

    /// End the HTML if `body` is blank or outside its containers.
    pub fn leave_html(&mut self, body: &str) {
        self.rendered.leave_html(body);
    }
}

/// `str.expandtabs(4)`, for a line that carries no line ending.
fn expand_tabs(body: &str) -> Cow<'_, str> {
    if !body.contains('\t') {
        return Cow::Borrowed(body);
    }
    let mut expanded = String::with_capacity(body.len() + 8);
    let mut column = 0;
    for c in body.chars() {
        let (fill, width) = if c == '\t' {
            (' ', 4 - column % 4)
        } else {
            (c, 1)
        };
        expanded.extend(std::iter::repeat_n(fill, width));
        column += width;
    }
    Cow::Owned(expanded)
}

/// `_match_container`: the container `body` opens with, and what follows its marker.
fn match_container(body: &str, interrupts: bool) -> Option<(usize, &str)> {
    if let Some((_, rest)) = match_blockquote(body) {
        return Some((QUOTE, rest));
    }
    let marker = match_bare_list_marker(body)?;
    if is_strict_thematic_break(body) {
        return None;
    }
    let empty = body[marker.end..].trim_matches(' ').is_empty();
    let number = body[marker.clone()].trim_start_matches('0');
    if interrupts && (empty || !INTERRUPTING_MARKERS.contains(&number)) {
        return None;
    }
    let width = if empty {
        marker.end + 1
    } else {
        match_list_marker(body)?.1
    };
    Some((width, body.get(width..).unwrap_or_default()))
}

/// `_peel_containers`: how many of `containers` hold `body`, and the rest of it.
fn peel_containers<'a>(body: &'a str, containers: &[usize]) -> (usize, &'a str) {
    let mut inner = body;
    for (depth, &width) in containers.iter().enumerate() {
        inner = if width == QUOTE {
            match match_blockquote(inner) {
                Some((_, rest)) => rest,
                None => return (depth, inner),
            }
        } else if inner.bytes().take(width).all(|b| b == b' ') {
            inner.get(width..).unwrap_or_default()
        } else {
            return (depth, inner);
        };
    }
    (containers.len(), inner)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_tab_expands_to_the_next_multiple_of_four() {
        assert_eq!(expand_tabs("\t```"), "    ```");
        assert_eq!(expand_tabs(">\t```"), ">   ```");
        assert_eq!(expand_tabs("-  \tx"), "-   x");
        assert_eq!(expand_tabs("1234\tx"), "1234    x");
        assert_eq!(expand_tabs("\t\tx"), "        x");
        // Columns count characters and not bytes.
        assert_eq!(expand_tabs("\u{e9}\tx"), "\u{e9}   x");
        assert_eq!(expand_tabs("no tab"), "no tab");
    }
}
