#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use std::{
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
};
use tauri::Manager;

#[derive(Default)]
struct Engine {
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
    ready
        .get("port")
        .and_then(|p| p.as_u64())
        .filter(|p| (1..=65535).contains(p))
        .ok_or("Invalid readiness message")?;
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
        .invoke_handler(tauri::generate_handler![engine_status])
        .build(tauri::generate_context!())
        .expect("Sift could not open its window")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(mut child) = app.state::<Engine>().child.lock().unwrap().take() {
                    drop(child.stdin.take());
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        });
}
