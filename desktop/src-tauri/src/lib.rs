//! Native shell for the J.A.R.V.I.S. command center.
//!
//! Responsibilities kept deliberately small:
//! - hand the owner token (read from disk, never logged) to the webview – or, as a client of a
//!   remote Core (`client.json`, over Tailscale), its address and token,
//! - menu bar (tray) icon with quick actions,
//! - global shortcut to summon the window,
//! - the voice pill under the notch, summoned with the Fn key or a fallback key (island.rs, fn_key.rs),
//! - hide-to-tray on close, optional launch at login.

mod core_client;
mod fn_key;
mod island;
mod launcher;

use std::sync::atomic::{AtomicBool, Ordering};

use tauri::{
    image::Image,
    menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem},
    tray::TrayIconBuilder,
    AppHandle, Emitter, Manager, RunEvent, WindowEvent,
};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

/// Tracks whether push-to-talk was started from the tray menu (toggle semantics).
static TRAY_PTT_ACTIVE: AtomicBool = AtomicBool::new(false);

/// Returns the owner device token for the local core. The value is never logged.
#[tauri::command]
fn get_core_token() -> Result<String, String> {
    let token = core_client::read_token()?;
    println!("[jarvis-desktop] core token loaded ({} chars)", token.len());
    Ok(token)
}

/// Where the webview finds the Core: `{"core_url": null, "token": …}` for the local Core (always on the Mac
/// unless a client.json exists), or the remote Core's address and token. The token is never logged.
#[tauri::command]
fn get_core_connection() -> Result<serde_json::Value, String> {
    if let Some(remote) = core_client::remote_core() {
        println!("[jarvis-desktop] remote core {} ({} chars token)", remote.core_url, remote.token.len());
        return Ok(serde_json::json!({ "core_url": remote.core_url, "token": remote.token, "remote": true }));
    }
    let token = core_client::read_token()?;
    println!("[jarvis-desktop] core token loaded ({} chars)", token.len());
    Ok(serde_json::json!({ "core_url": null, "token": token, "remote": false }))
}

/// Saves the remote Core this app connects to (connection form in the app); effective after a restart.
#[tauri::command]
fn set_core_connection(core_url: String, token: String) -> Result<(), String> {
    core_client::save_remote(&core_url, &token)
}

/// Back to the local Core (removes client.json).
#[tauri::command]
fn clear_core_connection() -> Result<(), String> {
    core_client::clear_remote()
}

/// Lets the frontend write short diagnostic lines to stdout (used for headless smoke tests).
/// Callers must never pass secrets here.
#[tauri::command]
fn frontend_log(message: String) {
    let clipped: String = message.chars().take(300).collect();
    println!("[jarvis-desktop/ui] {clipped}");
}

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn build_tray(app: &tauri::App) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Öffnen", true, None::<&str>)?;
    let ptt = MenuItem::with_id(app, "ptt", "Push-to-Talk starten", true, None::<&str>)?;
    let kill = MenuItem::with_id(app, "killswitch", "Not-Aus", true, None::<&str>)?;
    let restart = MenuItem::with_id(app, "restart", "Dienste neu starten", true, None::<&str>)?;
    let stop_on_quit = CheckMenuItem::with_id(
        app,
        "stop_on_quit",
        "Dienste beim Beenden stoppen",
        true,
        launcher::stop_on_quit(),
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, "quit", "Beenden", true, Some("CmdOrCtrl+Q"))?;
    let sep_a = PredefinedMenuItem::separator(app)?;
    let sep_b = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &ptt, &sep_a, &kill, &restart, &stop_on_quit, &sep_b, &quit])?;

    let ptt_item = ptt.clone();
    TrayIconBuilder::with_id("jarvis-tray")
        .icon(Image::from_bytes(include_bytes!("../icons/tray.png"))?)
        .icon_as_template(true)
        .tooltip("J.A.R.V.I.S.")
        .menu(&menu)
        .show_menu_on_left_click(true)
        .on_menu_event(move |app, event| match event.id().as_ref() {
            "open" => show_main_window(app),
            "ptt" => {
                let starting = !TRAY_PTT_ACTIVE.load(Ordering::SeqCst);
                let action = if starting { "ptt_start" } else { "ptt_stop" };
                TRAY_PTT_ACTIVE.store(starting, Ordering::SeqCst);
                let _ = ptt_item.set_text(if starting {
                    "Push-to-Talk beenden"
                } else {
                    "Push-to-Talk starten"
                });
                let handle = app.clone();
                let body = format!("{{\"action\":\"{action}\"}}");
                if core_client::is_remote() {
                    delegate(app, action, "/api/voice/command", &body);
                    return;
                }
                std::thread::spawn(move || {
                    let outcome = core_client::post_json("/api/voice/command", &body);
                    report(&handle, action, outcome);
                });
            }
            "killswitch" => {
                if core_client::is_remote() {
                    delegate(
                        app,
                        "killswitch",
                        "/api/system/killswitch",
                        r#"{"engaged":true,"reason":"Not-Aus über die Menüleiste"}"#,
                    );
                    return;
                }
                let handle = app.clone();
                std::thread::spawn(move || {
                    let outcome = core_client::post_json(
                        "/api/system/killswitch",
                        r#"{"engaged":true,"reason":"Not-Aus über die Menüleiste"}"#,
                    );
                    report(&handle, "killswitch", outcome);
                });
            }
            "restart" => {
                let handle = app.clone();
                std::thread::spawn(move || {
                    launcher::stop_services();
                    launcher::start_services(&handle);
                });
            }
            "stop_on_quit" => {
                // the check mark already toggled; persist what it now shows
                let stop = stop_on_quit.is_checked().unwrap_or(true);
                launcher::set_stop_on_quit(stop);
            }
            "quit" => app.exit(0),
            _ => {}
        })
        .build(app)?;
    Ok(())
}

/// Remote Core: the webview sends the request over HTTPS (Rust here only speaks plain HTTP to the loopback core).
fn delegate(app: &AppHandle, action: &str, path: &str, body: &str) {
    show_main_window(app);
    let parsed: serde_json::Value = serde_json::from_str(body).unwrap_or(serde_json::Value::Null);
    let _ = app.emit(
        "tray-request",
        serde_json::json!({ "action": action, "path": path, "body": parsed }),
    );
}

/// Forwards the outcome of a tray action to the webview (toast + refresh) and stdout.
fn report(app: &AppHandle, action: &str, outcome: Result<u16, String>) {
    let (ok, detail) = match outcome {
        Ok(code) if (200..300).contains(&code) => (true, format!("HTTP {code}")),
        Ok(code) => (false, format!("HTTP {code}")),
        Err(e) => (false, e),
    };
    println!("[jarvis-desktop] tray action {action}: ok={ok} ({detail})");
    let _ = app.emit(
        "tray-action",
        serde_json::json!({ "action": action, "ok": ok, "detail": detail }),
    );
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let summon = Shortcut::new(Some(Modifiers::SUPER | Modifiers::SHIFT), Code::KeyJ);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if shortcut == &summon && event.state() == ShortcutState::Pressed {
                        show_main_window(app);
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![
            get_core_token,
            get_core_connection,
            set_core_connection,
            clear_core_connection,
            frontend_log,
            island::island_status,
            island::island_settings_set,
            island::island_request_permission,
            island::island_open_system_settings,
            island::island_geometry,
            island::island_show,
            island::island_hide,
            island::island_hit_rect
        ])
        .setup(move |app| {
            build_tray(app)?;
            island::init(app.handle()); // voice pill under the notch + Fn / fallback key (macOS)
            launcher::start_services(app.handle());
            if let Err(e) = app.global_shortcut().register(summon) {
                eprintln!("[jarvis-desktop] global shortcut Cmd+Shift+J unavailable: {e}");
            }
            match core_client::remote_core() {
                Some(remote) => println!("[jarvis-desktop] started, remote core at {}", remote.core_url),
                None => println!("[jarvis-desktop] started, core at {}", core_client::CORE_ADDR),
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window hides it to the menu bar; "Beenden" in the tray quits.
            if let WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the J.A.R.V.I.S. desktop app");

    app.run(|handle, event| {
        // Quitting J.A.R.V.I.S. stops its services too (PostgreSQL keeps running).
        if let RunEvent::Exit = event {
            if launcher::stop_on_quit() {
                launcher::stop_services();
            }
        }
        #[cfg(target_os = "macos")]
        if let RunEvent::Reopen { .. } = event {
            show_main_window(handle);
        }
        #[cfg(not(target_os = "macos"))]
        let _ = handle;
    });
}
