//! The voice pill under the notch ("island"): a borderless, transparent, always-on-top window that only exists
//! on screen while it is needed, plus the keys that summon it.
//!
//! - Keys: the Fn key (fn_key.rs, needs Input Monitoring) and/or a fallback hot key (global-shortcut plugin,
//!   default ⌥ Space). Both feed one press tracker that emits `island-key` events to the pill window:
//!   `down`, `hold` (still held after HOLD_THRESHOLD_MS → record), `up` (with duration), `chord` (another key
//!   while Fn is held → not meant for Jarvis), `escape`. The hold timer lives here on purpose: WebKit throttles
//!   timers in hidden windows, and the pill window is hidden until a press needs it.
//! - Window: positioned at the top centre of the menu-bar screen; its height covers the menu bar so the pill can
//!   grow out of the notch. While visible, the cursor is polled (25 Hz) against the pill's rectangle reported by
//!   the webview: clicks outside it go through to the app below (`set_ignore_cursor_events`) and hover is sent as
//!   `island-hover` (the pill stays open while the pointer rests on it).
//! - Settings (`island.json` in the data folder): Fn on/off, fallback on/off and its key, auto-close delay.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

use crate::{core_client, fn_key};

pub const LABEL: &str = "island";
/// Tap vs. hold: a press shorter than this opens the pill without recording. Same value as
/// `HOLD_THRESHOLD_MS` in desktop/src/island/machine.ts.
pub const HOLD_THRESHOLD_MS: u64 = 250;
/// Window size in points (the pill itself is at most PILL_MAX_* inside it, see island/Island.tsx).
const WIN_W: f64 = 640.0;
const WIN_H_BELOW_MENU_BAR: f64 = 500.0;
const FALLBACK_CHOICES: &[&str] = &["Alt+Space", "Control+Alt+Space", "Shift+Alt+Space", "Alt+Super+J"];

// ------------------------------------------------------------------ settings

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct IslandSettings {
    pub fn_enabled: bool,
    pub fallback_enabled: bool,
    pub fallback_shortcut: String,
    /// seconds of inactivity before the pill closes by itself
    pub auto_close_s: u32,
    /// the Input Monitoring prompt was shown once already
    pub permission_prompted: bool,
}

impl Default for IslandSettings {
    fn default() -> Self {
        Self {
            fn_enabled: cfg!(target_os = "macos"),
            fallback_enabled: true,
            fallback_shortcut: "Alt+Space".into(),
            auto_close_s: 8,
            permission_prompted: false,
        }
    }
}

impl IslandSettings {
    /// Clamps values and falls back to the default key when the stored one is not offered (any more).
    pub fn sanitized(mut self) -> Self {
        self.auto_close_s = self.auto_close_s.clamp(3, 60);
        if !FALLBACK_CHOICES.contains(&self.fallback_shortcut.as_str()) {
            self.fallback_shortcut = IslandSettings::default().fallback_shortcut;
        }
        self
    }
}

fn settings_path() -> Option<std::path::PathBuf> {
    core_client::data_dir().ok().map(|d| d.join("island.json"))
}

fn load_settings() -> IslandSettings {
    settings_path()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|raw| serde_json::from_str::<IslandSettings>(&raw).ok())
        .unwrap_or_default()
        .sanitized()
}

fn save_settings(s: &IslandSettings) -> Result<(), String> {
    let path = settings_path().ok_or("Kein Datenordner für die Einstellungen")?;
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let raw = serde_json::to_string_pretty(s).map_err(|e| e.to_string())?;
    std::fs::write(path, raw).map_err(|e| e.to_string())
}

static SETTINGS: Mutex<Option<IslandSettings>> = Mutex::new(None);
static FALLBACK: Mutex<Option<(String, Result<(), String>)>> = Mutex::new(None);

fn settings() -> IslandSettings {
    let mut guard = SETTINGS.lock().unwrap_or_else(|e| e.into_inner());
    guard.get_or_insert_with(load_settings).clone()
}

// ------------------------------------------------------------------ press tracker

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Source {
    Fn,
    Fallback,
}

#[derive(Clone, Debug, Serialize)]
struct KeyEvent {
    kind: &'static str,
    source: Source,
    #[serde(skip_serializing_if = "Option::is_none")]
    duration_ms: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    held: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    chord: Option<bool>,
}

struct Press {
    id: u64,
    source: Source,
    at: Instant,
    held: bool,
    chord: bool,
}

static PRESS: Mutex<Option<Press>> = Mutex::new(None);
static PRESS_SEQ: AtomicU64 = AtomicU64::new(0);
static VISIBLE: AtomicBool = AtomicBool::new(false);
static ESCAPE_REGISTERED: AtomicBool = AtomicBool::new(false);

fn emit_key(app: &AppHandle, ev: KeyEvent) {
    let _ = app.emit_to(LABEL, "island-key", ev);
}

fn press_down(app: &AppHandle, source: Source) {
    let id = {
        let mut guard = PRESS.lock().unwrap_or_else(|e| e.into_inner());
        if guard.is_some() {
            return; // key repeat or the other key while one is held
        }
        let id = PRESS_SEQ.fetch_add(1, Ordering::SeqCst) + 1;
        *guard = Some(Press { id, source, at: Instant::now(), held: false, chord: false });
        id
    };
    emit_key(app, KeyEvent { kind: "down", source, duration_ms: None, held: None, chord: None });
    let handle = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(HOLD_THRESHOLD_MS));
        let fire = {
            let mut guard = PRESS.lock().unwrap_or_else(|e| e.into_inner());
            match guard.as_mut() {
                Some(p) if p.id == id && !p.chord => {
                    p.held = true;
                    true
                }
                _ => false,
            }
        };
        if fire {
            emit_key(&handle, KeyEvent { kind: "hold", source, duration_ms: Some(HOLD_THRESHOLD_MS), held: Some(true), chord: None });
        }
    });
}

fn press_up(app: &AppHandle, source: Source) {
    let press = {
        let mut guard = PRESS.lock().unwrap_or_else(|e| e.into_inner());
        match guard.as_ref() {
            Some(p) if p.source == source => guard.take(),
            _ => None,
        }
    };
    if let Some(p) = press {
        let duration = p.at.elapsed().as_millis() as u64;
        emit_key(app, KeyEvent { kind: "up", source, duration_ms: Some(duration), held: Some(p.held), chord: Some(p.chord) });
    }
}

fn press_chord(app: &AppHandle) {
    let source = {
        let mut guard = PRESS.lock().unwrap_or_else(|e| e.into_inner());
        match guard.as_mut() {
            Some(p) if p.source == Source::Fn && !p.held && !p.chord => {
                p.chord = true;
                Some(p.source)
            }
            _ => None,
        }
    };
    if let Some(source) = source {
        emit_key(app, KeyEvent { kind: "chord", source, duration_ms: None, held: None, chord: Some(true) });
    }
}

fn escape(app: &AppHandle) {
    if VISIBLE.load(Ordering::SeqCst) {
        emit_key(app, KeyEvent { kind: "escape", source: Source::Fn, duration_ms: None, held: None, chord: None });
    }
}

fn on_tap_signal(app: &AppHandle, signal: fn_key::TapSignal) {
    use fn_key::TapSignal::*;
    match signal {
        FnDown if settings().fn_enabled => press_down(app, Source::Fn),
        FnUp => press_up(app, Source::Fn),
        Chord => press_chord(app),
        Escape => escape(app),
        _ => {}
    }
}

// ------------------------------------------------------------------ fallback hot key and Escape

fn apply_fallback(app: &AppHandle, s: &IslandSettings) {
    let gs = app.global_shortcut();
    let mut current = FALLBACK.lock().unwrap_or_else(|e| e.into_inner());
    let wanted = s.fallback_enabled.then(|| s.fallback_shortcut.clone());
    if let Some((key, Ok(()))) = current.as_ref() {
        if Some(key) == wanted.as_ref() {
            return; // already registered
        }
    }
    if let Some((old, Ok(()))) = current.take() {
        if let Ok(sc) = old.parse::<Shortcut>() {
            let _ = gs.unregister(sc);
        }
    }
    let Some(key) = wanted else { return };
    let result = key
        .parse::<Shortcut>()
        .map_err(|e| e.to_string())
        .and_then(|sc| {
            gs.on_shortcut(sc, |app, _sc, event| match event.state() {
                ShortcutState::Pressed => press_down(app, Source::Fallback),
                ShortcutState::Released => press_up(app, Source::Fallback),
            })
            .map_err(|e| e.to_string())
        });
    if let Err(e) = &result {
        eprintln!("[jarvis-desktop] pill fallback key {key} unavailable: {e}");
    }
    *current = Some((key, result));
}

/// Without the Fn watcher (no permission) Escape is taken as a hot key while the pill is visible.
fn set_escape_hotkey(app: &AppHandle, on: bool) {
    let gs = app.global_shortcut();
    let Ok(esc) = "Escape".parse::<Shortcut>() else { return };
    if on && !fn_key::running() && !ESCAPE_REGISTERED.swap(true, Ordering::SeqCst) {
        let ok = gs
            .on_shortcut(esc, |app, _sc, event| {
                if event.state() == ShortcutState::Pressed {
                    escape(app);
                }
            })
            .is_ok();
        ESCAPE_REGISTERED.store(ok, Ordering::SeqCst);
    } else if !on && ESCAPE_REGISTERED.swap(false, Ordering::SeqCst) {
        let _ = gs.unregister(esc);
    }
}

// ------------------------------------------------------------------ window

#[derive(Clone, Copy, Debug, Serialize, PartialEq)]
pub struct Geometry {
    /// the menu-bar screen has a camera housing
    pub notch: bool,
    pub notch_width: f64,
    /// height of the menu bar (= notch height on notched Macs), points
    pub top_inset: f64,
    pub width: f64,
    pub height: f64,
    /// left edge of the window on the screen, points
    pub x: f64,
}

static GEOMETRY: Mutex<Option<Geometry>> = Mutex::new(None);

/// Notch width from the two areas left and right of the camera housing.
pub fn geometry_from(screen_w: f64, menu_bar_h: f64, safe_top: f64, aux_left_w: f64, aux_right_w: f64) -> Geometry {
    let notch = safe_top > 0.0 && aux_left_w > 0.0 && aux_right_w > 0.0;
    let notch_width = if notch { (screen_w - aux_left_w - aux_right_w).max(0.0) } else { 0.0 };
    let top_inset = if menu_bar_h > 0.0 { menu_bar_h } else if safe_top > 0.0 { safe_top } else { 24.0 };
    let width = WIN_W.min(screen_w);
    Geometry { notch, notch_width, top_inset, width, height: top_inset + WIN_H_BELOW_MENU_BAR, x: ((screen_w - width) / 2.0).max(0.0) }
}

/// Must run on the main thread (AppKit).
#[cfg(target_os = "macos")]
fn measure_screen() -> Option<Geometry> {
    use objc2::MainThreadMarker;
    use objc2_app_kit::NSScreen;
    let mtm = MainThreadMarker::new()?;
    let screen = NSScreen::screens(mtm).firstObject()?; // [0] carries the menu bar
    let frame = screen.frame();
    let visible = screen.visibleFrame();
    let safe = screen.safeAreaInsets();
    let left = screen.auxiliaryTopLeftArea();
    let right = screen.auxiliaryTopRightArea();
    let menu_bar = (frame.origin.y + frame.size.height) - (visible.origin.y + visible.size.height);
    Some(geometry_from(frame.size.width, menu_bar.max(0.0), safe.top, left.size.width, right.size.width))
}

#[cfg(not(target_os = "macos"))]
fn measure_screen() -> Option<Geometry> {
    None
}

/// Places the window at the top centre of the menu-bar screen (main thread).
fn place(win: &WebviewWindow) {
    let Some(g) = measure_screen() else { return };
    let _ = win.set_size(tauri::LogicalSize::new(g.width, g.height));
    let _ = win.set_position(tauri::LogicalPosition::new(g.x, 0.0));
    *GEOMETRY.lock().unwrap_or_else(|e| e.into_inner()) = Some(g);
    let _ = win.emit_to(LABEL, "island-geometry", g);
}

/// Above the menu bar, on every Space and next to full-screen apps; never in the window cycle.
#[cfg(target_os = "macos")]
fn float_above_menu_bar(win: &WebviewWindow) {
    use objc2::runtime::AnyObject;
    let Ok(ptr) = win.ns_window() else { return };
    let ns = ptr as *mut AnyObject;
    if ns.is_null() {
        return;
    }
    const NS_STATUS_WINDOW_LEVEL: isize = 25;
    // CanJoinAllSpaces | Stationary | IgnoresCycle | FullScreenAuxiliary
    const BEHAVIOUR: usize = (1 << 0) | (1 << 4) | (1 << 6) | (1 << 8);
    unsafe {
        let _: () = objc2::msg_send![ns, setLevel: NS_STATUS_WINDOW_LEVEL];
        let _: () = objc2::msg_send![ns, setCollectionBehavior: BEHAVIOUR];
        let _: () = objc2::msg_send![ns, setHasShadow: false];
    }
}

fn create_window(app: &AppHandle) -> tauri::Result<()> {
    let win = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("island.html".into()))
        .title("J.A.R.V.I.S. Sprachpille")
        .inner_size(WIN_W, WIN_H_BELOW_MENU_BAR + 38.0)
        .position(0.0, 0.0)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .resizable(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .visible(false)
        .focused(false)
        .focusable(false)
        .accept_first_mouse(true)
        .visible_on_all_workspaces(true)
        .build()?;
    #[cfg(target_os = "macos")]
    float_above_menu_bar(&win);
    let _ = win.set_ignore_cursor_events(true);
    place(&win);
    Ok(())
}

// ------------------------------------------------------------------ hit test while visible

#[derive(Clone, Copy, Debug, Deserialize, Default)]
pub struct HitRect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

static HIT: Mutex<HitRect> = Mutex::new(HitRect { x: 0.0, y: 0.0, width: 0.0, height: 0.0 });
static POLLING: AtomicBool = AtomicBool::new(false);

pub fn inside(rect: &HitRect, x: f64, y: f64) -> bool {
    rect.width > 0.0 && x >= rect.x && x <= rect.x + rect.width && y >= rect.y && y <= rect.y + rect.height
}

fn start_hover_poll(app: &AppHandle) {
    if POLLING.swap(true, Ordering::SeqCst) {
        return;
    }
    let app = app.clone();
    std::thread::spawn(move || {
        let mut hover = false;
        while VISIBLE.load(Ordering::SeqCst) {
            if let Some(win) = app.get_webview_window(LABEL) {
                let now = (|| {
                    let cursor = app.cursor_position().ok()?;
                    let origin = win.outer_position().ok()?;
                    let scale = win.scale_factor().ok()?;
                    let rect = *HIT.lock().unwrap_or_else(|e| e.into_inner());
                    Some(inside(&rect, (cursor.x - origin.x as f64) / scale, (cursor.y - origin.y as f64) / scale))
                })()
                .unwrap_or(false);
                if now != hover {
                    hover = now;
                    let _ = win.set_ignore_cursor_events(!hover);
                    let _ = win.emit_to(LABEL, "island-hover", hover);
                }
            }
            std::thread::sleep(Duration::from_millis(40));
        }
        if let Some(win) = app.get_webview_window(LABEL) {
            let _ = win.set_ignore_cursor_events(true);
        }
        POLLING.store(false, Ordering::SeqCst);
    });
}

// ------------------------------------------------------------------ commands

#[derive(Serialize)]
pub struct IslandStatus {
    supported: bool,
    /// "granted" | "missing" | "unsupported"
    input_monitoring: &'static str,
    fn_watcher: bool,
    fallback_registered: bool,
    fallback_error: Option<String>,
    fallback_choices: Vec<&'static str>,
    hold_threshold_ms: u64,
    settings: IslandSettings,
}

fn status() -> IslandStatus {
    let mac = cfg!(target_os = "macos");
    let fallback = FALLBACK.lock().unwrap_or_else(|e| e.into_inner()).clone();
    IslandStatus {
        supported: mac,
        input_monitoring: if !mac { "unsupported" } else if fn_key::has_permission() || fn_key::running() { "granted" } else { "missing" },
        fn_watcher: fn_key::running(),
        fallback_registered: matches!(fallback, Some((_, Ok(())))),
        fallback_error: fallback.and_then(|(_, r)| r.err()),
        fallback_choices: FALLBACK_CHOICES.to_vec(),
        hold_threshold_ms: HOLD_THRESHOLD_MS,
        settings: settings(),
    }
}

#[tauri::command]
pub fn island_status() -> IslandStatus {
    status()
}

#[tauri::command]
pub fn island_settings_set(app: AppHandle, settings: IslandSettings) -> Result<IslandStatus, String> {
    let next = IslandSettings { permission_prompted: self::settings().permission_prompted, ..settings }.sanitized();
    save_settings(&next)?;
    *SETTINGS.lock().unwrap_or_else(|e| e.into_inner()) = Some(next.clone());
    apply_fallback(&app, &next);
    if next.fn_enabled {
        start_fn_watcher(&app);
    }
    let _ = app.emit("island-settings", next);
    Ok(status())
}

/// Shows the system prompt for Input Monitoring (once per app identity) and remembers that it was asked.
#[tauri::command]
pub fn island_request_permission() -> bool {
    let granted = fn_key::request_permission();
    let mut s = settings();
    if !s.permission_prompted {
        s.permission_prompted = true;
        let _ = save_settings(&s);
        *SETTINGS.lock().unwrap_or_else(|e| e.into_inner()) = Some(s);
    }
    granted
}

/// Opens System Settings at the page that matters: "input" (Input Monitoring) or "keyboard" (Fn key action).
#[tauri::command]
pub fn island_open_system_settings(page: String) -> Result<(), String> {
    let url = match page.as_str() {
        "input" => "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent",
        "keyboard" => "x-apple.systempreferences:com.apple.Keyboard-Settings.extension",
        _ => return Err("Unbekannte Einstellungsseite".into()),
    };
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("/usr/bin/open").arg(url).spawn().map(|_| ()).map_err(|e| e.to_string())
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = url;
        Err("Nur auf macOS".into())
    }
}

#[tauri::command]
pub fn island_geometry() -> Option<Geometry> {
    *GEOMETRY.lock().unwrap_or_else(|e| e.into_inner())
}

#[tauri::command]
pub fn island_show(app: AppHandle) -> Result<(), String> {
    let win = app.get_webview_window(LABEL).ok_or("Die Sprachpille gibt es nur auf macOS")?;
    let placed = win.clone();
    let _ = app.run_on_main_thread(move || place(&placed)); // the menu-bar screen may have changed
    VISIBLE.store(true, Ordering::SeqCst);
    win.show().map_err(|e| e.to_string())?;
    set_escape_hotkey(&app, true);
    start_hover_poll(&app);
    Ok(())
}

#[tauri::command]
pub fn island_hide(app: AppHandle) -> Result<(), String> {
    VISIBLE.store(false, Ordering::SeqCst);
    set_escape_hotkey(&app, false);
    *HIT.lock().unwrap_or_else(|e| e.into_inner()) = HitRect::default();
    if let Some(win) = app.get_webview_window(LABEL) {
        let _ = win.set_ignore_cursor_events(true);
        win.hide().map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// The pill's rectangle inside the window (CSS pixels = points); everything else lets clicks through.
#[tauri::command]
pub fn island_hit_rect(rect: HitRect) {
    *HIT.lock().unwrap_or_else(|e| e.into_inner()) = rect;
}

// ------------------------------------------------------------------ setup

fn start_fn_watcher(app: &AppHandle) {
    let handle = app.clone();
    fn_key::start(Box::new(move |signal| on_tap_signal(&handle, signal)));
}

/// Called once from `setup` (main thread).
pub fn init(app: &AppHandle) {
    if !cfg!(target_os = "macos") {
        return; // the pill and the Fn key are macOS features; the rest of the app is unchanged elsewhere
    }
    if let Err(e) = create_window(app) {
        eprintln!("[jarvis-desktop] voice pill window unavailable: {e}");
        return;
    }
    let s = settings();
    apply_fallback(app, &s);
    if s.fn_enabled {
        start_fn_watcher(app);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn notch_width_comes_from_the_areas_beside_the_camera() {
        let g = geometry_from(1512.0, 38.0, 38.0, 662.0, 662.0);
        assert!(g.notch);
        assert_eq!(g.notch_width, 188.0);
        assert_eq!(g.top_inset, 38.0);
        assert_eq!(g.x, (1512.0 - 640.0) / 2.0);
        let flat = geometry_from(2560.0, 25.0, 0.0, 0.0, 0.0);
        assert!(!flat.notch);
        assert_eq!(flat.notch_width, 0.0);
        assert_eq!(flat.top_inset, 25.0);
    }

    #[test]
    fn settings_are_clamped_and_unknown_keys_fall_back() {
        let s = IslandSettings { auto_close_s: 1, fallback_shortcut: "Super+Q".into(), ..IslandSettings::default() }.sanitized();
        assert_eq!(s.auto_close_s, 3);
        assert_eq!(s.fallback_shortcut, "Alt+Space");
        let parsed: IslandSettings = serde_json::from_str(r#"{"fn_enabled":false}"#).unwrap();
        assert!(!parsed.fn_enabled);
        assert_eq!(parsed.auto_close_s, 8); // missing fields take the defaults
    }

    #[test]
    fn every_offered_fallback_key_parses() {
        for key in FALLBACK_CHOICES {
            assert!(key.parse::<Shortcut>().is_ok(), "{key}");
        }
    }

    #[test]
    fn hit_rect_contains_only_the_pill() {
        let r = HitRect { x: 100.0, y: 40.0, width: 300.0, height: 60.0 };
        assert!(inside(&r, 100.0, 40.0));
        assert!(inside(&r, 250.0, 99.0));
        assert!(!inside(&r, 99.0, 50.0));
        assert!(!inside(&HitRect::default(), 0.0, 0.0));
    }
}
