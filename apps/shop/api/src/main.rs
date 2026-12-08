//! The shop API as a CLI: `shop-api [products | product <sku> | stats | routes]`.

use serde_json::{Value, json};
use shop_api::{handle, routes};

fn respond(route: &str, arg: Option<&str>) -> Option<Value> {
    match route {
        "products" => handle("GET", "/products"),
        "product" => handle("GET", &format!("/products/{}", arg?)),
        "stats" => handle("GET", "/stats"),
        "routes" => Some(json!(routes::ROUTES)),
        _ => None,
    }
}

fn main() {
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
        assert!(respond("product", None).is_none());
        assert!(respond("product", Some("NOPE")).is_none());
    }

    #[test]
    fn product_route_returns_one_product() {
        let body = respond("product", Some("TEA-01")).expect("found");
        assert_eq!(body["pence"], 450);
    }
}
