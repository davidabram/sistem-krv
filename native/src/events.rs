use std::collections::VecDeque;
use std::sync::{Condvar, Mutex, MutexGuard, PoisonError};

use crate::error;

pub(crate) enum Event {
    Call {
        id: u64,
        generation: u64,
        tool: String,
        arguments: String,
    },
    Cancel {
        id: u64,
    },
    Finished {
        report: String,
    },
}

#[repr(C)]
pub struct Header {
    kind: u64,
    call_id: u64,
    generation: u64,
    tool_len: u64,
    body_len: u64,
}

#[cfg(test)]
impl Header {
    pub(crate) fn lengths(&self) -> (u64, u64, u64, usize, usize) {
        let size = |value| usize::try_from(value).unwrap();
        (
            self.kind,
            self.call_id,
            self.generation,
            size(self.tool_len),
            size(self.body_len),
        )
    }
}

static QUEUE: Mutex<VecDeque<Event>> = Mutex::new(VecDeque::new());
static ARRIVED: Condvar = Condvar::new();

fn queue() -> MutexGuard<'static, VecDeque<Event>> {
    QUEUE.lock().unwrap_or_else(PoisonError::into_inner)
}

pub(crate) fn push(event: Event) {
    queue().push_back(event);
    ARRIVED.notify_all();
}

fn parts(event: &Event) -> (u64, u64, u64, &str, &str) {
    match event {
        Event::Call {
            id,
            generation,
            tool,
            arguments,
        } => (1, *id, *generation, tool, arguments),
        Event::Cancel { id } => (2, *id, 0, "", ""),
        Event::Finished { report } => (3, 0, 0, "", report),
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn sistem_event_wait(header: &mut Header) {
    let mut queue = queue();
    loop {
        if let Some(event) = queue.front() {
            let (kind, call_id, generation, tool, body) = parts(event);
            *header = Header {
                kind,
                call_id,
                generation,
                tool_len: tool.len() as u64,
                body_len: body.len() as u64,
            };
            return;
        }
        queue = ARRIVED.wait(queue).unwrap_or_else(PoisonError::into_inner);
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_event_take(
    tool_out: *mut u8,
    tool_cap: usize,
    body_out: *mut u8,
    body_cap: usize,
) {
    if let Some(event) = queue().pop_front() {
        let (_, _, _, tool, body) = parts(&event);
        unsafe {
            error::copy_out(tool.as_bytes(), tool_out, tool_cap);
            error::copy_out(body.as_bytes(), body_out, body_cap);
        }
    }
}
