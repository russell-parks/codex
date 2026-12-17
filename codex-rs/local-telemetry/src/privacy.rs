use sha2::Digest;

pub fn maybe_hash_prompt(hash_prompts: bool, prompt: &str) -> Option<String> {
    if !hash_prompts {
        return None;
    }
    Some(sha256_hex(prompt))
}

pub fn sha256_hex(value: &str) -> String {
    format!("{:x}", sha2::Sha256::digest(value.as_bytes()))
}

pub fn maybe_store_prompt(log_user_prompt: bool, prompt: &str) -> Option<String> {
    log_user_prompt.then(|| prompt.to_string())
}
