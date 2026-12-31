//! GFM tables: the two rows that open one, and the lines that end it.
//!
//! A row needs no pipe, so no test of one line can recognize it. The header and
//! the delimiter row open a table together, and every line below them is left as
//! written until one ends it.
//!
//! Every expected value in the tests below came from running the Python.

use crate::scan::{
    is_list_line, is_python_space, is_setext_line, is_thematic_break, match_list_marker,
    match_opening_fence, py_trim, split_blockquote_stack,
};

/// `_opens_table`: whether two lines are the first two rows of a table.
///
/// GitHub also wants as many cells in one as in the other, but an author who
/// drops a cell still means a table.
#[must_use]
pub fn opens_table(header: &str, delimiter: &str) -> bool {
    let row = py_trim(split_blockquote_stack(delimiter).1);
    // Hyphens alone underline a heading, and a hyphen before a space is a bullet.
    if !is_delimiter_row(row) || is_setext_line(row) || is_list_line(row) {
        return false;
    }
    let mut content = split_blockquote_stack(header).1;
    while let Some((_, _, rest)) = match_list_marker(content) {
        content = split_blockquote_stack(rest).1;
    }
    !ends_table(content)
}

/// `_ends_table`: whether `body` ends the table above it.
///
/// Every line named here ends a paragraph too, so a table never lets lines join
/// that would stay apart without it. A line that only resembles another block is
/// still a row, and a change of quote depth does not end the table.
#[must_use]
pub fn ends_table(body: &str) -> bool {
    let content = split_blockquote_stack(body).1;
    let stripped = py_trim(content);
    // A pipe alone holds no cell, and a no-break space is one.
    matches!(content.trim_matches([' ', '\t']), "" | "|")
        || stripped.starts_with("<!")
        || stripped.starts_with("<?")
        || is_heading(stripped)
        || is_list_line(stripped)
        || is_thematic_break(stripped)
        || match_opening_fence(content).is_some()
}

/// `_MATCH_DELIMITER_ROW`: cells of hyphens, with an optional colon at either end.
fn is_delimiter_row(row: &str) -> bool {
    let row = row.strip_prefix('|').unwrap_or(row);
    let row = row.strip_suffix('|').unwrap_or(row);
    row.split('|').all(|cell| {
        let cell = py_trim(cell);
        let cell = cell.strip_prefix(':').unwrap_or(cell);
        let cell = cell.strip_suffix(':').unwrap_or(cell);
        !cell.is_empty() && cell.bytes().all(|byte| byte == b'-')
    })
}

/// `_MATCH_HEADING`: one to six hashes, then whitespace or the end.
fn is_heading(stripped: &str) -> bool {
    let rest = stripped.trim_start_matches('#');
    (1..=6).contains(&(stripped.len() - rest.len()))
        && rest.chars().next().is_none_or(is_python_space)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_table_opens_on_a_delimiter_row() {
        assert!(opens_table("| a | b | c |", "| --- | :-: | --: |"));
        assert!(opens_table("a | b", "-|-"));
        assert!(opens_table("  | a |", "|---|"));
        // One column needs no pipe in either row.
        assert!(opens_table("a", "|---|"));
        assert!(opens_table("a", "---|"));
        assert!(opens_table("a", "--:"));
        // GitHub wants as many cells in both rows, and the tool does not.
        assert!(opens_table("a | b | c", "---|---"));
        // An escaped pipe is no part of a delimiter row.
        assert!(!opens_table("a", "--\\|"));
        assert!(!opens_table("a", "\\|---|"));
        assert!(!opens_table("| a | b |", "|---\\||---|"));
        // Markers hold no cell, and one of the rows may lack its quote marker.
        assert!(opens_table("> | a |", "> |---|"));
        assert!(opens_table("- | a |", "  |---|"));
        assert!(opens_table("- - | a |", "    |---|"));
        assert!(opens_table("> - | a |", ">   |---|"));
        assert!(opens_table("1. > | a |", "   > |---|"));
        assert!(opens_table("- > - | a |", "  >   |---|"));
        assert!(opens_table("| a |", "> |---|"));
        // A heading underline, a bullet, an empty cell, and a gap in the hyphens.
        assert!(!opens_table("| a |", "---"));
        assert!(!opens_table("a | b", "- | -"));
        assert!(!opens_table("| a |", "|---||"));
        assert!(!opens_table("| a |", "|- -|"));
        assert!(!opens_table("| a |", "|:|"));
        // A line that starts another block is no header row, and neither is an empty one.
        // A tag left open may close in a later row.
        assert!(!opens_table("# a", "|---|"));
        assert!(!opens_table("|", "|---|"));
        assert!(!opens_table("", ""));
        assert!(opens_table("<b>a | b", "---|---"));
    }

    #[test]
    fn a_table_ends_only_where_a_paragraph_does_too() {
        assert!(!ends_table("| 1 |"));
        assert!(!ends_table("a note"));
        assert!(!ends_table("  a note"));
        assert!(!ends_table("||"));
        assert!(!ends_table("#1"));
        assert!(!ends_table("####### a"));
        assert!(!ends_table("--"));
        assert!(!ends_table("==="));
        assert!(!ends_table("[a]: b"));
        assert!(!ends_table("<b>a</b> note"));
        assert!(!ends_table("<b>a"));
        // Only spaces and tabs make a line blank, so a no-break space is a cell.
        assert!(!ends_table("\u{a0}"));
        assert!(ends_table(""));
        assert!(ends_table(" \t"));
        assert!(ends_table("|"));
        assert!(ends_table("# a"));
        assert!(ends_table("######"));
        assert!(ends_table("- a"));
        assert!(ends_table("2. a"));
        assert!(ends_table("---"));
        assert!(ends_table("```"));
        assert!(ends_table("<!-- a -->"));
        assert!(ends_table("<?php"));
        // A quote marker neither ends a table nor hides what does.
        assert!(!ends_table("> a note"));
        assert!(ends_table(">"));
        assert!(ends_table("> - a"));
    }
}
