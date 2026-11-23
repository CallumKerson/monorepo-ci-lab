//! Parse access logs in the combined log format and summarise them.

use std::collections::{BTreeMap, HashMap};
use std::sync::LazyLock;

use regex::Regex;

static LINE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r#"^(?P<ip>\S+) \S+ (?P<user>\S+) \[(?P<time>[^\]]+)\] "(?P<method>[A-Z]+) (?P<path>\S+) (?P<proto>[^"]+)" (?P<status>\d{3}) (?P<bytes>\d+|-)(?: "(?P<referer>[^"]*)" "(?P<agent>[^"]*)")?(?: (?P<ms>\d+(?:\.\d+)?))?$"#,
    )
    .expect("log regex compiles")
});

static ID_SEGMENT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"/(\d+|[0-9a-f]{8}-[0-9a-f-]{27})(/|$)").expect("id regex compiles")
});

#[derive(Debug, Clone, PartialEq)]
pub struct Entry {
    pub ip: String,
    pub method: String,
    pub path: String,
    pub status: u16,
    pub bytes: u64,
    pub agent: Option<String>,
    pub millis: Option<f64>,
}

pub fn parse_line(line: &str) -> Option<Entry> {
    let c = LINE.captures(line.trim_end())?;
    Some(Entry {
        ip: c["ip"].to_string(),
        method: c["method"].to_string(),
        path: c["path"].split('?').next().unwrap_or_default().to_string(),
        status: c["status"].parse().ok()?,
        bytes: c["bytes"].parse().unwrap_or(0),
        agent: c.name("agent").map(|m| m.as_str().to_string()),
        millis: c.name("ms").and_then(|m| m.as_str().parse().ok()),
    })
}

/// Replace numeric and UUID path segments with `:id`, so routes group together.
pub fn route(path: &str) -> String {
    let mut out = path.to_string();
    // Matches overlap at the shared `/`, so repeat until nothing changes.
    loop {
        let next = ID_SEGMENT.replace_all(&out, "/:id$2").into_owned();
        if next == out {
            return out;
        }
        out = next;
    }
}

pub fn is_bot(agent: &str) -> bool {
    let lowered = agent.to_ascii_lowercase();
    ["bot", "crawler", "spider", "curl/", "python-requests"]
        .iter()
        .any(|needle| lowered.contains(needle))
}

#[derive(Debug, Default, PartialEq)]
pub struct Report {
    pub lines: usize,
    pub unparsed: usize,
    pub bots: usize,
    pub by_class: BTreeMap<String, usize>,
    pub top_routes: Vec<(String, usize)>,
    pub error_rate: f64,
    pub p95_millis: Option<f64>,
    pub bytes: u64,
}

impl Report {
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "lines": self.lines,
            "unparsed": self.unparsed,
            "bots": self.bots,
            "by_class": self.by_class,
            "top_routes": self.top_routes,
            "error_rate": self.error_rate,
            "p95_millis": self.p95_millis,
            "bytes": self.bytes,
        })
    }
}

fn status_class(status: u16) -> String {
    format!("{}xx", status / 100)
}

fn p95(mut values: Vec<f64>) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    values.sort_by(f64::total_cmp);
    let index = ((values.len() as f64) * 0.95).ceil() as usize - 1;
    values.get(index).copied()
}

pub fn analyse(text: &str, top: usize, include_bots: bool) -> Report {
    let mut report = Report::default();
    let mut routes: HashMap<String, usize> = HashMap::new();
    let mut timings = Vec::new();
    let mut errors = 0usize;
    for line in text.lines().filter(|l| !l.trim().is_empty()) {
        report.lines += 1;
        let Some(entry) = parse_line(line) else {
            report.unparsed += 1;
            continue;
        };
        if entry.agent.as_deref().is_some_and(is_bot) {
            report.bots += 1;
            if !include_bots {
                continue;
            }
        }
        *report
            .by_class
            .entry(status_class(entry.status))
            .or_default() += 1;
        *routes.entry(route(&entry.path)).or_default() += 1;
        timings.extend(entry.millis);
        report.bytes += entry.bytes;
        errors += usize::from(entry.status >= 500);
    }
    let counted: usize = report.by_class.values().sum();
    report.error_rate = if counted == 0 {
        0.0
    } else {
        errors as f64 / counted as f64
    };
    let mut ranked: Vec<_> = routes.into_iter().collect();
    ranked.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    ranked.truncate(top);
    report.top_routes = ranked;
    report.p95_millis = p95(timings);
    report
}

#[cfg(test)]
mod tests {
    use super::*;

    const LOG: &str = r#"
203.0.113.9 - - [23/Nov/2026:10:00:00 +0000] "GET /orders/42?page=2 HTTP/1.1" 200 512 "-" "Mozilla/5.0" 12.5
203.0.113.9 - - [23/Nov/2026:10:00:01 +0000] "GET /orders/43 HTTP/1.1" 200 498 "-" "Mozilla/5.0" 30
198.51.100.2 - ann [23/Nov/2026:10:00:02 +0000] "POST /orders HTTP/1.1" 201 64 "-" "Mozilla/5.0" 80
198.51.100.2 - - [23/Nov/2026:10:00:03 +0000] "GET /health HTTP/1.1" 200 2 "-" "curl/8.9.0" 1
192.0.2.7 - - [23/Nov/2026:10:00:04 +0000] "GET /orders/44/items/9 HTTP/1.1" 503 - "-" "Mozilla/5.0" 900
this line is not a log line
192.0.2.7 - - [23/Nov/2026:10:00:05 +0000] "GET /users/3f2504e0-4f89-11d3-9a0c-0305e82c3301 HTTP/2.0" 404 0
"#;

    #[test]
    fn parses_a_line() {
        let e = parse_line(LOG.lines().nth(1).unwrap()).unwrap();
        assert_eq!(e.method, "GET");
        assert_eq!(e.path, "/orders/42");
        assert_eq!((e.status, e.bytes, e.millis), (200, 512, Some(12.5)));
        assert_eq!(e.agent.as_deref(), Some("Mozilla/5.0"));
    }

    #[test]
    fn parses_the_common_format_without_extras() {
        let e = parse_line(r#"::1 - - [x] "GET / HTTP/1.0" 304 -"#).unwrap();
        assert_eq!((e.status, e.bytes, e.agent, e.millis), (304, 0, None, None));
    }

    #[test]
    fn groups_routes() {
        assert_eq!(route("/orders/44/items/9"), "/orders/:id/items/:id");
        assert_eq!(
            route("/users/3f2504e0-4f89-11d3-9a0c-0305e82c3301"),
            "/users/:id"
        );
        assert_eq!(route("/v2/orders"), "/v2/orders");
    }

    #[test]
    fn spots_bots() {
        assert!(is_bot("Googlebot/2.1"));
        assert!(is_bot("curl/8.9.0"));
        assert!(!is_bot("Mozilla/5.0"));
    }

    #[test]
    fn analyses_without_bots() {
        let r = analyse(LOG, 2, false);
        assert_eq!((r.lines, r.unparsed, r.bots), (7, 1, 1));
        assert_eq!(
            r.by_class,
            BTreeMap::from([("2xx".into(), 3), ("4xx".into(), 1), ("5xx".into(), 1)])
        );
        assert_eq!(
            r.top_routes,
            vec![("/orders/:id".into(), 2), ("/orders".into(), 1)]
        );
        assert!((r.error_rate - 0.2).abs() < 1e-9);
        assert_eq!(r.p95_millis, Some(900.0));
        assert_eq!(r.bytes, 1074);
    }

    #[test]
    fn analyses_with_bots() {
        let r = analyse(LOG, 10, true);
        assert_eq!(r.by_class["2xx"], 4);
        assert_eq!(r.top_routes.len(), 5);
    }

    #[test]
    fn report_as_json() {
        let json = analyse(LOG, 1, false).to_json();
        assert_eq!(json["top_routes"], serde_json::json!([["/orders/:id", 2]]));
        assert_eq!(json["by_class"]["5xx"], 1);
    }

    #[test]
    fn empty_input() {
        let r = analyse("", 3, false);
        assert_eq!((r.lines, r.error_rate, r.p95_millis), (0, 0.0, None));
    }
}
