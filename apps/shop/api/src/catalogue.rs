//! The shop's products and the price statistics the API serves.

use serde::Serialize;

/// One product the shop sells.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[non_exhaustive]
pub struct Product {
    /// The stock-keeping unit that identifies the product.
    pub sku: &'static str,
    /// The name shown to customers.
    pub name: &'static str,
    /// The price in pence.
    pub pence: u32,
}

/// Every product, in catalogue order.
#[must_use]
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

/// The product with SKU `sku`, compared ignoring ASCII case.
#[must_use]
pub fn find<'a>(products: &'a [Product], sku: &str) -> Option<&'a Product> {
    products.iter().find(|p| p.sku.eq_ignore_ascii_case(sku))
}

/// Count and mean price, from the repository-wide rs-core library.
#[must_use]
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
