//! MUTATION: logs a secret in clear text (CodeQL rust/cleartext-logging).

pub fn log_login() {
    let password = std::env::var("SHOP_PASSWORD").unwrap_or_default();
    println!("logging in with password {password}");
}
