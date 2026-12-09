//! Shared logic for the Rust apps.

pub mod summary;
pub mod table;

use serde::Serialize;

/// How many values a sample has, and their mean.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[non_exhaustive]
pub struct Stats {
    /// The number of values.
    pub count: usize,
    /// The arithmetic mean, or 0 for no values.
    pub mean: f64,
}

/// The count and mean of `values`.
#[must_use]
pub fn stats(values: &[f64]) -> Stats {
    let count = values.len();
    let mean = if count == 0 {
        0.0
    } else {
        values.iter().sum::<f64>() / count as f64
    };
    Stats { count, mean }
}

/// The number of whitespace-separated words in `text`.
#[must_use]
pub fn word_count(text: &str) -> usize {
    text.split_whitespace().count()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mean_of_values() {
        assert_eq!(
            stats(&[1.0, 2.0, 3.0]),
            Stats {
                count: 3,
                mean: 2.0
            }
        );
    }

    #[test]
    fn mean_of_nothing() {
        assert_eq!(stats(&[]).mean, 0.0);
    }

    #[test]
    fn counts_words() {
        assert_eq!(word_count(" a b  c "), 3);
    }
}
