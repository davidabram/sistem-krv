use std::any::Any;
use std::cell::RefCell;
use std::panic::{AssertUnwindSafe, catch_unwind};

pub(crate) const OK: i32 = 0;
pub(crate) const FAILED: i32 = 1;

thread_local! {
    static LAST: RefCell<String> = const { RefCell::new(String::new()) };
}

pub(crate) fn set(message: impl Into<String>) {
    let message = message.into();
    LAST.with(|last| *last.borrow_mut() = message);
}

fn panic_text(panic: &(dyn Any + Send)) -> &str {
    panic
        .downcast_ref::<&str>()
        .copied()
        .or_else(|| panic.downcast_ref::<String>().map(String::as_str))
        .unwrap_or("unknown panic")
}

pub(crate) fn guard<T>(body: impl FnOnce() -> Result<T, String>) -> Option<T> {
    match catch_unwind(AssertUnwindSafe(body)) {
        Ok(Ok(value)) => Some(value),
        Ok(Err(message)) => {
            set(message);
            None
        }
        Err(panic) => {
            set(format!("native code panicked: {}", panic_text(&*panic)));
            None
        }
    }
}

pub(crate) fn status(body: impl FnOnce() -> Result<(), String>) -> i32 {
    guard(body).map_or(FAILED, |()| OK)
}

pub(crate) unsafe fn bytes<'a>(data: *const u8, len: usize) -> &'a [u8] {
    if len == 0 {
        &[]
    } else {
        unsafe { std::slice::from_raw_parts(data, len) }
    }
}

pub(crate) unsafe fn text<'a>(data: *const u8, len: usize) -> Result<&'a str, String> {
    std::str::from_utf8(unsafe { bytes(data, len) }).map_err(|error| error.to_string())
}

pub(crate) unsafe fn copy_out(source: &[u8], out: *mut u8, cap: usize) -> usize {
    let len = source.len().min(cap);
    if len > 0 {
        unsafe { std::ptr::copy_nonoverlapping(source.as_ptr(), out, len) };
    }
    source.len()
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_last_error(out: *mut u8, cap: usize) -> usize {
    LAST.with(|last| unsafe { copy_out(last.borrow().as_bytes(), out, cap) })
}
