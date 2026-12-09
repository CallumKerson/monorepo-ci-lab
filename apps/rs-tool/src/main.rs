//! `rs-tool <text>` prints a checksum of its argument as JSON; `rs-tool logs
//! [--bots]` reports on the access log on stdin.

mod logs;

use std::{env, io};

fn checksum(data: &[u8]) -> u32 {
    data.iter()
        .fold(0u32, |acc, b| acc.rotate_left(5) ^ u32::from(*b))
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("logs") {
        let text = io::read_to_string(io::stdin()).expect("read stdin");
        let include_bots = args.iter().any(|a| a == "--bots");
        let report = logs::analyse(&text, 10, include_bots);
        println!(
            "{}",
            serde_json::to_string_pretty(&report.to_json()).expect("report serialises")
        );
        return;
    }
    let input = args.first().cloned().unwrap_or_default();
    let out = serde_json::json!({ "checksum": format!("{:08x}", checksum(input.as_bytes())) });
    println!("{out}");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_is_zero() {
        assert_eq!(checksum(b""), 0);
    }

    #[test]
    fn differs_by_input() {
        assert_ne!(checksum(b"a"), checksum(b"b"));
    }
}
