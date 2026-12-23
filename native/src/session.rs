use std::cell::RefCell;
use std::sync::{Arc, LazyLock, OnceLock};
use std::time::Duration;

use ibex_agent::driver::{
    AsyncCallError, AsyncCallReply, AsyncCallRequest, AsyncReplySender, AsyncReturnPayload,
    ChannelAsyncHost,
};
use ibex_agent::json::JsonValue;
use ibex_agent::tools::TaskBudget;
use ibex_agent::worker::protocol::parse_init_tools;
use ibex_agent::{AgentSandboxConfig, AgentSession, AgentTurnReport, TurnGrantPolicy, TurnOptions};
use ibex_vm::InterruptHandle;

use crate::error;
use crate::events::{self, Event};

const MAX_JSON_BYTES: usize = 8 * 1024 * 1024;

#[repr(C)]
pub struct Limits {
    heap_bytes: u64,
    fuel: u64,
    timeout_ms: u64,
    result_bytes: u64,
    calls: u64,
    now_ms: i64,
    seed: u64,
}

thread_local! {
    static SESSION: RefCell<Option<AgentSession>> = const { RefCell::new(None) };
}

static INTERRUPT: LazyLock<InterruptHandle> = LazyLock::new(InterruptHandle::new);
static REPLIES: OnceLock<AsyncReplySender> = OnceLock::new();

fn parse(json: &str) -> Result<JsonValue, String> {
    JsonValue::parse_with_max_bytes(json, MAX_JSON_BYTES)
}

fn size(value: u64) -> Result<usize, String> {
    usize::try_from(value).map_err(|error| error.to_string())
}

fn open(tools: &str, limits: &Limits) -> Result<(), String> {
    let tools = parse(tools)?;
    let tools = tools.as_array().ok_or("tools must be an array")?;
    let names = tools
        .iter()
        .filter_map(|tool| tool.get("name")?.as_str().map(str::to_owned))
        .collect();
    let calls = u32::try_from(limits.calls).map_err(|error| error.to_string())?;
    let config = AgentSandboxConfig {
        max_heap_bytes: size(limits.heap_bytes)?,
        fuel_budget: limits.fuel,
        timeout: Some(Duration::from_millis(limits.timeout_ms)),
        initial_now_ms: limits.now_ms,
        seed: limits.seed,
        enable_virtual_timers: false,
        is_typescript: true,
        max_in_flight: size(limits.calls)?,
        grant_policy: TurnGrantPolicy::Only(names),
        max_inline_result_bytes: size(limits.result_bytes)?,
        hardened_va_cage: true,
        ..AgentSandboxConfig::default()
    };
    let budget = Arc::new(TaskBudget::new(limits.fuel, calls));
    let session = AgentSession::new(parse_init_tools(tools)?, config, budget)
        .map_err(|error| error.to_string())?;
    SESSION.with(|slot| *slot.borrow_mut() = Some(session));
    Ok(())
}

fn submit(request: AsyncCallRequest) {
    events::push(Event::Call {
        id: request.call_id,
        generation: request.run_generation,
        tool: request.tool_name,
        arguments: request.args.to_json_string(),
    });
}

fn run(code: &str, filename: &str, fuel: u64, timeout: Duration) -> Result<String, String> {
    SESSION.with(|slot| {
        let mut slot = slot.borrow_mut();
        let session = slot.as_mut().ok_or("no session is open")?;
        let mut host = ChannelAsyncHost::new(|request, _| submit(request))
            .with_cancel(|id, _| events::push(Event::Cancel { id }));
        REPLIES
            .set(host.reply_sender())
            .map_err(|_| "a session runs once")?;
        let report = session.eval_with_options(
            code,
            filename,
            TurnOptions {
                fuel_budget: Some(fuel),
                timeout: Some(Some(timeout)),
                interrupt: Some(INTERRUPT.clone()),
                async_host: Some(&mut host),
                ..TurnOptions::default()
            },
        );
        Ok(describe(report))
    })
}

fn describe(report: AgentTurnReport) -> String {
    let mut fields = vec![("ok", JsonValue::Bool(report.ok))];
    if let Some(result) = report.result_json {
        fields.push(("result", result));
    }
    if let Some(summary) = report.result_summary {
        fields.push(("resultSummary", JsonValue::String(summary)));
    }
    if let Some(error) = report.error {
        fields.push((
            "error",
            JsonValue::object([
                ("kind", JsonValue::String(error.kind)),
                ("message", JsonValue::String(error.message)),
            ]),
        ));
    }
    JsonValue::object(fields).to_json_string()
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_session_open(
    tools: *const u8,
    tools_len: usize,
    limits: &Limits,
) -> i32 {
    error::status(|| open(unsafe { error::text(tools, tools_len) }?, limits))
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_session_run(
    code: *const u8,
    code_len: usize,
    filename: *const u8,
    filename_len: usize,
    fuel: u64,
    timeout_ms: u64,
) -> i32 {
    let report = error::guard(|| {
        run(
            unsafe { error::text(code, code_len) }?,
            unsafe { error::text(filename, filename_len) }?,
            fuel,
            Duration::from_millis(timeout_ms),
        )
    });
    let status = if report.is_some() {
        error::OK
    } else {
        error::FAILED
    };
    events::push(Event::Finished {
        report: report.unwrap_or_default(),
    });
    status
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_session_reply(
    call_id: u64,
    generation: u64,
    ok: i32,
    body: *const u8,
    body_len: usize,
) -> i32 {
    error::status(|| {
        let body = unsafe { error::text(body, body_len) }?;
        let outcome = if ok == 0 {
            Err(AsyncCallError {
                message: body.to_owned(),
                cap_denied_reason: None,
            })
        } else {
            Ok(AsyncReturnPayload::Json(parse(body)?))
        };
        let replies = REPLIES.get().ok_or("no run is active")?;
        replies.send(AsyncCallReply {
            call_id,
            run_generation: generation,
            outcome,
            taint_bits: 0,
        });
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn sistem_session_interrupt() {
    INTERRUPT.request_abort();
    if let Some(replies) = REPLIES.get() {
        replies.wake();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn next() -> (u64, u64, u64, String, String) {
        let mut header = unsafe { std::mem::zeroed::<events::Header>() };
        events::sistem_event_wait(&mut header);
        let (kind, id, generation, tool, body) = header.lengths();
        let mut tool = vec![0; tool];
        let mut body = vec![0; body];
        unsafe {
            events::sistem_event_take(tool.as_mut_ptr(), tool.len(), body.as_mut_ptr(), body.len());
        }
        (
            kind,
            id,
            generation,
            String::from_utf8(tool).unwrap(),
            String::from_utf8(body).unwrap(),
        )
    }

    #[test]
    fn answers_calls_and_reports_the_result() {
        let tools = r#"[{"name":"a.b","description":"d","inputSchema":{"type":"object"}}]"#;
        let limits = Limits {
            heap_bytes: 64 << 20,
            fuel: 1_000_000,
            timeout_ms: 5000,
            result_bytes: 1 << 20,
            calls: 4,
            now_ms: 0,
            seed: 1,
        };
        let runner = std::thread::spawn(move || {
            open(tools, &limits).unwrap();
            let code = "const all = await Promise.allSettled([1, 2].map((n) => tools.a.b({ n })));
                return all.map((r) => r.value ?? r.reason.message)";
            let name = "x.ts";
            unsafe {
                sistem_session_run(
                    code.as_ptr(),
                    code.len(),
                    name.as_ptr(),
                    name.len(),
                    1_000_000,
                    5000,
                )
            }
        });
        for (n, ok, body) in [(1, 1, r#"{"x":1}"#), (2, 0, "bad")] {
            let (kind, id, generation, tool, arguments) = next();
            assert_eq!((kind, tool.as_str()), (1, "a.b"));
            assert_eq!(arguments, format!(r#"{{"n":{n}}}"#));
            let status =
                unsafe { sistem_session_reply(id, generation, ok, body.as_ptr(), body.len()) };
            assert_eq!(status, error::OK);
        }
        let (kind, _, _, _, report) = next();
        assert_eq!(kind, 3);
        assert!(
            report.contains(r#""ok":true,"result":[{"x":1},"bad"]"#),
            "{report}"
        );
        assert_eq!(runner.join().unwrap(), error::OK);
    }
}
