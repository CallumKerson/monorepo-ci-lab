//! A minimal CSV reader for numeric columns, with quoted fields.

use std::collections::BTreeMap;
use std::{error, fmt, mem};

/// Why a CSV document could not be read.
#[derive(Debug, PartialEq)]
#[non_exhaustive]
pub enum TableError {
    /// The document has no header row.
    Empty,
    /// A row has a different number of fields from the header.
    Ragged {
        /// The 1-based line number of the row.
        line: usize,
        /// The number of fields in the header.
        expected: usize,
        /// The number of fields in the row.
        found: usize,
    },
    /// A line ends inside a quoted field.
    UnclosedQuote {
        /// The 1-based line number.
        line: usize,
    },
}

impl fmt::Display for TableError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Empty => write!(f, "no header row"),
            Self::Ragged {
                line,
                expected,
                found,
            } => {
                write!(f, "line {line}: expected {expected} fields, found {found}")
            }
            Self::UnclosedQuote { line } => write!(f, "line {line}: unclosed quote"),
        }
    }
}

impl error::Error for TableError {}

/// Split one CSV line, honouring double quotes and `""` escapes.
///
/// # Errors
///
/// [`TableError::UnclosedQuote`], with line `number`, when a quote is left open.
pub fn split_line(line: &str, number: usize) -> Result<Vec<String>, TableError> {
    let mut fields = Vec::new();
    let mut field = String::new();
    let mut quoted = false;
    let mut chars = line.chars().peekable();
    while let Some(c) = chars.next() {
        match (c, quoted) {
            ('"', true) if chars.peek() == Some(&'"') => {
                field.push('"');
                chars.next();
            }
            ('"', _) => quoted = !quoted,
            (',', false) => fields.push(mem::take(&mut field)),
            _ => field.push(c),
        }
    }
    if quoted {
        return Err(TableError::UnclosedQuote { line: number });
    }
    fields.push(field);
    Ok(fields)
}

/// A CSV document: its header and the rows below it.
#[derive(Debug, PartialEq)]
#[non_exhaustive]
pub struct Table {
    /// The fields of the first non-blank line.
    pub header: Vec<String>,
    /// Every later non-blank line, each with as many fields as the header.
    pub rows: Vec<Vec<String>>,
}

/// Parse a CSV document, skipping blank lines.
///
/// # Errors
///
/// [`TableError::Empty`] when there is no header row,
/// [`TableError::Ragged`] when a row and the header differ in length, and
/// [`TableError::UnclosedQuote`] when a line ends inside quotes.
pub fn parse(text: &str) -> Result<Table, TableError> {
    let mut lines = text
        .lines()
        .enumerate()
        .filter(|(_, l)| !l.trim().is_empty());
    let (_, first) = lines.next().ok_or(TableError::Empty)?;
    let header = split_line(first, 1)?;
    let rows = lines
        .map(|(i, l)| {
            let row = split_line(l, i + 1)?;
            if row.len() == header.len() {
                Ok(row)
            } else {
                Err(TableError::Ragged {
                    line: i + 1,
                    expected: header.len(),
                    found: row.len(),
                })
            }
        })
        .collect::<Result<_, _>>()?;
    Ok(Table { header, rows })
}

impl Table {
    /// Numeric values of each column that has any, skipping cells that do not parse.
    #[must_use]
    pub fn numeric_columns(&self) -> BTreeMap<&str, Vec<f64>> {
        self.header
            .iter()
            .enumerate()
            .map(|(i, name)| {
                let values = self
                    .rows
                    .iter()
                    .filter_map(|r| r[i].trim().parse().ok())
                    .collect();
                (name.as_str(), values)
            })
            .filter(|(_, v): &(&str, Vec<f64>)| !v.is_empty())
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splits_quoted_fields() {
        assert_eq!(
            split_line(r#"a,"b, c","say ""hi""""#, 1).unwrap(),
            ["a", "b, c", r#"say "hi""#]
        );
        assert_eq!(split_line("", 1).unwrap(), [""]);
        assert_eq!(
            split_line(r#""open"#, 4),
            Err(TableError::UnclosedQuote { line: 4 })
        );
    }

    #[test]
    fn parses_and_finds_numbers() {
        let t = parse("name,score,age\nann,9.5,30\nbob,n/a,41\n\ncat,7,x\n").unwrap();
        assert_eq!(t.rows.len(), 3);
        let cols = t.numeric_columns();
        assert_eq!(cols.keys().copied().collect::<Vec<_>>(), ["age", "score"]);
        assert_eq!(cols["score"], [9.5, 7.0]);
    }

    #[test]
    fn reports_errors() {
        assert_eq!(parse("\n\n"), Err(TableError::Empty));
        let err = parse("a,b\n1\n").unwrap_err();
        assert_eq!(err.to_string(), "line 2: expected 2 fields, found 1");
    }
}
