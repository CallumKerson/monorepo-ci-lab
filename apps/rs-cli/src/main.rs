//! `rs-cli [<number>...]` prints the count and mean of its numeric arguments
//! as JSON; `rs-cli --csv` summarises every numeric column of the CSV on stdin.

use std::collections::BTreeMap;
use std::{env, io, process};

use rs_core::{summary, table};

fn render(args: &[String]) -> String {
    let values: Vec<f64> = args.iter().filter_map(|a| a.parse().ok()).collect();
    serde_json::to_string(&rs_core::stats(&values)).expect("stats serialise")
}

/// Summarise every numeric column of a CSV document as JSON.
fn summarise_csv(text: &str) -> Result<String, table::TableError> {
    let table = table::parse(text)?;
    let summaries: BTreeMap<_, _> = table
        .numeric_columns()
        .into_iter()
        .filter_map(|(name, values)| Some((name, summary::summarise(&values)?)))
        .collect();
    Ok(serde_json::to_string(&summaries).expect("summaries serialise"))
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("--csv") {
        let text = io::read_to_string(io::stdin()).expect("read stdin");
        match summarise_csv(&text) {
            Ok(json) => println!("{json}"),
            Err(e) => {
                eprintln!("rs-cli: {e}");
                process::exit(1);
            }
        }
    } else {
        println!("{}", render(&args));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn renders_json() {
        let args = vec!["2".to_string(), "4".to_string(), "x".to_string()];
        assert_eq!(render(&args), r#"{"count":2,"mean":3.0}"#);
    }

    #[test]
    fn summarises_csv_columns() {
        let json = summarise_csv("name,score\nann,1\nbob,3\n").unwrap();
        assert_eq!(
            json,
            r#"{"score":{"count":2,"min":1.0,"max":3.0,"mean":2.0,"median":2.0,"p90":2.8,"std_dev":1.4142135623730951}}"#
        );
        assert!(summarise_csv("a,b\n1\n").is_err());
    }
}
