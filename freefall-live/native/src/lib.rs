//! Narrow Windows input backend. No text log, clipboard, arbitrary keystrokes or shell.
use std::{
    mem::size_of,
    ptr::null_mut,
    sync::atomic::{AtomicBool, AtomicU32, Ordering::SeqCst},
    thread,
    time::Duration,
};
use windows_sys::Win32::{
    Foundation::*,
    System::{LibraryLoader::GetModuleHandleW, Threading::GetCurrentThreadId},
    UI::{Input::KeyboardAndMouse::*, WindowsAndMessaging::*},
};
const TAG: usize = 0x05C7D1FE;
static EPOCH: AtomicU32 = AtomicU32::new(1);
static HOT: AtomicU32 = AtomicU32::new(0);
static ESC: AtomicU32 = AtomicU32::new(0);
static CTRL_DOWN: AtomicU32 = AtomicU32::new(0);
static TID: AtomicU32 = AtomicU32::new(0);
static READY: AtomicBool = AtomicBool::new(false);

#[no_mangle]
pub extern "C" fn cancel() {
    EPOCH.fetch_add(1, SeqCst);
}
#[no_mangle]
pub extern "C" fn epoch() -> u32 {
    EPOCH.load(SeqCst)
}
#[no_mangle]
pub extern "C" fn hotkeys() -> u32 {
    HOT.swap(0, SeqCst)
}
#[no_mangle]
pub extern "C" fn ready() -> bool {
    READY.load(SeqCst)
}

unsafe extern "system" fn key_hook(code: i32, w: usize, l: isize) -> isize {
    if code >= 0 {
        let k = &*(l as *const KBDLLHOOKSTRUCT);
        if k.dwExtraInfo != TAG {
            let b = match k.vkCode {
                119 => 1,
                27 => 2,
                _ => 0,
            };
            if matches!(w as u32, WM_KEYDOWN | WM_SYSKEYDOWN) {
                cancel();
                if b != 0 && CTRL_DOWN.fetch_or(b, SeqCst) & b == 0 {
                    if b == 1 {
                        HOT.fetch_or(1, SeqCst);
                    } else {
                        let last = ESC.swap(k.time, SeqCst);
                        if last != 0 && k.time.wrapping_sub(last) <= 950 {
                            HOT.fetch_or(2, SeqCst);
                            ESC.store(0, SeqCst);
                        }
                    }
                }
            } else if matches!(w as u32, WM_KEYUP | WM_SYSKEYUP) {
                CTRL_DOWN.fetch_and(!b, SeqCst);
            }
        }
    }
    CallNextHookEx(null_mut(), code, w, l)
}
unsafe extern "system" fn mouse_hook(code: i32, w: usize, l: isize) -> isize {
    if code >= 0
        && matches!(
            w as u32,
            WM_LBUTTONDOWN
                | WM_RBUTTONDOWN
                | WM_MBUTTONDOWN
                | WM_MOUSEWHEEL
                | WM_XBUTTONDOWN
                | WM_MOUSEHWHEEL
        )
        && (*(l as *const MSLLHOOKSTRUCT)).dwExtraInfo != TAG
    {
        cancel();
    }
    CallNextHookEx(null_mut(), code, w, l)
}
#[no_mangle]
pub extern "C" fn monitor() -> bool {
    unsafe {
        let mut msg = MSG::default();
        PeekMessageW(&mut msg, null_mut(), 0, 0, PM_NOREMOVE);
        if TID
            .compare_exchange(0, GetCurrentThreadId(), SeqCst, SeqCst)
            .is_err()
        {
            return false;
        }
        let m = GetModuleHandleW(null_mut());
        let k = SetWindowsHookExW(WH_KEYBOARD_LL, Some(key_hook), m, 0);
        let p = SetWindowsHookExW(WH_MOUSE_LL, Some(mouse_hook), m, 0);
        let ok = !k.is_null() && !p.is_null();
        READY.store(ok, SeqCst);
        if ok {
            while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        READY.store(false, SeqCst);
        cancel();
        if !k.is_null() {
            UnhookWindowsHookEx(k);
        }
        if !p.is_null() {
            UnhookWindowsHookEx(p);
        }
        TID.store(0, SeqCst);
        ok
    }
}
#[no_mangle]
pub extern "C" fn stop_monitor() {
    cancel();
    let id = TID.load(SeqCst);
    if id != 0 {
        unsafe {
            PostThreadMessageW(id, WM_QUIT, 0, 0);
        }
    }
}

fn guard(hwnd: usize, pid: u32, token: u32) -> bool {
    unsafe {
        let mut current = 0;
        let win = GetForegroundWindow();
        if !ready() || hwnd == 0 || win as usize != hwnd || pid == 0 || epoch() != token {
            return false;
        }
        GetWindowThreadProcessId(win, &mut current);
        current == pid
            && ![1, 2, 4, 16, 17, 18, 91, 92]
                .into_iter()
                .any(|k| GetAsyncKeyState(k) < 0)
    }
}
fn key(vk: u16, scan: u16, flags: u32) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: vk,
                wScan: scan,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: TAG,
            },
        },
    }
}
fn mouse(flags: u32, wheel: i32) -> INPUT {
    INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dwFlags: flags,
                mouseData: wheel as u32,
                dwExtraInfo: TAG,
                ..Default::default()
            },
        },
    }
}
fn post(items: &[INPUT]) -> bool {
    unsafe {
        SendInput(
            items.len() as u32,
            items.as_ptr(),
            size_of::<INPUT>() as i32,
        ) == items.len() as u32
    }
}
const COMBOS: &[&[u16]] = &[
    &[17, 84],
    &[17, 9],
    &[17, 16, 9],
    &[17, 70],
    &[17, 82],
    &[18, 37],
    &[18, 39],
    &[17, 90],
    &[17, 187],
    &[17, 189],
    &[18, 9],
    &[17, 67],
    &[17, 65],
];
#[no_mangle]
pub extern "C" fn shortcut(hwnd: usize, pid: u32, token: u32, index: u32) -> bool {
    let Some(keys) = COMBOS.get(index as usize) else {
        return false;
    };
    let mut events = Vec::with_capacity(keys.len() * 2);
    for &k in keys.iter() {
        events.push(key(k, 0, if k == 37 || k == 39 { 1 } else { 0 }));
    }
    for &k in keys.iter().rev() {
        events.push(key(k, 0, if k == 37 || k == 39 { 3 } else { 2 }));
    }
    if !guard(hwnd, pid, token) {
        return false;
    }
    if !post(&events) {
        post(&events[keys.len()..]);
        return false;
    }
    true
}
/// # Safety
/// The caller passes a valid UTF-16 slice, owned until this call returns.
#[no_mangle]
pub unsafe extern "C" fn dictate(
    hwnd: usize,
    pid: u32,
    token: u32,
    data: *const u16,
    n: usize,
) -> bool {
    if data.is_null() || n == 0 || n > 480 {
        return false;
    }
    let Ok(text) = String::from_utf16(std::slice::from_raw_parts(data, n)) else {
        return false;
    };
    if text.chars().any(|c| c.is_control()) {
        return false;
    }
    for c in text.chars() {
        let mut events = Vec::with_capacity(4);
        for &u in c.encode_utf16(&mut [0; 2]).iter() {
            events.push(key(0, u, KEYEVENTF_UNICODE));
            events.push(key(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP));
        }
        if !guard(hwnd, pid, token) || !post(&events) {
            return false;
        }
        thread::sleep(Duration::from_millis(15));
    }
    true
}
fn over(hwnd: usize, x: i32, y: i32) -> bool {
    unsafe {
        let win = WindowFromPoint(POINT { x, y });
        !win.is_null() && GetAncestor(win, GA_ROOT) as usize == hwnd
    }
}
#[no_mangle]
pub extern "C" fn pointer(
    hwnd: usize,
    pid: u32,
    token: u32,
    x: i32,
    y: i32,
    action: i32,
    steps: i32,
) -> bool {
    if !(0..=3).contains(&action)
        || !(-10..=10).contains(&steps)
        || !guard(hwnd, pid, token)
        || !over(hwnd, x, y)
    {
        return false;
    }
    let mut position = POINT::default();
    if unsafe { GetCursorPos(&mut position) } == 0 {
        return false;
    }
    if (x, y) != (position.x, position.y) {
        let left = unsafe { GetSystemMetrics(SM_XVIRTUALSCREEN) };
        let top = unsafe { GetSystemMetrics(SM_YVIRTUALSCREEN) };
        let width = unsafe { GetSystemMetrics(SM_CXVIRTUALSCREEN) };
        let height = unsafe { GetSystemMetrics(SM_CYVIRTUALSCREEN) };
        if width <= 1 || height <= 1 {
            return false;
        }
        let mut e = mouse(
            MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            0,
        );
        e.Anonymous.mi.dx = (((x - left) as f64 + 0.5) * 65536.0 / width as f64) as i32;
        e.Anonymous.mi.dy = (((y - top) as f64 + 0.5) * 65536.0 / height as f64) as i32;
        if !post(&[e]) {
            return false;
        }
        thread::sleep(Duration::from_millis(24));
    }
    let count = match action {
        0 => steps.abs(),
        3 => 2,
        _ => 1,
    };
    for i in 0..count {
        if i > 0 {
            thread::sleep(Duration::from_millis(if action == 0 { 26 } else { 65 }));
        }
        if !guard(hwnd, pid, token)
            || unsafe { GetCursorPos(&mut position) } == 0
            || position.x != x
            || position.y != y
            || !over(hwnd, x, y)
        {
            return false;
        }
        if action == 0 {
            if !post(&[mouse(MOUSEEVENTF_WHEEL, -120 * steps.signum())]) {
                return false;
            }
        } else {
            let (down, up) = if action == 2 {
                (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
            } else {
                (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
            };
            if !post(&[mouse(down, 0), mouse(up, 0)]) {
                post(&[mouse(up, 0)]);
                return false;
            }
        }
    }
    count > 0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cancellation_invalidates_prior_ticket() {
        let t = epoch();
        cancel();
        assert_ne!(epoch(), t);
    }
    #[test]
    fn no_unbound_input() {
        assert!(!shortcut(0, 0, epoch(), 0));
        assert!(!pointer(0, 0, epoch(), 0, 0, 1, 0));
    }
    #[test]
    fn no_arbitrary_keys() {
        assert!(!shortcut(1, 1, epoch(), 400));
        assert!(COMBOS.iter().all(|c| !c.contains(&13) && !c.contains(&46)));
    }
}
