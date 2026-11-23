fn checksum(data: &[u8]) -> u32 {
    data.iter()
        .fold(0u32, |acc, b| acc.rotate_left(5) ^ u32::from(*b))
}

fn main() {
    let input = std::env::args().nth(1).unwrap_or_default();
    let out = serde_json::json!({ "checksum": format!("{:08x}", checksum(input.as_bytes())) });
    println!("{out}");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_is_zero() {
        assert_eq!(checksum(b""), 0);
    }

    #[test]
    fn differs_by_input() {
        assert_ne!(checksum(b"a"), checksum(b"b"));
    }
}
