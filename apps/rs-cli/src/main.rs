fn render(args: &[String]) -> String {
    let values: Vec<f64> = args.iter().filter_map(|a| a.parse().ok()).collect();
    serde_json::to_string(&rs_core::stats(&values)).expect("stats serialise")
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    println!("{}", render(&args));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn renders_json() {
        let args = vec!["2".to_string(), "4".to_string(), "x".to_string()];
        assert_eq!(render(&args), r#"{"count":2,"mean":3.0}"#);
    }
}
