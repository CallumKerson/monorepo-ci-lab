//! The shop's products and the price statistics the API serves.

use serde::Serialize;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Product {
    pub sku: &'static str,
    pub name: &'static str,
    pub pence: u32,
}

pub fn catalogue() -> Vec<Product> {
    vec![
        Product {
            sku: "TEA-01",
            name: "Breakfast tea",
            pence: 450,
        },
        Product {
            sku: "MUG-02",
            name: "Enamel mug",
            pence: 1200,
        },
        Product {
            sku: "BIS-03",
            name: "Shortbread",
            pence: 325,
        },
    ]
}

pub fn find<'a>(products: &'a [Product], sku: &str) -> Option<&'a Product> {
    products.iter().find(|p| p.sku.eq_ignore_ascii_case(sku))
}

/// Count and mean price, from the repository-wide rs-core library.
pub fn price_stats(products: &[Product]) -> rs_core::Stats {
    let prices: Vec<f64> = products.iter().map(|p| f64::from(p.pence)).collect();
    rs_core::stats(&prices)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_a_product_ignoring_case() {
        let products = catalogue();
        assert_eq!(find(&products, "mug-02").map(|p| p.pence), Some(1200));
        assert!(find(&products, "NOPE").is_none());
    }

    #[test]
    fn price_stats_use_every_product() {
        let stats = price_stats(&catalogue());
        assert_eq!(stats.count, 3);
        assert!((stats.mean - 658.333).abs() < 0.001);
    }
}
