import json

NOUL = {"q": {"type": "noul", "instructions": "?"}}


def decide(state="hi", questions=NOUL, **extra):
    argument = json.dumps({"state": state, "questions": questions, **extra})
    return (
        f"try {{ return await tools.system1.decide({argument}); }}"
        " catch (e) { return [e.name, e.message]; }"
    )


def answered(value, question=None):
    return decide({"answers": {"q": value}}, {"q": question or NOUL["q"]})


CHOICE = {"type": "choice", "criteria": {"b": "B", "a": "A"}}
SCORE = {"type": "score", "criteria": ["low", "mid", "high"]}

LANGUAGE = {
    "expression": "1 + 1",
    "typescript": "const n: number = 20; interface A { b: string } return n * 2 + 2 as number;",
    "await": "const n = await Promise.resolve(3); return n;",
    "null": "return null",
    "undefined": "let x = 1;",
    "nested": 'return {z: [1, {y: null, a: true}], b: {d: "x", c: false}}',
    "numbers": "return [1.0, 0.1, -0, 1e21, 1e-7, 1.5e300, 5e-324, 123456789012, -1e15, 1e16, 0.00001, 0.000012, 9007199254740991, 1e20, -1e20, 123.456]",
    "strings": 'return ["\\u2028", "\\u0001\\u007f", "\\"\\\\/", "\\b\\f\\n\\r\\t", "é😀", "</script>"]',
    "keys": 'return {"": 1, "é": 2, "B": 3, "a": 4, "10": 5, "9": 6}',
    "nan": "return [NaN, Infinity]",
    "function": "return () => 1",
    "bigint": "return 1n",
    "symbol": "return Symbol('x')",
    "date": "return new Date(0)",
    "map": "return new Map([[1, 2]])",
    "cycle": "const a = {}; a.a = a; return a;",
    "deep": "let a = 1; for (let i = 0; i < 100; i++) a = [a]; return a;",
    "too deep": "let a = 1; for (let i = 0; i < 200; i++) a = [a]; return a;",
    "tojson": "return {toJSON() { return 5 }}",
    "throw error": 'throw new Error("boom")',
    "throw string": 'throw "text"',
    "throw object": "throw {a: 1}",
    "throw null": "throw null",
    "long error": 'throw new Error("x".repeat(20000))',
    "long unicode error": 'throw new Error("é".repeat(20000))',
    "syntax error": "return ]",
    "type error": "null.x",
    "reference error": "return missing",
    "globals": "return [typeof fetch, typeof setTimeout, typeof process, typeof require, typeof Deno, typeof WebAssembly, typeof SharedArrayBuffer, typeof console, typeof URL, typeof TextEncoder]",
    "eval": 'try { return eval("1") } catch (e) { return [e.name, e.message] }',
    "function constructor": 'try { return new Function("return 1")() } catch (e) { return [e.name, e.message] }',
    "import": 'try { return await import("fs") } catch (e) { return [e.name, e.message] }',
    "frozen": "try { Array.prototype.x = 1; return 'open' } catch (e) { return e.name }",
    "frozen tools": "try { tools.system1.decide = 1; return 'open' } catch (e) { return e.name }",
    "tools": "return [Object.keys(tools), Object.keys(tools.system1)]",
    "date stands still": "const a = Date.now(); for (let i = 0; i < 1e5; i++); return [Date.now() - a, a > 1.7e12]",
    "random": "return Math.random() !== Math.random()",
    "console": 'console.log("x"); return 1',
    "never settles": "await new Promise(() => {})",
    "recursion": "function f() { return f() + 1 } try { f() } catch (e) { return e.name }",
    "empty": "",
}

LIMITS = {
    "fuel": "while (true) {}",
    "heap": "const a = []; while (true) a.push(new Array(1000).fill(1.5))",
    "heap is not catchable": "try { const a = []; while (true) a.push('x'.repeat(1000) + a.length) } catch (e) { return 'caught' }",
    "regex": 'return /^(a+)+$/.test("a".repeat(60) + "b")',
    "deadline in code": "while (true) { await 1; }",
    "deadline in request": decide({"sleep": 6}),
    "largest result": 'return "x".repeat(1048574)',
    "result too large": 'return "x".repeat(1048575)',
    "input too large": 'try { return await tools.system1.decide({state: "x".repeat(1048576), questions: {q: {type: "noul", instructions: "?"}}}) } catch (e) { return [e.name, e.message] }',
}

DECISIONS = {
    "noul": decide(),
    "all types": decide("s", {"n": NOUL["q"], "c": CHOICE, "s": SCORE}),
    "noul criteria": decide("s", {"q": {"type": "noul", "criteria": {"true": "yes", "false": "no"}}}),
    "all instructions": decide(
        "s", {k: {**v, "instructions": "why é"} for k, v in {"c": CHOICE, "s": SCORE}.items()}
    ),
    "object state": decide({"z": 1, "a": [1.5, 1e21, 1e-7, None, True, -3], "é": "ü\u2028"}),
    "array state": decide([1, "a", {}]),
    "refusal": answered({"type": "refusal"}),
    "refusal extra": answered({"type": "refusal", "why": 1}),
    "confidence": answered({"type": "noul", "noul": 1, "confidence": 0}),
    "null optionals": answered({"type": "noul", "noul": 0.5, "confidence": None}),
    "unknown answer field": answered({"type": "noul", "noul": 0.5, "zz": 1}),
    "null metadata": decide({"set": {"id": None, "provider": None}}),
    "missing metadata": decide({"drop": ["id", "provider"]}),
    "chunked": decide({"chunked": True}),
    "body at limit": decide({"raw": "x", "pad": 1048575}),
    "body over limit": decide({"raw": "x", "pad": 1048576}),
    "chunked over limit": decide({"pad": 1048576, "chunked": False}),
    "state number": decide(5),
    "state null": decide(None),
    "no questions": decide("s", {}),
    "extra field": decide("s", NOUL, extra=1),
    "missing questions": "try { return await tools.system1.decide({state: 1}) } catch (e) { return [e.name, e.message] }",
    "missing argument": "try { return await tools.system1.decide() } catch (e) { return [e.name, e.message] }",
    "questions array": decide("s", []),
    "unserializable input": "try { return await tools.system1.decide({state: {f() {}}, questions: {}}) } catch (e) { return [e.name, e.message] }",
    "name empty": decide("s", {"": NOUL["q"]}),
    "name space": decide("s", {"a b": NOUL["q"]}),
    "name quote": decide("s", {'a"\\\n\u00e9\u0001': NOUL["q"]}),
    "name 64": decide("s", {"a" * 64: NOUL["q"]}),
    "name 65": decide("s", {"a" * 65: NOUL["q"]}),
    "first bad question": decide("s", {"b": {"type": "noul"}, "a": {"type": "choice", "criteria": {}}}),
    "noul empty": decide("s", {"q": {"type": "noul"}}),
    "noul nulls": decide("s", {"q": {"type": "noul", "instructions": None, "criteria": None}}),
    "noul criteria missing": decide("s", {"q": {"type": "noul", "criteria": {"true": "x"}}}),
    "noul criteria extra": decide("s", {"q": {"type": "noul", "criteria": {"true": "x", "false": "y", "z": "z"}}}),
    "choice one": decide("s", {"q": {"type": "choice", "criteria": {"a": "A"}}}),
    "choice missing": decide("s", {"q": {"type": "choice"}}),
    "choice value type": decide("s", {"q": {"type": "choice", "criteria": {"a": 1, "b": "B"}}}),
    "score one": decide("s", {"q": {"type": "score", "criteria": ["a"]}}),
    "score map": decide("s", {"q": {"type": "score", "criteria": {"a": "A"}}}),
    "score item type": decide("s", {"q": {"type": "score", "criteria": ["a", None]}}),
    "type missing": decide("s", {"q": {"instructions": "?"}}),
    "type unknown": decide("s", {"q": {"type": "nope"}}),
    "type number": decide("s", {"q": {"type": 1}}),
    "question string": decide("s", {"q": "x"}),
    "question null": decide("s", {"q": None}),
    "question unknown field": decide("s", {"q": {**NOUL["q"], "zz": 1}}),
    "choice unknown field": decide("s", {"q": {**CHOICE, "zz": 1}}),
    "instructions number": decide("s", {"q": {"type": "noul", "instructions": 1}}),
    "instructions float": decide("s", {"q": {"type": "noul", "instructions": 1.5}}),
    "instructions array": decide("s", {"q": {"type": "noul", "instructions": []}}),
    "instructions object": decide("s", {"q": {"type": "noul", "instructions": {}}}),
    "instructions bool": decide("s", {"q": {"type": "noul", "instructions": True}}),
    "answer missing": decide({"set": {"answers": {}}}),
    "answer unknown": decide({"answers": {"zz": {"type": "refusal"}}}),
    "answer wrong type": answered({"type": "score", "score": 0}),
    "answer unknown type": answered({"type": "zz"}),
    "answer no type": answered({"noul": 1}),
    "answer string": answered("x"),
    "answer null": answered(None),
    "noul missing": answered({"type": "noul"}),
    "noul string": answered({"type": "noul", "noul": "x"}),
    "noul high": answered({"type": "noul", "noul": 1.5}),
    "noul huge": answered({"type": "noul", "noul": 1e21}),
    "noul tiny": answered({"type": "noul", "noul": -1e-7}),
    "confidence high": answered({"type": "noul", "noul": 1, "confidence": 2}),
    "choice unknown": answered({"type": "choice", "choice": "zz"}, CHOICE),
    "choice unknown probability": answered(
        {"type": "choice", "choice": "a", "probabilities": {"a": 1, "zz": 0}}, CHOICE
    ),
    "choice probability high": answered(
        {"type": "choice", "choice": "a", "probabilities": {"a": 1, "b": 7}}, CHOICE
    ),
    "choice bare": answered({"type": "choice", "choice": "a"}, CHOICE),
    "score max": answered({"type": "score", "score": 2}, SCORE),
    "score high": answered({"type": "score", "score": 2.5}, SCORE),
    "score negative": answered({"type": "score", "score": -1}, SCORE),
    "score level": answered({"type": "score", "score": 1, "probabilities": {"3": 0}}, SCORE),
    "score level zero": answered({"type": "score", "score": 1, "probabilities": {"01": 0}}, SCORE),
    "score legend": answered({"type": "score", "score": 1, "legend": {"x": "y"}}, SCORE),
    "score full": answered(
        {"type": "score", "score": 1, "legend": {"0": "l"}, "probabilities": {"0": 0.5, "2": 0.5}}, SCORE
    ),
    "model missing": decide({"drop": ["model"]}),
    "model number": decide({"set": {"model": 1}}),
    "usage missing": decide({"drop": ["usage"]}),
    "usage null": decide({"set": {"usage": None}}),
    "answers missing": decide({"drop": ["answers"]}),
    "answers array": decide({"set": {"answers": []}}),
    "body empty": decide({"raw": ""}),
    "body text": decide({"raw": "hello"}),
    "body array": decide({"raw": "[]"}),
    "body string": decide({"raw": '"x"'}),
    "body trailing": decide(
        {"raw": '{"model":"m","answers":{"q":{"type":"refusal"}},"usage":1} x'}
    ),
    "body bad key": decide({"raw": "{nope"}),
    "body open object": decide({"raw": '{"model":"m"'}),
    "body open string": decide({"raw": '{"model":"m'}),
    "body missing colon": decide({"raw": '{"model" 1}'}),
    "body missing comma": decide({"raw": '{"model":"m" "a":1}'}),
    "body duplicate field": decide(
        {"raw": '{"model":"m","model":"n","answers":{"q":{"type":"refusal"}},"usage":1}'}
    ),
    "status 400": decide({"status": 400}),
    "status 401": decide({"status": 401}),
    "status 402": decide({"status": 402}),
    "status 404": decide({"status": 404}),
    "status 429": decide({"status": 429, "headers": {"retry-after": "1"}}),
    "status 500": decide({"status": 500}),
    "status 503": decide({"status": 503}),
    "status 599": decide({"status": 599}),
    "status 201": decide({"status": 201}),
    "redirect": decide({"status": 302, "headers": {"location": "/other"}}),
    "cut short": decide({"missing": 10}),
    "concurrent": "const r = await Promise.all([3, 1, 2].map((n) => tools.system1.decide({state: {sleep: n / 20}, questions: {['q' + n]: {type: 'noul', instructions: '?'}}}))); return r.map((x) => Object.keys(x.answers));",
    "settled": "const q = {q: {type: 'noul', instructions: '?'}}; const r = await Promise.allSettled([tools.system1.decide({state: 'a', questions: q}), tools.system1.decide({state: {status: 500}, questions: q})]); return r.map((x) => x.status === 'fulfilled' ? x.value.answers.q : x.reason.message);",
    "race": "const q = {q: {type: 'noul', instructions: '?'}}; const r = await Promise.race([1, 0].map((sleep) => tools.system1.decide({state: {sleep, set: {id: 'after ' + sleep}}, questions: q}))); return r.id;",
    "unawaited": "tools.system1.decide({state: {sleep: 1}, questions: {q: {type: 'noul', instructions: '?'}}}); return 1;",
    "32 calls": "const q = {q: {type: 'noul', instructions: '?'}}; const r = await Promise.all(Array.from({length: 32}, (_, i) => tools.system1.decide({state: 's' + i, questions: q}))); return r.length;",
    "33 calls": "const q = {q: {type: 'noul', instructions: '?'}}; let n = 0; try { for (;;) { tools.system1.decide({state: 's', questions: q}).catch(() => {}); n++; } } catch (e) { return [n, e.name, e.message]; }",
    "uncaught": "return await tools.system1.decide({state: 5, questions: {}})",
}

VERSION = "2026-07-28"


def request(number, method, params=None):
    message = {"jsonrpc": "2.0", "id": number, "method": method}
    return message if params is None else {**message, "params": params}


def notify(method, params=None):
    message = {"jsonrpc": "2.0", "method": method}
    return message if params is None else {**message, "params": params}


def initialize(version="2025-06-18", number=0):
    client = {"name": "test", "version": "1"}
    return request(
        number, "initialize", {"protocolVersion": version, "capabilities": {}, "clientInfo": client}
    )


def call(number, code, **extra):
    return request(number, "tools/call", {"name": "execute", "arguments": {"code": code}, **extra})


def meta(version=VERSION, **extra):
    prefix = "io.modelcontextprotocol/"
    return {
        "_meta": {
            prefix + "protocolVersion": version,
            prefix + "clientCapabilities": {},
            prefix + "clientInfo": {"name": "test", "version": "1"},
        },
        **extra,
    }


READY = [initialize(), notify("notifications/initialized")]
SLOW = "return (await tools.system1.decide({state: {sleep: 1.2}, questions: {q: {type: 'noul', instructions: '?'}}})).model"
RUN = {"name": "execute", "arguments": {"code": "1 + 1"}}

MCP = {
    "list": [*READY, request(1, "tools/list")],
    "list with cursor": [*READY, request(1, "tools/list", {"cursor": "x"})],
    "list null params": [*READY, {**request(1, "tools/list"), "params": None}],
    "ping": [*READY, request("text id", "ping")],
    "ping params": [*READY, request(1, "ping", {"x": 1})],
    "ping before initialize": [request(1, "ping"), *READY],
    "ping before initialized": [initialize(), request(1, "ping")],
    "call before initialized": [initialize(), call(1, "1 + 1")],
    "initialize twice": [*READY, initialize(number=9)],
    "initialize no params": [request(1, "initialize")],
    "initialize empty params": [request(1, "initialize", {})],
    "initialize extra": [
        request(1, "initialize", {**initialize()["params"], "capabilities": {"roots": {"listChanged": True}, "sampling": {}}, "zz": 1}),
        request(2, "ping"),
    ],
    "version 2024": [initialize("2024-11-05"), call(1, "2")],
    "version 2025-03": [initialize("2025-03-26"), call(1, "2")],
    "version 2025-11": [initialize("2025-11-25"), call(1, "2")],
    "version stateless": [initialize(VERSION), call(1, "2")],
    "version future": [initialize("2099-01-01"), call(1, "2")],
    "version text": [initialize("nope")],
    "unknown method": [*READY, request(1, "foo/bar")],
    "resources": [*READY, request(1, "resources/list")],
    "prompts": [*READY, request(1, "prompts/list")],
    "templates": [*READY, request(1, "resources/templates/list")],
    "read resource": [*READY, request(1, "resources/read", {"uri": "x"})],
    "complete": [*READY, request(1, "completion/complete", {})],
    "logging": [*READY, request(1, "logging/setLevel", {"level": "info"})],
    "logging bad": [*READY, request(1, "logging/setLevel", {"level": "zz"})],
    "tasks": [*READY, request(1, "tasks/list")],
    "unknown notification": [*READY, notify("notifications/zz"), request(1, "ping")],
    "call no params": [*READY, request(1, "tools/call")],
    "call null params": [*READY, {**request(1, "tools/call"), "params": None}],
    "call no name": [*READY, request(1, "tools/call", {"arguments": {}})],
    "call no arguments": [*READY, request(1, "tools/call", {"name": "execute"})],
    "call null arguments": [*READY, request(1, "tools/call", {"name": "execute", "arguments": None})],
    "call array arguments": [*READY, request(1, "tools/call", {"name": "execute", "arguments": []})],
    "call number": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": 1}})],
    "call null": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": None}})],
    "call bool": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": True}})],
    "call float": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": 1.5}})],
    "call list": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": []}})],
    "call object": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": {}}})],
    "call extra": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"code": "1", "x": 2}})],
    "call extra first": [*READY, request(1, "tools/call", {"name": "execute", "arguments": {"a": 1, "code": 2}})],
    "call unknown tool": [*READY, request(1, "tools/call", {"name": "zz", "arguments": {}})],
    "call with meta": [*READY, call(1, "1", _meta={"progressToken": 7})],
    "code at limit": [*READY, call(1, "1" + " " * ((1 << 20) - 1))],
    "code over limit": [*READY, call(1, "1" + " " * (1 << 20))],
    "string id": [*READY, call("abc", "1")],
    "negative id": [*READY, call(-5, "1")],
    "float id": [*READY, call(1.5, "1"), request(2, "ping")],
    "null id": [*READY, call(None, "1"), request(2, "ping")],
    "bool id": [*READY, call(True, "1"), request(2, "ping")],
    "garbage": [*READY, "{nope", request(1, "ping")],
    "blank line": [*READY, "", "   ", request(1, "ping")],
    "crlf": [*READY, json.dumps(request(1, "ping")) + "\r"],
    "id only": [*READY, '{"jsonrpc":"2.0","id":9}', request(1, "ping")],
    "array": [*READY, "[]", request(1, "ping")],
    "batch": [*READY, json.dumps([request(1, "ping"), request(2, "ping")]), request(3, "ping")],
    "scalar": [*READY, "5", request(1, "ping")],
    "no jsonrpc": [*READY, '{"id":1,"method":"ping"}', request(2, "ping")],
    "wrong jsonrpc": [*READY, '{"jsonrpc":"1.0","id":1,"method":"ping"}', request(2, "ping")],
    "method number": [*READY, '{"jsonrpc":"2.0","id":1,"method":5}', request(2, "ping")],
    "client response": [*READY, '{"jsonrpc":"2.0","id":1,"result":{}}', request(2, "ping")],
    "client error": [*READY, '{"jsonrpc":"2.0","id":1,"error":{"code":1,"message":"x"}}', request(2, "ping")],
    "garbage first": ["{nope", *READY],
    "notification first": [notify("notifications/initialized"), *READY],
    "nothing": [],
    "list first": [request(1, "tools/list")],
    "call first": [call(1, "1")],
    "unknown first": [request(1, "foo")],
    "cancel": [
        *READY,
        call(1, SLOW),
        0.4,
        notify("notifications/cancelled", {"requestId": 1, "reason": "stop"}),
        0.2,
        call(2, "2"),
    ],
    "cancel unknown": [*READY, notify("notifications/cancelled", {"requestId": 77}), call(2, "2")],
    "cancel finished": [*READY, call(1, "1"), 0.4, notify("notifications/cancelled", {"requestId": 1}), call(2, "2")],
    "close while running": [*READY, call(1, SLOW), 0.2],
    "five at once": [*READY, *[item for n in range(1, 6) for item in (call(n, SLOW), 0.05)], 1.6, call(6, "6")],
    "stateless discover": [request(1, "server/discover", meta())],
    "stateless discover old": [request(1, "server/discover", meta("2025-11-25"))],
    "stateless bad version": [request(1, "server/discover", meta("1999-01-01"))],
    "stateless bad version call": [request(1, "tools/call", meta("1999-01-01", **RUN))],
    "stateless no meta": [request(1, "server/discover", {})],
    "stateless no params": [request(1, "server/discover")],
    "stateless partial meta": [
        request(1, "server/discover", {"_meta": {"io.modelcontextprotocol/protocolVersion": VERSION}})
    ],
    "stateless bad meta": [
        request(1, "server/discover", {"_meta": {"io.modelcontextprotocol/protocolVersion": 5, "io.modelcontextprotocol/clientCapabilities": 1}})
    ],
    "stateless list": [request(1, "tools/list", meta())],
    "stateless call": [request(1, "tools/call", meta(**RUN))],
    "stateless call error": [request(1, "tools/call", meta(name="execute", arguments={"code": "throw 1"}))],
    "stateless call invalid": [request(1, "tools/call", meta(name="execute", arguments={}))],
    "stateless unknown tool": [request(1, "tools/call", meta(name="zz"))],
    "stateless ping": [request(1, "server/discover", meta()), request(2, "ping", meta())],
    "stateless ping first": [request(1, "ping", meta()), request(2, "tools/list", meta())],
    "stateless unknown": [request(1, "server/discover", meta()), request(2, "foo", meta())],
    "stateless then bare": [request(1, "server/discover", meta()), 0.1, request(2, "tools/list")],
    "stateless then bad version": [request(1, "server/discover", meta()), 0.1, request(2, "tools/list", meta("1999-01-01"))],
    "stateless then initialize": [request(1, "server/discover", meta()), 0.1, initialize(number=2)],
    "stateless old list": [request(1, "tools/list", meta("2025-11-25"))],
    "stateless old call": [request(1, "tools/call", meta("2025-06-18", **RUN))],
    "stateless notification first": [notify("notifications/zz", meta()), request(1, "tools/list", meta())],
    "stateless resources": [request(1, "server/discover", meta()), request(2, "resources/list", meta())],
    "stateless subscribe": [request(1, "server/discover", meta()), request(2, "subscriptions/listen", meta(notifications={}))],
    "handshake then stateless": [*READY, request(1, "tools/list", meta())],
    "handshake then discover": [*READY, request(1, "server/discover", meta())],
    "handshake bare discover": [*READY, request(1, "server/discover")],
}

PROVIDER = '[provider]\nendpoint = "https://example.test/x"\nmodel = "m"\napi_key = "k"\n'


def provider(endpoint="https://example.test/x", model="m", key="k"):
    return f"[provider]\nendpoint = {json.dumps(endpoint)}\nmodel = {json.dumps(model)}\napi_key = {json.dumps(key)}\n"


CONFIG = {
    "valid": PROVIDER,
    "empty": "",
    "unknown table": PROVIDER + "[zz]\n",
    "unknown key": "a = 1\n",
    "unknown provider key": PROVIDER + "zz = 1\n",
    "unknown execution key": PROVIDER + "[execution]\nzz = 1\n",
    "missing model": '[provider]\nendpoint = "https://x"\napi_key = "k"\n',
    "missing endpoint": "[provider]\n",
    "missing key": '[provider]\nendpoint = "https://x"\nmodel = "m"\n',
    "missing provider": "[execution]\ntimeout_seconds = 5\n",
    "provider string": 'provider = "x"\n',
    "model number": '[provider]\nendpoint = "https://x"\nmodel = 5\napi_key = "k"\n',
    "timeout string": PROVIDER + '[execution]\ntimeout_seconds = "a"\n',
    "timeout float": PROVIDER + "[execution]\ntimeout_seconds = 1.5\n",
    "timeout bool": PROVIDER + "[execution]\ntimeout_seconds = true\n",
    "timeout negative": PROVIDER + "[execution]\ntimeout_seconds = -1\n",
    "timeout zero": PROVIDER + "[execution]\ntimeout_seconds = 0\n",
    "timeout one": PROVIDER + "[execution]\ntimeout_seconds = 1\n",
    "timeout max": PROVIDER + "[execution]\ntimeout_seconds = 3600\n",
    "timeout over": PROVIDER + "[execution]\ntimeout_seconds = 3601\n",
    "execution empty": PROVIDER + "[execution]\n",
    "execution number": "execution = 1\n" + PROVIDER,
    "unclosed table": "[provider\n",
    "unclosed string": '[provider]\nendpoint = "https://x\n',
    "no value": "[provider]\nendpoint =\n",
    "no equals": "[provider]\nendpoint\n",
    "duplicate key": PROVIDER + 'model = "n"\n',
    "duplicate table": PROVIDER + "[provider]\n",
    "bad value": "[provider]\nendpoint = zz\n",
    "http": provider("http://x"),
    "ftp": provider("ftp://x"),
    "upper scheme": provider("HTTPS://Example.test"),
    "no host": provider("https://"),
    "only path": provider("https:///x"),
    "user": provider("https://u@x"),
    "user password": provider("https://u:p@x"),
    "password only": provider("https://:p@x"),
    "empty user": provider("https://@x"),
    "no scheme": provider("example.test"),
    "spaces around": provider("  https://x  "),
    "space in host": provider("https://a b"),
    "bad port": provider("https://x:99999"),
    "port": provider("https://x:8443/a?b=c#d"),
    "ipv6": provider("https://[::1]:8443/"),
    "bad ipv6": provider("https://[::1"),
    "unicode host": provider("https://münchen.example/"),
    "backslashes": provider("https:\\\\x\\y"),
    "one slash": provider("https:/x"),
    "empty endpoint": provider(""),
    "blank model": provider(model=" \t"),
    "empty model": provider(model=""),
    "empty key": provider(key=""),
    "key space": provider(key="a b"),
    "key newline": provider(key="a\nb"),
    "key unicode": provider(key="é"),
    "key symbols": provider(key="!~+/="),
    "comments": "# hi\n" + PROVIDER + "# bye\n",
    "inline": 'provider = { endpoint = "https://x", model = "m", api_key = "k" }\n',
    "dotted": 'provider.endpoint = "https://x"\nprovider.model = "m"\nprovider.api_key = "k"\nexecution.timeout_seconds = 7\n',
    "literal strings": "[provider]\nendpoint = 'https://x'\nmodel = '''m'''\napi_key = 'k'\n",
    "bom": "\ufeff" + PROVIDER,
    "crlf": PROVIDER.replace("\n", "\r\n"),
    "underscored": PROVIDER + "[execution]\ntimeout_seconds = 1_0\n",
    "hex": PROVIDER + "[execution]\ntimeout_seconds = 0x10\n",
}
