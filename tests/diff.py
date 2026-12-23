import argparse
import concurrent.futures
import difflib
import json
import os
import pathlib
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cases
import mock

NAMES = re.compile(r"sistem[-_](jedan|krv)")
POSITION = re.compile(r" at line \d+ column \d+")
UNEXPECTED = re.compile(r"(expect initialized request, but received:).*", re.S)
SYNTAX = re.compile(r"(line \d+:).*", re.S)
SYNTAX_CASES = {"unclosed table", "unclosed string", "no value", "no equals", "duplicate table", "bad value"}
TIMEOUT = 3


def normalize(text, port=None):
    text = UNEXPECTED.sub(r"\1", POSITION.sub("", NAMES.sub("sistem", text)))
    return text.replace(str(port), "PORT") if port else text


def descendants(pid):
    found = []
    for path in pathlib.Path("/proc").glob("[0-9]*/stat"):
        try:
            text = path.read_text()
        except OSError:
            continue
        if int(text.rsplit(")", 1)[1].split()[1]) == pid:
            found.append(int(path.parent.name))
    return found


class Session:
    def __init__(self, binary, port, home, timeout=TIMEOUT, host="localhost", env=None):
        self.port = port
        config = home / "config.toml"
        config.write_text(
            f'[provider]\nendpoint = "https://{host}:{port}/api?x=1"\nmodel = "asked-model"\n'
            f'api_key = "secret-key"\n[execution]\ntimeout_seconds = {timeout}\n'
        )
        base = {"SSL_CERT_FILE": str(home.parent.parent / "certificates/ca.pem"), "HOME": str(home)}
        self.process = subprocess.Popen(
            [binary, str(config)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**base, **(env or {})},
        )
        self.lines = []
        self.ended = False
        self.arrived = threading.Condition()
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.process.stdout:
            with self.arrived:
                self.lines.append(line.decode("utf-8", "surrogateescape").rstrip("\n"))
                self.arrived.notify_all()
        with self.arrived:
            self.ended = True
            self.arrived.notify_all()

    def send(self, message):
        text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
        try:
            self.process.stdin.write(text.encode() + b"\n")
            self.process.stdin.flush()
        except OSError:
            pass

    def wait_lines(self, count, seconds=15):
        with self.arrived:
            self.arrived.wait_for(lambda: self.ended or len(self.lines) >= count, seconds)

    def start(self):
        for message in cases.READY:
            self.send(message)
        self.wait_lines(1)
        return self

    def run(self, code, number=1):
        before = len(self.lines)
        self.send(cases.call(number, code))
        self.wait_lines(before + 1)
        return self.lines[before] if len(self.lines) > before else "no answer"

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            code = self.process.wait(15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            code = "hung"
        self.reader.join(5)
        return code, self.process.stderr.read().decode("utf-8", "replace")

    def finish(self):
        code, errors = self.close()
        return {"exit": code, "stderr": normalize(errors, self.port).strip()}


def script(code):
    def run(binary, home, certificates):
        with mock.Mock(certificates) as server:
            session = Session(binary, server.port, home).start()
            answer = session.run(code)
            end = session.finish()
            requests = [normalize(json.dumps(r), server.port) for r in server.requests]
        return {"answer": normalize(answer, server.port), "requests": sorted(requests), **end}

    return run


def transcript(messages):
    def run(binary, home, certificates):
        with mock.Mock(certificates) as server:
            session = Session(binary, server.port, home)
            for message in messages:
                if isinstance(message, float):
                    time.sleep(message)
                else:
                    session.send(message)
            end = session.finish()
        return {"lines": sorted(normalize(line, server.port) for line in session.lines), **end}

    return run


def configured(source, arguments=("config.toml",), env=None):
    def run(binary, home, certificates):
        if source is not None:
            (home / "config.toml").write_bytes(source.encode())
        done = subprocess.run(
            [binary, *arguments],
            cwd=home,
            env={k: v.replace("{home}", str(home)) for k, v in (env or {}).items()},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
        )
        text = done.stderr.decode().replace(str(home), "HOME")
        return {"exit": done.returncode, "stdout": normalize(done.stdout.decode()), "stderr": normalize(text)}

    return run


def line_only(inner):
    def run(binary, home, certificates):
        result = inner(binary, home, certificates)
        return {**result, "stderr": SYNTAX.sub(r"\1", result["stderr"])}

    return run


def in_folder(folder, inner):
    def run(binary, home, certificates):
        name = "sistem-krv" if "krv" in binary else "sistem-jedan"
        target = home / folder / name
        target.mkdir(parents=True)
        (target / "config.toml").write_text(cases.provider("http://found"))
        return inner(binary, home, certificates)

    return run


def reaches(certificate="valid", tls=None, host="localhost", env=None, proxied=False, trust=True):
    def run(binary, home, certificates):
        with mock.Mock(certificates, certificate, tls) as server, mock.Proxy() as proxy:
            extra = {k: v.replace("{proxy}", str(proxy.port)) for k, v in (env or {}).items()}
            if not trust:
                extra["SSL_CERT_FILE"] = "/etc/ssl/certs/ca-certificates.crt"
            session = Session(binary, server.port, home, host=host, env=extra).start()
            answer = session.run(cases.decide())
            end = session.finish()
            result = {
                "answer": normalize(answer, server.port),
                "requests": len(server.requests),
                "proxied": [normalize(json.dumps(x), server.port) for x in proxy.seen],
                **end,
            }
        assert "secret-key" not in json.dumps(result)
        return result

    return run


def reuses(*states, env=None, tls=None):
    def run(binary, home, certificates):
        with mock.Mock(certificates, tls=tls) as server, mock.Proxy() as proxy:
            extra = {k: v.replace("{proxy}", str(proxy.port)) for k, v in (env or {}).items()}
            session = Session(binary, server.port, home, env=extra).start()
            answers = []
            for number, state in enumerate(states, 1):
                answers.append(normalize(session.run(cases.decide(state), number), server.port))
                time.sleep(0.15)
            return {
                "answers": answers,
                "requests": len(server.requests),
                "connections": server.connections,
                "tunnels": len(proxy.seen),
                **session.finish(),
            }

    return run


def refused(binary, home, certificates):
    session = Session(binary, 1, home).start()
    answer = session.run(cases.decide())
    return {"answer": answer, **session.finish()}


def limited_requests(binary, home, certificates):
    code = (
        "const q = {q: {type: 'noul', instructions: '?'}};"
        "return (await Promise.all(Array.from({length: 12}, () =>"
        " tools.system1.decide({state: {sleep: 0.3}, questions: q})))).length;"
    )
    with mock.Mock(certificates) as server:
        session = Session(binary, server.port, home).start()
        for number in (1, 2):
            session.send(cases.call(number, code))
        session.wait_lines(3)
        end = session.finish()
        return {"peak": server.peak, "lines": sorted(session.lines[1:]), **end}


def worker_of(session):
    end = time.time() + 5
    while time.time() < end:
        found = descendants(session.process.pid)
        if found:
            return found[0]
        time.sleep(0.005)
    raise RuntimeError("no worker started")


BUSY = "while (true) { await 1; }"


def crash(binary, home, certificates):
    session = Session(binary, 1, home).start()
    session.send(cases.call(1, BUSY))
    worker = worker_of(session)
    time.sleep(0.2)
    os.kill(worker, 9)
    session.wait_lines(2)
    again = session.run("1", 2)
    return {"answer": session.lines[1], "again": again, "left": descendants(session.process.pid), **session.finish()}


def orphan(binary, home, certificates):
    results = {}
    for name, code in {"computing": BUSY, "waiting": cases.decide({"sleep": 3})}.items():
        with mock.Mock(certificates) as server:
            session = Session(binary, server.port, home).start()
            session.send(cases.call(1, code))
            worker = worker_of(session)
            time.sleep(0.2)
            session.process.kill()
            session.process.wait()
            end = time.time() + 2
            while time.time() < end and pathlib.Path(f"/proc/{worker}").exists():
                time.sleep(0.01)
            results[name] = pathlib.Path(f"/proc/{worker}").exists()
    return results


def cancel_kills(binary, home, certificates):
    session = Session(binary, 1, home).start()
    session.send(cases.call(1, BUSY))
    worker_of(session)
    session.send(cases.notify("notifications/cancelled", {"requestId": 1}))
    end = time.time() + 1
    while time.time() < end and descendants(session.process.pid):
        time.sleep(0.005)
    return {"left": descendants(session.process.pid), "answers": len(session.lines) - 1, **session.finish()}


def many(binary, home, certificates):
    with mock.Mock(certificates) as server:
        session = Session(binary, server.port, home).start()
        before = None
        bodies = ["1", "throw 1", cases.decide(), "return ]", "return 'x'.repeat(100000)"]
        answers = set()
        total = 200
        for start in range(0, total, 4):
            have = len(session.lines)
            for number in range(start, start + 4):
                session.send(cases.call(number + 1, bodies[number % len(bodies)]))
            session.wait_lines(have + 4)
            if start == 20:
                before = len(os.listdir(f"/proc/{session.process.pid}/fd"))
        after = len(os.listdir(f"/proc/{session.process.pid}/fd"))
        for line in session.lines[1:]:
            answers.add(json.dumps(json.loads(line).get("result"))[:200])
        return {
            "answers": sorted(answers),
            "count": len(session.lines) - 1,
            "left": descendants(session.process.pid),
            "descriptors grew": after > before + 8,
            **session.finish(),
        }


def confinement(binary, home, certificates):
    with mock.Mock(certificates) as server:
        session = Session(binary, server.port, home).start()
        session.send(cases.call(1, cases.decide({"sleep": 1.5})))
        worker = worker_of(session)
        end = time.time() + 2
        while not server.active and time.time() < end:
            time.sleep(0.01)
        status = pathlib.Path(f"/proc/{worker}/status").read_text()
        keep = {"Seccomp", "NoNewPrivs"}
        found = dict(line.split(":\t", 1) for line in status.splitlines() if ":\t" in line)
        threads = {
            re.search(r"Seccomp:\t(\d)", p.read_text()).group(1)
            for p in pathlib.Path(f"/proc/{worker}/task").glob("*/status")
        }
        command = pathlib.Path(f"/proc/{worker}/cmdline").read_bytes().split(b"\0")[1:-1]
        try:
            environment = len(pathlib.Path(f"/proc/{worker}/environ").read_bytes())
        except PermissionError:
            environment = "unreadable"
        session.wait_lines(2)
        return {
            "status": {k: found[k].strip() for k in keep},
            "threads": sorted(threads),
            "arguments": [x.decode() for x in command],
            "environment": environment,
            "answer": normalize(session.lines[1]),
            **session.finish(),
        }


def selftest(binary, home, certificates):
    done = subprocess.run(
        [binary, "--sandbox-selftest"], env={"IBEX_TEST_SECRET": "1"}, capture_output=True, timeout=20
    )
    return {"exit": done.returncode, "stdout": done.stdout.decode(), "stderr": done.stderr.decode()}


BAD_PROXY = {"HTTPS_PROXY": "http://127.0.0.1:1"}
PROXY = {"HTTPS_PROXY": "http://127.0.0.1:{proxy}"}

SUITES = {
    "language": {k: script(v) for k, v in cases.LANGUAGE.items()},
    "limits": {k: script(v) for k, v in cases.LIMITS.items()},
    "decisions": {k: script(v) for k, v in cases.DECISIONS.items()},
    "mcp": {k: transcript(v) for k, v in cases.MCP.items()},
    "config": {
        **{
            k: line_only(configured(v)) if k in SYNTAX_CASES else configured(v)
            for k, v in cases.CONFIG.items()
        },
        "missing file": configured(None),
        "directory": configured(None, (".",)),
        "two arguments": configured(cases.PROVIDER, ("config.toml", "x")),
        "unknown flag": configured(None, ("--zz",)),
        "empty path": configured(None, ("",)),
        "no home": configured(None, ()),
        "empty home": configured(None, (), {"HOME": ""}),
        "home": in_folder(".config", configured(None, (), {"HOME": "{home}"})),
        "xdg": in_folder("xdg", configured(None, (), {"HOME": "/none", "XDG_CONFIG_HOME": "{home}/xdg"})),
        "xdg relative": in_folder(".config", configured(None, (), {"HOME": "{home}", "XDG_CONFIG_HOME": "xdg"})),
        "xdg empty": in_folder(".config", configured(None, (), {"HOME": "{home}", "XDG_CONFIG_HOME": ""})),
    },
    "network": {
        "tls 1.2": reaches(tls=ssl.TLSVersion.TLSv1_2),
        "tls 1.3": reaches(tls=ssl.TLSVersion.TLSv1_3),
        "expired": reaches("expired"),
        "wrong host": reaches("wronghost"),
        "unknown authority": reaches(trust=False),
        "by address": reaches(host="127.0.0.1"),
        "refused": refused,
        "unresolvable": reaches(host="nowhere.invalid"),
        "proxy": reaches(env=PROXY),
        "proxy lower case": reaches(env={"https_proxy": PROXY["HTTPS_PROXY"]}),
        "proxy for all": reaches(env={"ALL_PROXY": PROXY["HTTPS_PROXY"]}),
        "proxy for http only": reaches(env={"HTTP_PROXY": BAD_PROXY["HTTPS_PROXY"]}),
        "proxy without scheme": reaches(env={"HTTPS_PROXY": "127.0.0.1:{proxy}"}),
        "proxy with password": reaches(env={"HTTPS_PROXY": "http://us%40er:pa%3Ass@127.0.0.1:{proxy}"}),
        "proxy refuses": reaches(host="refused.test", env=PROXY),
        "proxy down": reaches(env=BAD_PROXY),
        "no proxy": reaches(env={**BAD_PROXY, "NO_PROXY": "other.test, localhost"}),
        "no proxy lower case": reaches(env={**BAD_PROXY, "no_proxy": "localhost"}),
        "no proxy star": reaches(env={**BAD_PROXY, "NO_PROXY": "*"}),
        "no proxy other": reaches(env={**PROXY, "NO_PROXY": "other.test,ocalhost"}),
        "no proxy network": reaches(host="127.0.0.1", env={**BAD_PROXY, "NO_PROXY": "127.0.0.0/8"}),
        "empty proxy": reaches(env={"HTTPS_PROXY": ""}),
        "eight at once": limited_requests,
        "connection reused": reuses("a", "b", "c", "d"),
        "connection reused, tls 1.2": reuses("a", "b", "c", tls=ssl.TLSVersion.TLSv1_2),
        "connection reused, chunked": reuses({"chunked": True}, "b", {"chunked": True}, "d"),
        "connection reused, large": reuses({"pad": 200000}, "b", {"pad": 200000}, "d"),
        "connection reused, proxy": reuses("a", "b", "c", env=PROXY),
        "connection closed when idle": reuses("a", {"hangup": True}, "c", "d"),
        "connection close asked": reuses({"headers": {"connection": "close"}}, "b", "c"),
        "connection with extra bytes": reuses({"trail": 5}, "b", "c"),
        "connection cut": reuses("a", {"missing": 5}, "c", "d"),
        "connection after bad answer": reuses({"raw": "nope"}, "b", "c"),
        "connection after too much": reuses({"pad": 20000000}, "b", "c"),
    },
    "lifecycle": {
        "worker crash": crash,
        "parent killed": orphan,
        "cancel kills": cancel_kills,
        "many executions": many,
        "confinement": confinement,
        "self-test": selftest,
    },
}
ALONE = {"many executions", "eight at once"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suites", nargs="*", help=f"any of {', '.join(SUITES)}; default all")
    parser.add_argument("--reference", default=os.environ.get("REFERENCE"))
    parser.add_argument("--candidate", default=os.environ.get("CANDIDATE"))
    parser.add_argument("-k", default="", help="only cases containing this text")
    parser.add_argument("--show", action="store_true", help="print the reference's results")
    options = parser.parse_args()
    chosen = [s for s in options.suites if s != "all"] or list(SUITES)
    jobs = [
        (suite, name, case)
        for suite in chosen
        for name, case in SUITES[suite].items()
        if options.k in name
    ]
    started = time.time()
    failures = 0
    with tempfile.TemporaryDirectory() as folder:
        root = pathlib.Path(folder)
        (root / "certificates").mkdir()
        certificates = mock.make_certificates(root / "certificates")

        def attempt(binary, side, index, case):
            home = root / side / str(index)
            home.mkdir(parents=True)
            try:
                return case(str(binary), home, certificates)
            except Exception as error:
                return {"harness error": repr(error)}

        def compare(job):
            index, (_, _, case) = job
            return [
                attempt(options.reference, "reference", index, case),
                attempt(options.candidate, "candidate", index, case),
            ]

        def report(job, results):
            _, (suite, name, _) = job
            expected, actual = (json.dumps(r, indent=1, ensure_ascii=False) for r in results)
            if options.show:
                print(f"{suite}/{name}: {expected[:3000]}")
            if expected == actual and "harness error" not in results[0]:
                return 0
            print(f"DIFFERENT {suite}/{name}")
            for line in difflib.unified_diff(
                expected.splitlines(), actual.splitlines(), "reference", "candidate", lineterm="", n=0
            ):
                print("   ", line[:1200])
            return 1

        numbered = list(enumerate(jobs))
        together = [j for j in numbered if j[1][1] not in ALONE]
        width = max(2, min(8, (os.cpu_count() or 2) // 3))
        with concurrent.futures.ThreadPoolExecutor(width) as pool:
            for job, results in zip(together, pool.map(compare, together)):
                failures += report(job, results)
        for job in numbered:
            if job[1][1] in ALONE:
                failures += report(job, compare(job))
    print(f"{len(jobs) - failures} of {len(jobs)} cases match in {time.time() - started:.0f}s")
    sys.exit(1 if failures or not jobs else 0)


if __name__ == "__main__":
    main()
