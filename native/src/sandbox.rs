use ibex_agent::os_sandbox::{
    OsSandboxMode, apply_stage1_single_threaded, apply_stage3_post_threads, run_sandbox_selftest,
};

use crate::error;

#[unsafe(no_mangle)]
pub extern "C" fn sistem_sandbox_harden() -> i32 {
    error::status(|| apply_stage1_single_threaded(OsSandboxMode::Strict))
}

#[unsafe(no_mangle)]
pub extern "C" fn sistem_sandbox_lock() -> i32 {
    error::status(|| apply_stage3_post_threads(OsSandboxMode::Strict).map(drop))
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_sandbox_selftest(out: *mut u8, cap: usize) -> i64 {
    error::guard(|| run_sandbox_selftest(OsSandboxMode::Strict)).map_or(-1, |level| {
        let len = unsafe { error::copy_out(level.as_str().as_bytes(), out, cap) };
        i64::try_from(len).unwrap_or(i64::MAX)
    })
}
