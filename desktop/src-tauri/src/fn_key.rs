//! Watches the Fn (Globe) key on macOS for the voice pill (see island.rs).
//!
//! The global-shortcut plugin cannot bind Fn: it is a modifier without its own hot key. A listen-only
//! `CGEventTap` on `kCGEventFlagsChanged` sees the `kCGEventFlagMaskSecondaryFn` bit (0x800000, the same
//! bit as `NSEventModifierFlagFunction`) go up and down. The tap also sees key-downs, but only to answer two
//! questions: was another key pressed while Fn is held (Fn+arrow, Fn+F-key: not meant for Jarvis), and was it
//! Escape (closes the pill). Key codes are never stored or logged.
//!
//! Needs the "Input Monitoring" permission (Datenschutz & Sicherheit > Eingabenüberwachung). Without it
//! `CGEventTapCreate` returns NULL; the watcher thread keeps retrying, so a permission granted later works
//! without restarting the app (on some macOS versions only after a restart – the settings say so).
//!
//! Raw FFI on purpose: five CoreGraphics and six CoreFoundation calls, no extra crate.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TapSignal {
    FnDown,
    FnUp,
    /// another key went down while Fn is held
    Chord,
    Escape,
}

#[cfg(target_os = "macos")]
mod imp {
    #![allow(non_upper_case_globals)]

    use super::TapSignal;
    use std::ffi::c_void;
    use std::sync::atomic::{AtomicBool, AtomicPtr, Ordering};
    use std::sync::OnceLock;
    use std::time::Duration;

    type CFMachPortRef = *mut c_void;
    type CFRunLoopSourceRef = *mut c_void;
    type CFRunLoopRef = *mut c_void;
    type CFStringRef = *const c_void;
    type CGEventRef = *mut c_void;
    type CGEventTapProxy = *mut c_void;
    type TapCallback = extern "C" fn(CGEventTapProxy, u32, CGEventRef, *mut c_void) -> CGEventRef;

    const kCGSessionEventTap: u32 = 1;
    const kCGHeadInsertEventTap: u32 = 0;
    const kCGEventTapOptionListenOnly: u32 = 1;
    const kCGEventKeyDown: u32 = 10;
    const kCGEventFlagsChanged: u32 = 12;
    const kCGEventTapDisabledByTimeout: u32 = 0xFFFF_FFFE;
    const kCGEventTapDisabledByUserInput: u32 = 0xFFFF_FFFF;
    /// `kCGEventFlagMaskSecondaryFn` == `NSEventModifierFlagFunction`
    pub const FN_FLAG: u64 = 0x0080_0000;
    const kCGKeyboardEventKeycode: u32 = 9;
    const KEYCODE_ESCAPE: i64 = 53;

    #[link(name = "CoreGraphics", kind = "framework")]
    extern "C" {
        fn CGEventTapCreate(
            tap: u32,
            place: u32,
            options: u32,
            events_of_interest: u64,
            callback: TapCallback,
            user_info: *mut c_void,
        ) -> CFMachPortRef;
        fn CGEventTapEnable(tap: CFMachPortRef, enable: bool);
        fn CGEventGetFlags(event: CGEventRef) -> u64;
        fn CGEventGetIntegerValueField(event: CGEventRef, field: u32) -> i64;
        fn CGPreflightListenEventAccess() -> bool;
        fn CGRequestListenEventAccess() -> bool;
    }

    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        static kCFRunLoopCommonModes: CFStringRef;
        fn CFMachPortCreateRunLoopSource(alloc: *const c_void, port: CFMachPortRef, order: isize) -> CFRunLoopSourceRef;
        fn CFRunLoopGetCurrent() -> CFRunLoopRef;
        fn CFRunLoopAddSource(rl: CFRunLoopRef, source: CFRunLoopSourceRef, mode: CFStringRef);
        fn CFRunLoopRun();
    }

    static SINK: OnceLock<Box<dyn Fn(TapSignal) + Send + Sync>> = OnceLock::new();
    static TAP: AtomicPtr<c_void> = AtomicPtr::new(std::ptr::null_mut());
    static FN_DOWN: AtomicBool = AtomicBool::new(false);
    static STARTED: AtomicBool = AtomicBool::new(false);
    static RUNNING: AtomicBool = AtomicBool::new(false);

    pub fn has_permission() -> bool {
        unsafe { CGPreflightListenEventAccess() }
    }

    /// Shows the system prompt (once per app identity; afterwards macOS only lists the app in the settings).
    pub fn request_permission() -> bool {
        unsafe { CGRequestListenEventAccess() }
    }

    pub fn running() -> bool {
        RUNNING.load(Ordering::SeqCst)
    }

    /// The pure part of the callback: which signal (if any) one event means, given whether Fn was down.
    pub fn classify(event_type: u32, flags: u64, keycode: i64, fn_was_down: bool) -> (Option<TapSignal>, bool) {
        match event_type {
            kCGEventFlagsChanged => {
                let down = flags & FN_FLAG != 0;
                let signal = match (fn_was_down, down) {
                    (false, true) => Some(TapSignal::FnDown),
                    (true, false) => Some(TapSignal::FnUp),
                    _ => None,
                };
                (signal, down)
            }
            kCGEventKeyDown if keycode == KEYCODE_ESCAPE => (Some(TapSignal::Escape), fn_was_down),
            kCGEventKeyDown if fn_was_down => (Some(TapSignal::Chord), fn_was_down),
            _ => (None, fn_was_down),
        }
    }

    extern "C" fn callback(_proxy: CGEventTapProxy, event_type: u32, event: CGEventRef, _info: *mut c_void) -> CGEventRef {
        if event_type == kCGEventTapDisabledByTimeout || event_type == kCGEventTapDisabledByUserInput {
            // macOS switches a slow tap off; switch it back on (listen-only, nothing is blocked meanwhile)
            let tap = TAP.load(Ordering::SeqCst);
            if !tap.is_null() {
                unsafe { CGEventTapEnable(tap, true) };
            }
            return event;
        }
        let (flags, keycode) = unsafe {
            (
                CGEventGetFlags(event),
                if event_type == kCGEventKeyDown { CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode) } else { -1 },
            )
        };
        let (signal, down) = classify(event_type, flags, keycode, FN_DOWN.load(Ordering::SeqCst));
        FN_DOWN.store(down, Ordering::SeqCst);
        if let (Some(s), Some(sink)) = (signal, SINK.get()) {
            sink(s);
        }
        event // listen-only: the event always goes on unchanged
    }

    /// Starts the watcher thread once. It retries every 2 s until the permission is there.
    pub fn start(sink: Box<dyn Fn(TapSignal) + Send + Sync>) {
        if STARTED.swap(true, Ordering::SeqCst) {
            return;
        }
        let _ = SINK.set(sink);
        std::thread::Builder::new()
            .name("jarvis-fn-key".into())
            .spawn(|| {
                let mask: u64 = (1 << kCGEventFlagsChanged) | (1 << kCGEventKeyDown);
                let mut logged = false;
                loop {
                    let tap = unsafe {
                        CGEventTapCreate(
                            kCGSessionEventTap,
                            kCGHeadInsertEventTap,
                            kCGEventTapOptionListenOnly,
                            mask,
                            callback,
                            std::ptr::null_mut(),
                        )
                    };
                    if tap.is_null() {
                        if !logged {
                            eprintln!("[jarvis-desktop] Fn key: no input monitoring permission yet, retrying");
                            logged = true;
                        }
                        std::thread::sleep(Duration::from_secs(2));
                        continue;
                    }
                    TAP.store(tap, Ordering::SeqCst);
                    unsafe {
                        let source = CFMachPortCreateRunLoopSource(std::ptr::null(), tap, 0);
                        CFRunLoopAddSource(CFRunLoopGetCurrent(), source, kCFRunLoopCommonModes);
                        CGEventTapEnable(tap, true);
                    }
                    RUNNING.store(true, Ordering::SeqCst);
                    println!("[jarvis-desktop] Fn key watcher running");
                    unsafe { CFRunLoopRun() }; // returns only if the run loop is stopped
                    RUNNING.store(false, Ordering::SeqCst);
                    TAP.store(std::ptr::null_mut(), Ordering::SeqCst);
                    std::thread::sleep(Duration::from_secs(2));
                }
            })
            .ok();
    }
}

#[cfg(not(target_os = "macos"))]
mod imp {
    use super::TapSignal;

    pub fn has_permission() -> bool {
        false
    }
    pub fn request_permission() -> bool {
        false
    }
    pub fn running() -> bool {
        false
    }
    pub fn start(_sink: Box<dyn Fn(TapSignal) + Send + Sync>) {}
}

pub use imp::{has_permission, request_permission, running, start};

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::imp::{classify, FN_FLAG};
    use super::TapSignal;

    #[test]
    fn fn_flag_transitions_become_down_and_up() {
        assert_eq!(classify(12, FN_FLAG, -1, false), (Some(TapSignal::FnDown), true));
        assert_eq!(classify(12, FN_FLAG, -1, true), (None, true)); // another modifier changed, Fn still held
        assert_eq!(classify(12, 0, -1, true), (Some(TapSignal::FnUp), false));
        assert_eq!(classify(12, 0x0002_0000, -1, false), (None, false)); // Shift alone
    }

    #[test]
    fn keys_while_fn_is_held_are_chords_escape_always_counts() {
        assert_eq!(classify(10, FN_FLAG, 123, true), (Some(TapSignal::Chord), true));
        assert_eq!(classify(10, 0, 0, false), (None, false));
        assert_eq!(classify(10, 0, 53, false), (Some(TapSignal::Escape), false));
    }
}
