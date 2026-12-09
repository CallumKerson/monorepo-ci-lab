//! The API's routes. routes.json is the contract the TypeScript client is
//! tested against, so a route changed here must change there too.

/// Every route the API serves, as `METHOD /path`.
pub const ROUTES: &[&str] = &["GET /products", "GET /products/{sku}", "GET /stats"];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn routes_match_the_contract() {
        let contract: Vec<String> =
            serde_json::from_str(include_str!("../routes.json")).expect("routes.json parses");
        assert_eq!(contract, ROUTES);
    }
}
