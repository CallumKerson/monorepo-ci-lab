//! Descriptive statistics over a sample.

use serde::Serialize;

/// Descriptive statistics of a sample with at least one value, NaNs left out.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[non_exhaustive]
pub struct Summary {
    /// The number of values.
    pub count: usize,
    /// The smallest value.
    pub min: f64,
    /// The largest value.
    pub max: f64,
    /// The arithmetic mean.
    pub mean: f64,
    /// The 50th percentile.
    pub median: f64,
    /// The 90th percentile.
    pub p90: f64,
    /// The sample standard deviation, or 0 for a single value.
    pub std_dev: f64,
}

/// Sorted copy with NaNs removed.
fn sorted(values: &[f64]) -> Vec<f64> {
    let mut v: Vec<f64> = values.iter().copied().filter(|x| !x.is_nan()).collect();
    v.sort_by(f64::total_cmp);
    v
}

/// Percentile by linear interpolation between closest ranks; `p` in 0..=100.
#[must_use]
pub fn percentile(values: &[f64], p: f64) -> Option<f64> {
    let v = sorted(values);
    if v.is_empty() || !(0.0..=100.0).contains(&p) {
        return None;
    }
    let rank = p / 100.0 * (v.len() - 1) as f64;
    let (lo, hi) = (rank.floor() as usize, rank.ceil() as usize);
    Some(v[lo] + (v[hi] - v[lo]) * (rank - lo as f64))
}

/// Sample variance (n - 1), or `None` for fewer than two values.
#[must_use]
pub fn variance(values: &[f64]) -> Option<f64> {
    let v = sorted(values);
    if v.len() < 2 {
        return None;
    }
    let mean = v.iter().sum::<f64>() / v.len() as f64;
    Some(v.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / (v.len() - 1) as f64)
}

/// Summarise `values`, or `None` when none of them is a number.
pub fn summarise(values: &[f64]) -> Option<Summary> {
    let v = sorted(values);
    let (&min, &max) = (v.first()?, v.last()?);
    Some(Summary {
        count: v.len(),
        min,
        max,
        mean: v.iter().sum::<f64>() / v.len() as f64,
        median: percentile(&v, 50.0)?,
        p90: percentile(&v, 90.0)?,
        std_dev: variance(&v).map_or(0.0, f64::sqrt),
    })
}

/// Counts per equal-width bucket between min and max; the max lands in the last.
#[must_use]
pub fn histogram(values: &[f64], buckets: usize) -> Vec<usize> {
    let v = sorted(values);
    let mut counts = vec![0; buckets];
    let (Some(&min), Some(&max)) = (v.first(), v.last()) else {
        return counts;
    };
    if buckets == 0 {
        return counts;
    }
    let width = (max - min) / buckets as f64;
    for x in v {
        let i = if width == 0.0 {
            0
        } else {
            (((x - min) / width) as usize).min(buckets - 1)
        };
        counts[i] += 1;
    }
    counts
}

/// Simple moving average over a window; shorter inputs give nothing.
#[must_use]
pub fn moving_average(values: &[f64], window: usize) -> Vec<f64> {
    if window == 0 {
        return Vec::new();
    }
    values
        .windows(window)
        .map(|w| w.iter().sum::<f64>() / window as f64)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f64, b: f64) -> bool {
        (a - b).abs() < 1e-9
    }

    #[test]
    fn percentiles_interpolate() {
        let v = [15.0, 20.0, 35.0, 40.0, 50.0];
        assert_eq!(percentile(&v, 0.0), Some(15.0));
        assert_eq!(percentile(&v, 50.0), Some(35.0));
        assert_eq!(percentile(&v, 100.0), Some(50.0));
        assert!(close(percentile(&v, 40.0).unwrap(), 29.0));
        assert_eq!(percentile(&v, 101.0), None);
        assert_eq!(percentile(&[], 50.0), None);
    }

    #[test]
    fn variance_needs_two_values() {
        assert_eq!(variance(&[1.0]), None);
        assert!(close(
            variance(&[2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]).unwrap(),
            32.0 / 7.0
        ));
    }

    #[test]
    fn summary_ignores_nan() {
        let s = summarise(&[3.0, f64::NAN, 1.0, 2.0]).unwrap();
        assert_eq!((s.count, s.min, s.max, s.median), (3, 1.0, 3.0, 2.0));
        assert!(close(s.std_dev, 1.0));
        assert_eq!(summarise(&[]), None);
    }

    #[test]
    fn histogram_buckets() {
        assert_eq!(histogram(&[0.0, 1.0, 2.0, 9.0, 10.0], 2), vec![3, 2]);
        assert_eq!(histogram(&[5.0, 5.0], 3), vec![2, 0, 0]);
        assert_eq!(histogram(&[], 2), vec![0, 0]);
        assert_eq!(histogram(&[1.0], 0), Vec::<usize>::new());
    }

    #[test]
    fn moving_average_windows() {
        assert_eq!(
            moving_average(&[1.0, 2.0, 3.0, 4.0], 2),
            vec![1.5, 2.5, 3.5]
        );
        assert!(moving_average(&[1.0], 2).is_empty());
        assert!(moving_average(&[1.0], 0).is_empty());
    }
}
