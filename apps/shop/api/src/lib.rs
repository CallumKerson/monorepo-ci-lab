//! The shop API's logic, shared by the CLI (main.rs) and the Cloudflare
//! Worker (worker.rs).

pub mod catalogue;
pub mod routes;
#[cfg(target_arch = "wasm32")]
mod worker;

use serde_json::{Value, json};

/// `GET /products`: every product.
#[must_use]
pub fn products() -> Value {
    json!(catalogue::catalogue())
}

/// `GET /products/{sku}`: one product, or `None` when no product has the SKU.
#[must_use]
pub fn product(sku: &str) -> Option<Value> {
    catalogue::find(&catalogue::catalogue(), sku).map(|p| json!(p))
}

/// `GET /stats`: the count and mean price of the products.
#[must_use]
pub fn stats() -> Value {
    json!(catalogue::price_stats(&catalogue::catalogue()))
}

/// The JSON body for an HTTP request to one of `routes::ROUTES`, or `None`
/// when nothing is there.
#[must_use]
pub fn handle(method: &str, path: &str) -> Option<Value> {
    if method != "GET" {
        return None;
    }
    let segments: Vec<&str> = path.trim_start_matches('/').split('/').collect();
    match segments.as_slice() {
        ["products"] => Some(products()),
        ["products", sku] => product(sku),
        ["stats"] => Some(stats()),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn serves_every_route_in_the_contract() {
        for route in routes::ROUTES {
            let (method, path) = route.split_once(' ').expect("METHOD /path");
            let path = path.replace("{sku}", "TEA-01");
            assert!(handle(method, &path).is_some(), "{route} not served");
        }
    }

    #[test]
    fn finds_a_product_by_its_sku() {
        let body = handle("GET", "/products/tea-01").expect("found");
        assert_eq!(body["sku"], "TEA-01");
        assert_eq!(body["pence"], 450);
    }

    #[test]
    fn unknown_routes_methods_and_products_are_not_found() {
        assert!(handle("GET", "/basket").is_none());
        assert!(handle("POST", "/products").is_none());
        assert!(handle("GET", "/products/NOPE").is_none());
        assert!(handle("GET", "/products/TEA-01/extra").is_none());
    }
}
