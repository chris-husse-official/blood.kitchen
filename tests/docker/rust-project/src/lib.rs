//! The cart of a shop.

use serde_json::{Value, json};

#[derive(Default)]
pub struct Cart {
    items: Vec<(String, u32)>,
}

impl Cart {
    /// `price` is in cents.
    pub fn add(&mut self, name: &str, price: u32) {
        self.items.push((name.to_string(), price));
    }

    pub fn total(&self) -> u32 {
        self.items.iter().map(|(_, price)| price).sum()
    }

    pub fn to_json(&self) -> Value {
        json!({ "items": self.items.len(), "total": self.total() })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_total_is_the_sum_of_all_prices() {
        let mut cart = Cart::default();
        cart.add("tea", 450);
        cart.add("cup", 1200);
        assert_eq!(cart.total(), 1650);
        assert_eq!(cart.to_json()["items"], 2);
    }
}
