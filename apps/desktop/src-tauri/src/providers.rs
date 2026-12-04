use crate::Engine;
use serde::{Deserialize, Serialize};
use std::{fs, path::PathBuf};
use tauri::{AppHandle, Manager};
use uuid::Uuid;

#[derive(Clone, Deserialize, Serialize)]
pub struct Profile {
    id: Uuid,
    name: String,
    kind: String,
    endpoint: String,
    model: String,
    has_key: bool,
}
#[derive(Deserialize)]
pub struct NewProfile {
    name: String,
    kind: String,
    endpoint: String,
    model: String,
}
#[derive(Serialize, Deserialize)]
struct Credential {
    endpoint: String,
    kind: String,
    value: String,
}

fn directory(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app
        .path()
        .app_config_dir()
        .map_err(|_| "Cannot locate configuration")?
        .join("providers");
    fs::create_dir_all(&path).map_err(|_| "Cannot create configuration folder")?;
    Ok(path)
}
fn entry(id: Uuid) -> Result<keyring::Entry, String> {
    keyring::Entry::new("org.siftlab.desktop.providers", &id.to_string())
        .map_err(|_| "System keychain is unavailable.".into())
}
fn profile(app: &AppHandle, id: Uuid) -> Result<Profile, String> {
    let bytes = fs::read(directory(app)?.join(format!("{id}.json")))
        .map_err(|_| "Provider does not exist.")?;
    let profile: Profile =
        serde_json::from_slice(&bytes).map_err(|_| "Invalid provider configuration.")?;
    if profile.id != id {
        return Err("Provider identifier mismatch.".into());
    }
    Ok(profile)
}
#[tauri::command]
pub fn provider_list(app: AppHandle) -> Result<Vec<Profile>, String> {
    let mut profiles = Vec::new();
    for path in fs::read_dir(directory(&app)?)
        .map_err(|_| "Cannot read providers.")?
        .flatten()
    {
        if let Some(id) = path
            .path()
            .file_stem()
            .and_then(|v| v.to_str())
            .and_then(|s| Uuid::parse_str(s).ok())
        {
            profiles.push(profile(&app, id)?);
        }
    }
    profiles.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(profiles)
}
#[tauri::command]
pub async fn provider_save(
    app: AppHandle,
    config: NewProfile,
    key: String,
) -> Result<Profile, String> {
    let endpoint = config.endpoint.trim().trim_end_matches('/');
    let url = url::Url::parse(endpoint).map_err(|_| "Enter a valid endpoint URL.")?;
    let local = matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"));
    if !(url.scheme() == "https" || (local && url.scheme() == "http"))
        || !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
        || url.fragment().is_some()
        || url.host().is_none()
    {
        return Err(
            "Use an HTTPS endpoint or a loopback HTTP endpoint without embedded credentials."
                .into(),
        );
    }
    let name = config.name.trim();
    let model = config.model.trim();
    if key.len() >= 8 && [name, model, endpoint].iter().any(|s| s.contains(&key)) {
        return Err("Keep the credential in the API key field.".into());
    }
    if !matches!(
        config.kind.as_str(),
        "compatible" | "anthropic" | "gemini" | "openai"
    ) || name.is_empty()
        || name.len() > 120
        || model.is_empty()
        || model.len() > 160
        || endpoint.len() > 500
        || key.len() > 8192
    {
        return Err("Check the provider name, interface, endpoint and model.".into());
    }
    if !local && key.is_empty() && config.kind != "compatible" {
        return Err("This provider requires an API key.".into());
    }
    if config.kind == "openai" && (endpoint != "https://api.openai.com/v1" || key.is_empty()) {
        return Err("OpenAI requires the official endpoint and a keychain credential.".into());
    }
    let id = Uuid::new_v4();
    let dir = directory(&app)?;
    let public = Profile {
        id,
        name: name.into(),
        kind: config.kind,
        endpoint: endpoint.into(),
        model: model.into(),
        has_key: !key.is_empty(),
    };
    if public.has_key {
        let secret = Credential {
            endpoint: public.endpoint.clone(),
            kind: public.kind.clone(),
            value: key,
        };
        entry(id)?
            .set_password(&serde_json::to_string(&secret).map_err(|_| "Invalid credential.")?)
            .map_err(|_| "Could not store the credential in the system keychain.")?;
    }
    let temp = dir.join(format!(".{id}.tmp"));
    let bytes = serde_json::to_vec(&public).map_err(|_| "Invalid provider metadata.")?;
    if fs::write(&temp, bytes)
        .and_then(|_| fs::rename(&temp, dir.join(format!("{id}.json"))))
        .is_err()
    {
        let _ = fs::remove_file(temp);
        if public.has_key {
            let _ = entry(id)?.delete_credential();
        }
        return Err("Could not save the provider.".into());
    }
    Ok(public)
}
#[tauri::command]
pub async fn provider_remove(app: AppHandle, id: Uuid) -> Result<(), String> {
    let p = profile(&app, id)?;
    if p.has_key {
        match entry(id)?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => {}
            Err(_) => return Err("Could not remove the credential from the keychain.".into()),
        }
    }
    fs::remove_file(directory(&app)?.join(format!("{id}.json")))
        .map_err(|_| "Could not remove the provider.".into())
}
#[tauri::command]
pub async fn provider_action(
    app: AppHandle,
    id: Uuid,
    project: Option<Uuid>,
    research: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let p = profile(&app, id)?;
    let mut key = String::new();
    if p.has_key {
        let raw = entry(id)?.get_password().map_err(|error| match error {
            keyring::Error::NoEntry => "The saved key is missing from the system keychain. Add a provider with a current key in Settings.",
            _ => "The system keychain denied access to this connection. Unlock the keychain and test the connection again.",
        })?;
        let secret: Credential =
            serde_json::from_str(&raw).map_err(|_| "Invalid keychain entry.")?;
        if secret.endpoint != p.endpoint || secret.kind != p.kind {
            return Err(
                "Endpoint changed. Save a new connection before using this credential.".into(),
            );
        }
        key = secret.value;
    }
    let session = app
        .state::<Engine>()
        .session
        .lock()
        .unwrap()
        .clone()
        .ok_or("Local engine is not ready.")?;
    let credential =
        serde_json::json!({"kind":p.kind,"model":p.model,"endpoint":p.endpoint,"key":key});
    let (path, body) = if let Some(settings) = research {
        let pid = project.ok_or("Choose a project before starting research.")?;
        let loopback = p.kind == "compatible"
            && url::Url::parse(&p.endpoint).is_ok_and(|u| {
                matches!(u.scheme(), "http" | "https")
                    && matches!(u.host_str(), Some("127.0.0.1" | "[::1]" | "localhost"))
                    && u.username().is_empty()
                    && u.password().is_none()
                    && u.fragment().is_none()
                    && u.query().is_none()
            });
        let official = matches!(p.kind.as_str(), "openai" | "compatible")
            && p.endpoint == "https://api.openai.com/v1"
            && p.has_key;
        if !(loopback || official) {
            return Err("Select a saved local model or a budgeted research connection.".into());
        }
        (
            format!("/projects/{pid}/research"),
            serde_json::json!({"connection":credential,"settings":settings}),
        )
    } else {
        (
            match project {
                Some(pid) => format!("/projects/{pid}/run"),
                None => "/providers/test".into(),
            },
            credential,
        )
    };
    let response = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(std::time::Duration::from_secs(100))
        .build()
        .map_err(|_| "Cannot contact the local engine.")?
        .post(format!("{}{path}", session.url))
        .bearer_auth(session.token)
        .json(&body)
        .send()
        .await
        .map_err(|_| "The local engine did not respond.")?;
    let status = response.status();
    let data: serde_json::Value = response
        .json()
        .await
        .map_err(|_| "Unexpected engine response.")?;
    if !status.is_success() {
        return Err(data["detail"]
            .as_str()
            .unwrap_or("The operation failed.")
            .into());
    }
    Ok(data)
}
