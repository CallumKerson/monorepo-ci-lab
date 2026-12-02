mod catalogue;
mod mutation;
mod routes;

use serde_json::json;

fn respond(route: &str, arg: Option<&str>) -> Option<serde_json::Value> {
    let products = catalogue::catalogue();
    match route {
        "products" => Some(json!(products)),
        "product" => catalogue::find(&products, arg?).map(|p| json!(p)),
        "stats" => Some(json!(catalogue::price_stats(&products))),
        "routes" => Some(json!(routes::ROUTES)),
        _ => None,
    }
}

fn main() {
    if std::env::var_os("SHOP_LOGIN").is_some() {
        mutation::log_login();
    }
    let args: Vec<String> = std::env::args().skip(1).collect();
    let route = args.first().map_or("routes", String::as_str);
    match respond(route, args.get(1).map(String::as_str)) {
        Some(body) => println!("{body}"),
        None => {
            eprintln!("not found: {route}");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_routes_are_not_found() {
        assert!(respond("basket", None).is_none());
        assert!(respond("product", Some("NOPE")).is_none());
    }

    #[test]
    fn product_route_returns_one_product() {
        let body = respond("product", Some("TEA-01")).expect("found");
        assert_eq!(body["pence"], 450);
    }
}
