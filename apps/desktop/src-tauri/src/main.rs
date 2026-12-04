#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use std::{
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
};
use tauri::Manager;
#[cfg(all(test, target_os = "macos"))]
mod openai_live_test;
mod providers;
#[derive(Clone, serde::Serialize)]
struct Session {
    url: String,
    token: String,
}
#[tauri::command]
fn engine_session(engine: tauri::State<'_, Engine>) -> Result<Session, String> {
    engine
        .session
        .lock()
        .unwrap()
        .clone()
        .ok_or("Local engine is starting.".into())
}

#[derive(Default)]
struct Engine {
    session: Mutex<Option<Session>>,
    child: Mutex<Option<Child>>,
    status: Mutex<String>,
}

fn engine_command() -> Result<Command, String> {
    if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../services/engine");
        let executable = if cfg!(windows) {
            ".venv/Scripts/python.exe"
        } else {
            ".venv/bin/python"
        };
        let mut command = Command::new(root.join(executable));
        command.current_dir(root).args(["-m", "sift_engine"]);
        Ok(command)
    } else {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        Ok(Command::new(exe.with_file_name(if cfg!(windows) {
            "sift-engine.exe"
        } else {
            "sift-engine"
        })))
    }
}

fn start_engine(app: tauri::AppHandle) -> Result<(), String> {
    let mut child = engine_command()?
        .env(
            "SIFT_DATA_DIR",
            app.path()
                .app_local_data_dir()
                .map_err(|e| e.to_string())?
                .join("lab"),
        )
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| e.to_string())?;
    let stdout = child.stdout.take().ok_or("Missing readiness channel")?;
    let state = app.state::<Engine>();
    *state.child.lock().unwrap() = Some(child);
    let mut line = String::new();
    BufReader::new(stdout)
        .read_line(&mut line)
        .map_err(|e| e.to_string())?;
    let ready: serde_json::Value = serde_json::from_str(&line).map_err(|e| e.to_string())?;
    let port = ready
        .get("port")
        .and_then(|p| p.as_u64())
        .filter(|p| (1..=65535).contains(p))
        .ok_or("Invalid readiness message")?;
    let token = ready
        .get("token")
        .and_then(|v| v.as_str())
        .ok_or("Missing session token")?;
    *state.session.lock().unwrap() = Some(Session {
        url: format!("http://127.0.0.1:{port}"),
        token: token.to_string(),
    });
    Ok(())
}

#[tauri::command]
fn engine_status(engine: tauri::State<'_, Engine>) -> String {
    if let Some(child) = engine.child.lock().unwrap().as_mut() {
        if matches!(child.try_wait(), Ok(Some(_))) {
            return "offline".into();
        }
    }
    engine.status.lock().unwrap().clone()
}

fn main() {
    tauri::Builder::default()
        .manage(Engine::default())
        .setup(|app| {
            let handle = app.handle().clone();
            *app.state::<Engine>().status.lock().unwrap() = "starting".into();
            std::thread::spawn(move || {
                let status = match start_engine(handle.clone()) {
                    Ok(()) => "ready",
                    Err(error) => {
                        eprintln!("Engine startup failed: {error}");
                        "offline"
                    }
                };
                *handle.state::<Engine>().status.lock().unwrap() = status.into();
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            engine_status,
            engine_session,
            providers::provider_list,
            providers::provider_save,
            providers::provider_remove,
            providers::provider_action
        ])
        .build(tauri::generate_context!())
        .expect("Sift could not open its window")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(mut child) = app.state::<Engine>().child.lock().unwrap().take() {
                    drop(child.stdin.take());
                    for _ in 0..40 {
                        if matches!(child.try_wait(), Ok(Some(_))) {
                            return;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(50));
                    }
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        });
}
