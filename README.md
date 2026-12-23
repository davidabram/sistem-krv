# sistem krv

![Sistem Krv — Istrian Dance of Death fresco](assets/hero.png)

A code-mode MCP server written in [Blood](https://github.com/anomalyco/blood). An agent submits JavaScript or TypeScript through one tool, `execute`. The server runs it in a fresh, OS-sandboxed [Ibex](https://github.com/expo/ibex) worker process, where `tools.system1.decide()` queries OpenRouter's [Decisions API](https://openrouter.ai/docs/guides/features/decisions). The execution returns a JSON result.

It is a port of [sistem-jedan's `ibex` branch](https://github.com/davidabram/sistem-jedan/pull/7). The same scripts and config format work in both, with a few [differences](#differences-from-sistem-jedan).

> **Experimental.** The interface and config format may change. Blood is pre-alpha, and the Decisions API is in alpha.

## Installation

You need x86_64 Linux, [Nix](https://nixos.org/download/) with flakes and an [OpenRouter](https://openrouter.ai) API key.

```sh
nix profile add github:davidabram/sistem-krv
```

## Configuration

A provider configuration is required. The server reads the path given as its only argument, or `$XDG_CONFIG_HOME/sistem-krv/config.toml` (default `~/.config/sistem-krv/config.toml`). If the file is missing or invalid, the server prints the error to stderr and exits.

```toml
[provider]
endpoint = "https://openrouter.ai/api/alpha/decisions"
model = "typesafe/jev-1.14"
api_key = "<your OpenRouter API key>"

[execution]
timeout_seconds = 30   # optional, 1–3600, default 30
```

Unknown keys are rejected. Keep the file at mode `600`. The API key stays in the server process and never reaches a worker.

The server honours `SSL_CERT_FILE`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY`, including the lower-case proxy names.

## Usage

The server speaks MCP over stdio only. To register it with Claude Code:

```sh
claude mcp add --scope user --transport stdio sistem-krv -- ~/.nix-profile/bin/sistem-krv
```

`execute` takes `{ "code": string }`, in JavaScript or TypeScript. Top-level `await` works. The code must `return` a JSON-serializable value or end with an expression, which comes back as `{ "result": value }`. `null` is a valid result. `undefined` and no value are errors. A failed execution returns `isError: true` with a text message.

`tools.system1.decide({ state, questions })`:

- `state` is a string, object or array.
- `questions` maps names (1–64 chars of `A-Z a-z 0-9 _ -`) to questions. Each question takes optional `instructions`.

| `type` | `criteria` | Answer |
| --- | --- | --- |
| `noul` | optional `{ true, false }`; needs `instructions` if omitted | `noul`: probability 0–1 |
| `choice` | `{ id: "description", … }`, at least 2 | `choice`: an id; optional `probabilities` |
| `score` | `["lowest", …, "highest"]`, at least 2 | `score`: 0 to `length - 1`, often fractional; optional `probabilities`, `legend` |

Any answer can be `{ type: "refusal" }`, so check `answer.type`. The server checks that each response answers exactly the asked questions with the matching type, that a choice is one of the criteria, that a score is in range and that every probability and confidence is between 0 and 1. It does not check the probabilities for consistency. Responses that fail these checks reject. A failed `decide()` rejects with an `Error` whose message starts with `system1.decide:`. A call without `state` or `questions`, with input that isn't JSON or over the call limit throws a `TypeError` immediately instead.

## Execution guarantees

- Each execution runs in a fresh worker process, so no state carries over between executions. Built-in objects and `tools` are frozen.
- Scripts run in Ibex's bytecode interpreter only, with no AOT compilation, shared memory or Web APIs.
- One deadline (`timeout_seconds`) covers synchronous code and pending promises and decisions. An execution also stops after 1,000 million fuel units of interpreted instructions. Infinite loops and regular expressions end on whichever limit comes first.
- The heap is limited to 64 MiB. The limit covers only the sandbox heap, not the rest of the worker process or the server's HTTP buffers and parsed requests.
- Running out of time, fuel or memory stops the execution, and scripts can't catch it. Deep recursion throws a catchable `RangeError`.
- An execution fails immediately if it ends waiting on a promise that can never settle.
- When the MCP client cancels a request, the server kills the worker and cancels its in-flight decisions.
- Scripts have no filesystem, environment variables, modules, timers, Web APIs, network access, `eval` or `Function`. The only host API is `tools.system1.decide()`, which can only reach the configured endpoint.
- `Date.now()` returns the time the execution started and doesn't advance.
- Decisions run concurrently with `Promise.all`. At most 8 inference requests run at once across the server, and extra calls queue within the deadline.
- At most 4 executions run at once. Extra executions fail immediately.
- Each execution can make up to 32 `decide()` calls, including calls the server rejects. Limits: 1 MiB of JSON per `decide()` input, 1 MiB per provider response, 1 MiB of JSON in the result, 1 MiB of source and 8 KiB per error message.

## Architecture

There is one executable with three modes:

- `sistem-krv [CONFIG_PATH]` is the MCP server. It reads the configuration, holds the API key and runs the Decisions API client.
- `sistem-krv --worker` is a sandboxed worker written in Blood. It speaks Ibex's NDJSON worker protocol. The server starts a fresh one for every `execute` call and kills it afterwards. There is no pool and no reuse.
- `sistem-krv --sandbox-selftest` runs Ibex's strict OS sandbox self-test and exits.

The worker modes are chosen before any configuration or credentials are read. For each execution the server starts a supervisor task that owns the execution slot, the worker process and the worker's decisions. The supervisor:

1. Starts `sistem-krv --worker` with an empty environment and piped stdin, stdout and stderr.
2. Sends Ibex's `initTools` message, registering `system1.decide` as the only tool, then a `run` message with the code, the fuel budget, the remaining time and a grant of only `system1.decide`.
3. Answers each `toolCall` from the worker by running the decision in the server and sending back a `toolResult`, until the worker sends `runResult`.
4. Cancels and joins outstanding decisions, kills and reaps the worker, and only then frees the execution slot. This happens after success, failure, timeout, cancellation, a crash or a protocol error. When the server shuts down, it waits for every supervisor to finish.

One deadline, measured by the server, covers worker startup, compilation, execution, decisions and handling the result.

The code is split into three Blood packages and one Rust library:

| Directory | Contents |
| --- | --- |
| `blood-mcp` | MCP over stdio |
| `blood-ibex` | The worker, its protocol and the supervisor |
| `sistem-krv` | Configuration, the `execute` tool and the Decisions API client |
| `native` | The Rust library described below |

### Native code

Everything is Blood except one Rust static library with a small C interface. It does no network I/O and never calls back into Blood.

| Part | Why it is not Blood |
| --- | --- |
| Ibex sessions and sandbox (`session.rs`, `events.rs`, `sandbox.rs`) | Ibex exposes its agent sessions and its OS sandbox only as Rust APIs. The adapter calls those directly. It does not use Ibex's own worker loop, `run_worker`. |
| TLS (`tls.rs`) | Blood's own TLS is marked unaudited and not for production, supports only TLS 1.3 and ignores `SSL_CERT_FILE`. The adapter turns bytes into bytes with rustls, using the same rustls version, crypto provider and certificate verifier as sistem-jedan. Blood owns the sockets. |

### Blood limitations worked around

- Blood's `http` client always adds its own headers and closes the connection. The client here uses that package's response parsers but writes its own requests.
- Name lookups block and can't be cancelled. They run in a separate task, so a slow one can't hold up a deadline.
- Blood's JSON encoder orders keys and formats numbers differently from serde. `blood-ibex/json.blood` keeps the format scripts see in sistem-jedan.

## Security boundary

The worker is treated as untrusted. It has no credentials, and the server checks everything it sends:

- Only `initToolsResult`, `toolCall`, `cancelTool`, `runResult` and `error` messages are accepted, each with a fixed shape. Anything else, an unknown run ID, a call ID used earlier in the execution or a message over 8 MiB ends the execution and kills the worker.
- Replies to a cancelled call are dropped, never sent to the worker.
- Calls to any tool other than `system1.decide`, or more than 32 calls, end the execution. The server validates every request and response itself and limits inference to 8 concurrent requests across all executions.

The worker confines itself with Ibex's strict OS sandbox before it reads any input, and exits if any step fails. Execution never falls back to running in the server process. The sandbox:

- closes inherited file descriptors except stdio, clears the environment and disables core dumps;
- sets `PR_SET_NO_NEW_PRIVS` and makes the process non-dumpable, so other processes of the same user can't read its memory or environment;
- sets `RLIMIT_NOFILE` to 0 and installs a seccomp-bpf allowlist that blocks `open`, `socket`, `connect`, `execve`, executable mappings and signals to other processes.

Ibex also reserves a hardened virtual address cage around the sandbox heap.

The strict sandbox needs Linux with seccomp filters allowed. It needs no privileges, containers, Bubblewrap or Docker-in-Docker. To check a deployment, run this inside it:

```sh
IBEX_TEST_SECRET=1 sistem-krv --sandbox-selftest
```

It exits with status 0 and prints `ok: strict OS sandbox active (linux-seccomp-allowlist)` if the sandbox works there. If it fails, every `execute` call fails too.

### Limitations

- The strict sandbox has passed its self-test on a NixOS x86_64 host, the only platform tested. It hasn't been run on Railway.
- The sandbox can't stop a worker from using CPU or writing to its stdout and stderr until the deadline. The server reads at most 8 MiB per message, and at most 4 KiB of stderr when a worker crashes.
- Memory is limited for the sandbox heap only. The worker process itself has no memory limit beyond the host's or the container's.
- Each execution starts a new process, which adds a few milliseconds of startup.

## Examples

Several decisions at once, returning only what matters:

```js
const commits = [
  { sha: "a1f3", message: "Fix typo in README" },
  { sha: "b7c2", message: "Drop legacy users table" },
];
const results = await Promise.all(commits.map(async (commit) => {
  const { answers } = await tools.system1.decide({
    state: commit,
    questions: { risky: { type: "noul", instructions: "Could this break production?" } },
  });
  return { sha: commit.sha, risk: answers.risky.type === "noul" ? answers.risky.noul : null };
}));
return results.filter((r) => r.risk === null || r.risk > 0.7);
```

Several question types in one decision:

```js
const { answers: a } = await tools.system1.decide({
  state: "The export button does nothing in Safari.",
  questions: {
    bug: { type: "noul", instructions: "Is this a bug?" },
    area: { type: "choice", criteria: { frontend: "Browser UI", backend: "Server or API" } },
    severity: { type: "score", criteria: ["Cosmetic", "Minor", "Major", "Blocking"] },
  },
});
return {
  bug: a.bug.type === "noul" ? a.bug.noul : null,
  area: a.area.type === "choice" ? a.area.choice : null,
  severity: a.severity.type === "score" ? Math.round(a.severity.score) : null,
};
```

Keeping partial results when some decisions fail:

```js
const items = ["first", "second", "third"];
const settled = await Promise.allSettled(items.map((item) =>
  tools.system1.decide({ state: item, questions: { relevant: { type: "noul", instructions: "Is this relevant?" } } })
));
return settled.map((s) => s.status === "fulfilled" ? s.value.answers.relevant : { error: s.reason.message });
```

## Differences from sistem-jedan

- **Names.** The binary, server name, error prefix and config directory are `sistem-krv`.
- **Platforms.** Only x86_64 Linux is supported, because it is the only platform the full test suite has run on.
- **Connections.** Both reuse idle connections for up to 90 seconds. sistem-krv closes an expired one when the next request or shutdown comes, not at the moment it expires. It always closes a connection after an oversized response, which sistem-jedan sometimes keeps.
- **Library error text.** JSON errors omit the `at line N column M` suffix. TOML syntax errors give the same line number in different words. If a client's first message isn't a request, the startup error describes it more briefly.
- **Array forms.** sistem-jedan also accepts config tables, questions and responses written as arrays of their fields in order, an accident of its parser. sistem-krv rejects them.
- **Numbers.** A decimal with many digits can differ in its last digit, because serde's default parser isn't exactly rounded.

## Development

```sh
nix develop
stage
blood check
blood test blood-ibex
blood test sistem-krv
nix flake check
nix run .#diff
```

`stage` builds the native library and copies it and Blood's packages into the workspace; run it once, and again after changing `native`. Compiler and packages must come from the same Blood commit, which `flake.nix` pins.

`nix run .#diff` runs sistem-jedan and sistem-krv side by side against a local mock of the Decisions API and compares output, errors, exit codes and leftover processes. Pass suite names (`config`, `mcp`, `language`, `limits`, `decisions`, `network`, `lifecycle`) to run only those. The allowed differences are the patterns at the top of `tests/diff.py`.
