use serde::Deserialize;
use std::{
    env,
    io::Write,
    path::Path,
    process::{Command, Stdio},
};
use uuid::Uuid;

#[derive(Deserialize)]
struct SavedCredential {
    endpoint: String,
    kind: String,
    value: String,
}

#[test]
#[ignore = "paid local test with a saved OS-keychain profile and a macOS release bundle"]
fn live_openai_sample() {
    verify("openai_live_sample.py");
}

#[test]
#[ignore = "paid local wage-panel verification, full and capped runs share a $3 project cap"]
fn live_openai_wage_panel() {
    verify("openai_live_wage_panel.py");
}

fn verify(script: &'static str) {
    assert!(env::var_os("CI").is_none(), "This test is local only.");
    let selected = format!(
        "openai_live_test::{}",
        if script == "openai_live_wage_panel.py" {
            "live_openai_wage_panel"
        } else {
            "live_openai_sample"
        }
    );
    assert!(
        env::args().any(|a| a == "--exact") && env::args().any(|a| a == selected),
        "Select exactly one paid test with its full name and --ignored --exact."
    );
    let profile = env::var("SIFT_OPENAI_PROFILE_ID")
        .ok()
        .and_then(|id| Uuid::parse_str(&id).ok())
        .expect("Set SIFT_OPENAI_PROFILE_ID to the saved public profile UUID.");
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    let engine = manifest.join("target/release/bundle/macos/Sift.app/Contents/MacOS/sift-engine");
    let service = manifest.join("../../../services/engine");
    let python = service.join(".venv/bin/python");
    assert!(engine.is_file(), "Build the current macOS app first.");
    assert!(
        python.is_file(),
        "Install the locked engine dependencies first."
    );
    let review_root = env::var_os("SIFT_OPENAI_REVIEW_DIR")
        .map(Into::into)
        .unwrap_or_else(env::temp_dir);
    if script == "openai_live_wage_panel.py" {
        assert!(
            env::var_os("SIFT_OPENAI_REVIEW_DIR").is_some() && review_root.is_absolute(),
            "Set SIFT_OPENAI_REVIEW_DIR to an absolute private review directory."
        );
        assert!(
            !review_root.join("wage-panel").exists(),
            "This wage-panel review already exists."
        );
        for name in ["panel.csv", "question.txt", "source-manifest.json"] {
            assert!(
                manifest
                    .join("../../../docs/studies/minimum-wage")
                    .join(name)
                    .is_file(),
                "The wage-panel study inputs are missing."
            );
        }
    }

    let entry = keyring::Entry::new("org.siftlab.desktop.providers", &profile.to_string())
        .ok()
        .expect("Cannot open the system keychain.");
    let stored = entry
        .get_password()
        .ok()
        .expect("Cannot unlock the saved profile.");
    let credential: SavedCredential = serde_json::from_str(&stored)
        .ok()
        .expect("Invalid saved credential.");
    drop(stored);
    assert!(
        credential.endpoint == "https://api.openai.com/v1"
            && matches!(credential.kind.as_str(), "openai" | "compatible")
            && !credential.value.is_empty()
            && credential.value.len() <= 8192
            && !credential.value.contains(char::is_whitespace),
        "Select a saved profile for the official OpenAI endpoint."
    );

    // Pass the key through an anonymous pipe. The driver consumes it directly in
    // memory and sends it to the authenticated sidecar over loopback.
    let mut driver = Command::new(python)
        .arg("-I")
        .arg(service.join("tests").join(script))
        .arg(engine)
        .arg(review_root)
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("LANG", "en_US.UTF-8")
        .stdin(Stdio::piped())
        .spawn()
        .expect("Cannot launch the verification driver.");
    let sent = driver
        .stdin
        .take()
        .unwrap()
        .write_all(credential.value.as_bytes());
    drop(credential);
    let result = driver.wait().expect("Cannot monitor verification.");
    assert!(
        sent.is_ok() && result.success(),
        "Live sample verification failed."
    );
}
