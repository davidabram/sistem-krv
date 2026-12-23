# sistem-krv: implementation plan

Status: **implemented.** Decisions D1–D5 were settled as recommended. One design change: the Decisions client does not use Blood's `http.Tls` service; it opens its own connection and passes bytes through the rustls adapter. The README describes the result.

sistem-krv ports sistem-jedan's `ibex` branch (PR #7) to Blood, with the same functionality, limits, isolation and observable behaviour. Ibex stays as the JavaScript/TypeScript engine.

## 1. Pinned sources

| What | Revision |
|---|---|
| Reference: sistem-jedan PR #7 | `148ecc1f5dfb6823c74e459954c7ad4628703704` |
| Ibex (same as the reference) | `268e3c896c5f43aaaef7de769fb6caf51cadbe67` |
| Blood (proposed, see D4) | `davidabram/blood` `feat/nix-flake`, `90ea075003bdb5ffe64d61f34be7df226a0d3a36` |
| Rust, for the adapter | 1.100.0 (same as the reference) |

The Blood compiler and Blood's own packages must come from the same commit. The installed compiler is 705 commits past the `v0.0.19` tag, but `source: .Blood` locks packages to that tag, and the tag's `http` package does not compile with this compiler.

## 2. Decisions

All five were settled as *Recommended*.

**D1. TLS for the Decisions API.** The connection carries the API key.
- *Recommended: rustls, for TLS only.* Rust handles the TLS state and certificate checks and does no I/O. Sockets, HTTP, limits and cancellation stay in Blood, behind Blood's existing `http.Tls` service.
- *Alternative: Blood's own TLS.* It worked in my test, and needs no extra Rust. But its authors mark it "EARLY PRE-ALPHA and UNAUDITED. Do not use in production". It supports TLS 1.3 only and ignores `SSL_CERT_FILE`, which the reference honours.

**D2. Error text that comes from Rust libraries** (serde, toml, reqwest). Scripts can see some of it through `e.message`.
- *Recommended:* match every message written by sistem-jedan or Ibex exactly. For library messages, match the wording but not the `at line N column M` suffix. Config errors keep their line number.
- *Alternative:* match everything byte for byte, which means reproducing serde's position tracking.

**D3. Names.**
- *Recommended:* use `sistem-krv` for the binary, usage text, error prefix, MCP server name and config directory. The config format is unchanged.
- *Alternative:* keep reading `sistem-jedan/config.toml`, so it can be swapped in without moving the file.

**D4. Blood source.**
- *Recommended:* the fork commit above. It already builds with Nix and is what I tested. Upstream moves very fast (705 commits in about 12 hours), so updates should be deliberate.
- *Alternative:* an upstream commit plus our own Nix packaging.

**D5. Platforms.** The reference flake lists x86_64-linux, aarch64-linux and aarch64-darwin. I can only test x86_64-linux here, and the fork's flake has no aarch64-linux output, although Blood itself supports it.
- *Recommended:* complete x86_64-linux first, and list each other platform only after the full suite passes on it.

## 3. What has been tested

These were throwaway probes on x86_64-linux, outside this repository.

| Question | Result |
|---|---|
| Can Blood link Rust through a C ABI? | **Yes.** A static library over the pinned Ibex linked and ran. |
| Can a Blood worker run under Ibex's strict sandbox? | **Yes.** Seccomp filter and no-new-privileges were active on the running worker. |
| Do async tool calls work across FFI? | **Yes.** Three concurrent calls, answered in reverse order, returned correctly. No Rust-to-Blood callbacks are needed. |
| Can Blood spawn, talk to, kill and reap workers? | **Yes.** 200 workers, 4 at a time: 160 completed, 40 killed mid-loop. No zombies, survivors or leaked descriptors. |
| Do Ibex's limits hold through FFI? | **Yes** for fuel (1e9), heap (64 MiB), deep recursion and a session timeout. |
| Can Blood make the HTTPS request? | **Yes**, using Blood's TLS: bearer POST, redirect not followed, unknown CA rejected, in-flight request cancelled in 101 ms. |

Not tested: the reference's full worker configuration through FFI, abort when stdin closes, the self-test through FFI, a rustls-backed `http.Tls`, long runs, and any platform other than x86_64-linux.

### Reference behaviour that is easy to miss

Observed by running the reference binary:

- It supports **two MCP modes**: the `initialize` handshake (2024-11-05 to 2025-11-25) and the handshake-free 2026-07-28 protocol (`server/discover`, per-request `_meta`, and `resultType`, `ttlMs` and `cacheScope` in results).
- When stdin closes, running executions **finish and send their answers** before exit.
- A cancelled request gets no response, and its worker is gone before the slot is reused.
- A fifth concurrent execution fails at once with `all 4 execution slots are busy`.
- It honours `HTTPS_PROXY`, `https_proxy` and `ALL_PROXY`, as well as `SSL_CERT_FILE`.
- Object keys are sorted, and numbers use serde's format (`1e+21`, `1e-7`, `1.0` becomes `1`).
- Malformed first input is ignored; some later invalid messages get error `-32600` with no `id`.

## 4. Design

```
MCP client ──stdio── sistem-krv ──pipes── sistem-krv --worker
                      │  blood-mcp          │  blood-ibex worker (Blood)
                      │  blood-ibex         │  C ABI
                      │  supervisor         │  Ibex session (Rust)
                      └─ HTTPS ── Decisions API
```

One Blood workspace, one binary, one Rust static library.

```
flake.nix  flake.lock  workspace.blood
blood-mcp/     MCP types, both protocol modes, stdio server
blood-ibex/    worker, supervisor, worker protocol, FFI declarations
sistem-krv/    main, config, decisions, execute tool
native/        Rust adapter (Cargo.toml, Cargo.lock, src/)
tests/         differential suite and mock API
pkg/           Blood's packages, staged by Nix, git-ignored
```

- **blood-mcp** knows nothing about Ibex. It takes a tool definition and a handler, and passes the handler a cancellation token.
- **blood-ibex** knows nothing about MCP or the Decisions API. It takes limits, tool definitions and a tool handler.
- **sistem-krv** joins them and holds everything specific to this application.

### Worker

The order is fixed by Ibex's sandbox:

1. Harden while single-threaded (close descriptors, clear the environment).
2. Start one stdin reader and one stdout writer, and wait until both run.
3. Lock down (no new descriptors, seccomp).
4. Create the Ibex session and handle one run.
5. Exit. If stdin closes at any point, interrupt the session.

After step 3 the worker uses only blocking reads and writes. Threads, new descriptors and `io_uring` are unavailable.

### Supervisor

One task per execution owns the slot, the worker and its decision requests. It handles worker output, finished decisions, cancellation and one overall deadline. Cleanup always runs in this order: cancel and join decisions, kill the worker, reap it, free the slot.

The parent treats the worker as untrusted. It checks frame size (8 MiB), run ID, tool name, call count (32) and duplicate call IDs. The API key never reaches the worker, whose environment is empty.

## 5. Language split

**Pure Blood:** MCP server, config, Decisions validation, HTTP, proxy tunnelling, worker protocol, worker loop, supervisor, limits and CLI.

**Rust, and why:**

| Part | Why it is needed |
|---|---|
| Ibex adapter | `AgentSession` and the sandbox functions are Rust APIs. Ibex's existing C interfaces (`ibex-seam`, `ibex-native-abi`) do not expose them. |
| rustls adapter (only if D1 is accepted) | Blood's TLS is unaudited and lacks TLS 1.2. |

The Ibex adapter covers: harden, lock down, self-test, create session, run, next event, reply, interrupt and free. It passes bytes and JSON text, never calls into Blood, and catches Rust panics at the boundary. It must not call `run_worker`.

**Uncertain:**

| Question | Settled by |
|---|---|
| Can Blood's `IoChild` write to a worker that stops reading without blocking past the deadline? If not, use a small Blood wrapper over `std.sys.ProcSys`. | T5 |
| Is a Blood runtime thread that keeps trying `openat` after lockdown harmless on long runs? | T4 |
| Does Blood's JSON code match serde on number format, duplicate keys and nesting limits? | T7 |
| Can rustls sit behind `http.Tls` without I/O in Rust? The interface looks suitable. | T9 |
| Which rmcp edge cases matter in the 2026-07-28 mode? | T11 |

## 6. Tasks

Commands marked † are created by the task that first uses them.

### Foundation

**T1. Repository and Nix flake.** Depends on: D4.
Pin all inputs. Build the static library, stage it and Blood's packages into the workspace, and build a program that calls one Rust function.
- Accept: builds offline in the Nix sandbox; `nix develop` provides Blood, Rust and the test tools; nothing is taken from the user's PATH.
- Check: `nix build`, `nix flake check`, `nix develop -c blood check`

**T2. Differential harness.** Depends on: T1.
A Python (standard library) runner and a deterministic HTTPS mock. It takes two binaries, sends the same input and compares output, exit code and leftover processes. The allowed differences are one short explicit list (D2, D3).
- Accept: reference against reference passes; a deliberately altered response fails.
- Check: `nix run .#diff -- reference reference` †

### blood-ibex

**T3. Ibex adapter.** Depends on: T1.
- Accept: Blood tests cover a TypeScript result, a tool call, a tool error, interruption, a panic and an oversized event. The self-test runs through FFI. No call to `run_worker`.
- Check: `nix develop -c cargo test --manifest-path native/Cargo.toml`, `nix develop -c blood test blood-ibex`

**T4. Worker.** Depends on: T3.
- Accept: the reference's *parent-side* messages work against it unchanged. Every `WorkerConfig` value matches. A running worker shows seccomp on, no-new-privileges, an open-file limit of 0 and an empty environment. It exits when its parent is killed. A 10-minute run shows no growth or crash.
- Check: `nix run .#diff -- worker` †

**T5. Supervisor.** Depends on: T4.
- Accept: correct results for success, crash, malformed frame, oversized frame, duplicate call ID, wrong run ID, too many calls, a worker that stops reading, deadline and cancellation. After 1,000 mixed runs: no zombies, workers or extra descriptors.
- Check: `nix develop -c blood test blood-ibex`, `nix run .#diff -- lifecycle` †

### sistem-krv

**T6. Config and CLI.** Depends on: T1, D3.
- Accept: same defaults, lookup order, validation, messages and exit codes as the reference, including unknown keys, a missing file and a missing `HOME`.
- Check: `nix run .#diff -- config` †

**T7. Decisions types and validation.** Depends on: T1, D2.
All question types (`noul`, `choice`, `score`), all answer types (plus `refusal`), unknown-field rejection, size limits and output formatting.
- Accept: the same accepted and rejected inputs, messages and serialized output as the reference.
- Check: `nix develop -c blood test sistem-krv`

**T8. Decisions HTTP client.** Depends on: T7.
Bearer POST, no redirects, 1 MiB response limit, 8 concurrent requests, timeout, cancellation, IPv6, and HTTP proxies with `NO_PROXY`. Built against `http.Tls`, so T9 can swap TLS.
- Accept: matching results for each status, malformed body, oversized body, slow response, refused connection and proxy case. Cancelling closes the socket promptly.
- Check: `nix develop -c blood test sistem-krv`

**T9. TLS provider.** Depends on: T8, D1.
- Accept: valid certificates work; expired, wrong-host and unknown-CA certificates are rejected; `SSL_CERT_FILE` works; TLS 1.2 and 1.3 both work. The API key appears in no log or error.
- Check: `nix run .#diff -- tls` †

### blood-mcp

**T10. Handshake protocol and stdio server.** Depends on: T1.
Initialize and version negotiation, ping, tool list and call, cancellation, invalid messages, and finishing work when stdin closes.
- Accept: a small test server matches the reference transcripts.
- Check: `nix develop -c blood test blood-mcp`

**T11. Handshake-free protocol (2026-07-28).** Depends on: T10.
Read rmcp 3.11.0's server code first, then implement only what this server exposes.
- Accept: matches the reference for discovery, listing, calls, missing `_meta` and unsupported versions.
- Check: `nix develop -c blood test blood-mcp`

### Integration

**T12. The `execute` tool.** Depends on: T5, T6, T9, T11.
Schemas, description, 1 MiB code limit, 4 slots, result and error mapping, cancellation, shutdown.
- Accept: the core differential suite passes.
- Check: `nix run .#diff -- all` †

**T13. Security and resource checks.** Depends on: T12.
- Accept: scripts cannot reach files, the network, the environment or the API key. Killing the parent leaves no worker. Limits hold with 4 executions at once. Peak memory and latency are recorded beside the reference's.
- Check: `nix run .#diff -- security` †, `./result/bin/sistem-krv --sandbox-selftest`

**T14. Packaging and docs.** Depends on: T13, D5.
README, example config, documented native code and known differences.
- Accept: a clean checkout builds and passes everything; an MCP client configured for the reference works after changing only the command (and the config path, if D3 is accepted).
- Check: `nix flake check`

T3–T5, T6–T9 and T10–T11 are independent tracks after T1.

## 7. Differential test coverage

- **Language:** TypeScript, top-level await, thrown errors, syntax errors, unserializable results, blocked globals.
- **Decisions:** every question and answer type, every validation rule, 32 and 33 calls, concurrent calls, calls left unawaited.
- **Limits:** fuel, heap, recursion, result size, code size, deadline during code and during a request.
- **MCP:** both protocol modes, bad input, cancellation, five concurrent calls, stdin closing mid-run.
- **Processes:** crash, kill, parent death, cleanup.

Tests compare behaviour only. They do not inspect source code, and the only thing mocked is the Decisions API.

## 8. Risks

| Risk | Response |
|---|---|
| Blood is pre-alpha and changes daily | Pin one commit for compiler and packages; update only when the full suite passes |
| A Blood runtime update makes a system call the sandbox blocks | T4 and T13 run under the real sandbox on every change; the sandbox is never relaxed |
| Blood's thread pool runs out under load | Size it explicitly for the readers, 4 supervisors and 8 requests; queue further requests without holding threads |
| Two Rust static libraries would clash | Ship exactly one, containing both adapters |
| Error or number formatting differs subtly | Compare against the running reference, not hand-written expectations |
| Proxies reached over `https://` may not work through Blood's TLS interface | Check in T8. If unsupported, fail with a clear error and document it; never connect directly instead |

## 9. Done when

1. Every differential test passes, with only the approved differences.
2. Limits, sandbox state and process cleanup are verified on running workers.
3. The API key is absent from worker environments, arguments, messages and errors.
4. `nix flake check` passes from a clean checkout on every listed platform.
5. All native code is documented with its reason.
