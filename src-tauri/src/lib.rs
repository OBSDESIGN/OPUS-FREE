use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use tauri::Manager;

struct ServerState(Mutex<Option<Child>>);

fn find_app_dir() -> PathBuf {
    if let Ok(cwd) = std::env::current_dir() {
        if cwd.join("server.py").exists() { return cwd; }
        if let Some(parent) = cwd.parent() {
            if parent.join("server.py").exists() { return parent.to_path_buf(); }
        }
    }
    std::env::current_dir().unwrap_or_default()
}

fn start_server(app: &tauri::AppHandle) -> std::io::Result<Child> {
    // 1) Bundled backend (production)
    if let Ok(res) = app.path().resource_dir() {
        let backend = res.join("backend").join("clipper-server.exe");
        if backend.exists() {
            let mut cmd = Command::new(&backend);
            cmd.env("CLIPPER_NO_BROWSER", "1")
                .current_dir(backend.parent().unwrap_or(&res));
            #[cfg(target_os = "windows")]
            {
                use std::os::windows::process::CommandExt;
                cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
            }
            return cmd.spawn();
        }
    }

    // 2) Dev fallback: python server.py
    let app_dir = find_app_dir();
    let venv_py = app_dir.join(".venv").join("Scripts").join("python.exe");
    let py = if venv_py.exists() { venv_py } else { PathBuf::from("python") };

    let mut cmd = Command::new(py);
    cmd.arg("server.py")
        .env("CLIPPER_NO_BROWSER", "1")
        .current_dir(&app_dir);
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    cmd.spawn()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            match start_server(&app.handle()) {
                Ok(child) => { app.manage(ServerState(Mutex::new(Some(child)))); }
                Err(e) => { eprintln!("Impossibile avviare backend: {e}"); }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                if let Some(state) = window.try_state::<ServerState>() {
                    if let Ok(mut guard) = state.0.lock() {
                        if let Some(mut child) = guard.take() {
                            let _ = child.kill();
                        }
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
