"""Trace-driven, bounded source repairs for pure operational functions.

Only installed code and local templates are compiled. Models select a synthetic
experiment identifier and never supply Python, paths, data or commands.
"""
import ast
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
import time

from . import calibration, instrument, maintenance, performance

_TARGETS = {"athena/calibration.py": (calibration, "evaluate"),
            "athena/instrument.py": (instrument, "_p95"),
            "athena/performance.py": (performance, "_signal")}
_ERRORS = (KeyError, TypeError, OverflowError, IndexError, ZeroDivisionError, ValueError)


def _name(department):
    return "engineering-trace-" + sha256(department.encode()).hexdigest()[:20] + ".json"


def capture(base, department, error):
    """One bounded private record per operation. No locals, arguments or exception messages."""
    try:
        frames = []
        tb = error.__traceback__
        here = Path(__file__).resolve().parent
        while tb:
            code = tb.tb_frame.f_code
            filename = Path(code.co_filename)
            if filename.parent == here and filename.stem.isidentifier() and code.co_name.isidentifier():
                frames.append(dict(path="athena/"+filename.name, function=code.co_name, line=tb.tb_lineno))
            tb = tb.tb_next
        from .resilience import sqlite_code
        data = dict(time=time.time(), frames=frames[-8:],
                    error=type(error).__name__ if type(error) in (*_ERRORS,sqlite3.OperationalError) else "Other")
        code = sqlite_code(error)
        if code:
            data["sqlite_code"] = code
        maintenance.write(base, _name(department), json.dumps(data))
    except (OSError, ValueError, AttributeError, TypeError):
        pass


def report(base, item):
    try:
        data = json.loads(maintenance.read(base, _name(item["lab"])) or "{}")
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, KeyError, RecursionError):
        pass
    return {}


def _target(base, item):
    observed = report(base, item)
    frames = observed.get("frames")
    if (not frames or observed.get("error") not in [t.__name__ for t in _ERRORS]
            or not 0 <= time.time()-observed["time"] <= 7*86400):
        return
    frame = frames[-1]
    path = frame["path"]
    if path in _TARGETS and frame["function"] == _TARGETS[path][1]:
        return path, observed["error"], frame["line"]


def _guards(path):
    """Generate distinct checked guard expressions. Preserve the normal path."""
    if path == "athena/instrument.py":
        valid = "type(x) in (int, float) and 0 <= x <= 1e15"
        yield "valid-series", f"data = [x for x in data if {valid}] if data else []"
        yield "valid-filter", f"data = list(filter(lambda x: {valid}, data)) if data else []"
        yield "guard-fast-path", f"if data and not all({valid} for x in data):\n    data = [x for x in data if {valid}]"
    elif path == "athena/calibration.py":
        fields = "('id', 'lab', 'weight', 'elapsed_ms')"
        for strategy, check in (("required-keys", f"set({fields}).issubset(row)"),
                                ("short-circuit", f"all(name in row for name in {fields})"),
                                ("direct-check", "'id' in row and 'lab' in row and 'weight' in row and 'elapsed_ms' in row")):
            yield strategy, (
                f"if (not isinstance(row, dict) or not ({check})\n"
                "        or type(row['id']) not in (int, str) or type(row['lab']) is not str\n"
                "        or (type(row['elapsed_ms']) is int and row['elapsed_ms'].bit_length() > 1023)):\n"
                "    return dict(report, reason='Invalid or duplicate observation. Retain current reservations.')")
    elif path == "athena/performance.py":
        # An incomplete timing window must not suppress a known rise in failures.
        for strategy, check in (("metric-presence", "key in sample and type(sample[key]) in (int,float)"),
                                ("metric-type", "type(sample.get(key)) in (int,float)"),
                                ("metric-scan", "type(sample.get(key)) is int or type(sample.get(key)) is float")):
            yield strategy, (
                "if (not isinstance(old, dict) or not isinstance(new, dict) or\n"
                f"        not all({check} for sample in (old, new)\n"
                "                for key in ('failures', 'median_ms', 'per_minute', 'p95_ms'))):\n"
                "    if (isinstance(old, dict) and isinstance(new, dict) and\n"
                "            type(old.get('failures')) is int and type(new.get('failures')) is int and\n"
                "            new['failures'] - old['failures'] >= 2):\n"
                "        return 'regression', 'More failures in an incomplete timing window.'\n"
                "    return 'watch', 'Incomplete timing data. Retain current reservations.'")


def _function(path, source):
    return next(node for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef) and node.name == _TARGETS[path][1])


def _variants(path):
    if path not in _TARGETS:
        return
    module, name = _TARGETS[path]
    source = Path(module.__file__).read_text(encoding="utf8")
    node = _function(path, source)
    if "# ATHENA input guard" in ast.get_source_segment(source, node):
        return
    first = node.body[0]
    if module is calibration:
        first = next(n for n in node.body if isinstance(n, ast.For)).body[0]
    lines = source.splitlines(keepends=True)
    i = first.lineno-1
    for strategy, expr in _guards(path):
        guard = "# ATHENA input guard\n" + expr
        inserted = "".join(" "*first.col_offset+line+"\n" for line in guard.splitlines())
        yield strategy, "".join(lines[:i])+inserted+"".join(lines[i:])


def validate(path, source):
    return type(source) is str and any(source == text for _, text in _variants(path))


def _replay(path, source):
    # Compile only the installed target function plus one locally rendered guard.
    module, name = _TARGETS[path]
    trusted = next(text for _, text in _variants(path) if text == source)
    code = ast.Module(body=[_function(path, trusted)], type_ignores=[])
    namespace = vars(module).copy()
    exec(compile(code, "<isolated operational replay>", "exec"), namespace)
    return namespace[name]


def _fixture(path, mode, n):
    """Create fresh inputs and an independently specified rejection contract."""
    if path == "athena/instrument.py":
        bad = {"missing": None, "text": "bad", "mapping": {}}[mode]
        return ([bad, n+1, n, n-1],), lambda x: x == n+1
    if path == "athena/calibration.py":
        rows = [dict(id=i, lab="fixture", weight=2, elapsed_ms=100) for i in range(9)]
        row = rows[n % 9]
        if mode == "identifier":
            row["id"] = []
        elif mode == "overflow":
            row["elapsed_ms"] = 10**(350+n)
        else:
            del row[mode]
        return (rows, {}), lambda x: x["improved"] is False and x["policy"] == {} and "Invalid" in x["reason"]
    old = dict(failures=0, per_minute=10, median_ms=50, p95_ms=120)
    new = dict(old, failures=n % 2)
    sample = old if n % 2 else new
    if mode.startswith("missing-"):
        del sample[mode[8:]]
    else:
        sample[mode] = None
    return (old, new, 1, 1), lambda x: x[0] == "watch"


def _modes(path):
    if path == "athena/instrument.py":
        return ("missing", "text", "mapping")
    if path == "athena/calibration.py":
        return ("identifier","overflow","weight","elapsed_ms","lab","id")
    fields = ("failures","per_minute","p95_ms")
    return fields + tuple("missing-"+key for key in fields)


def _witnesses(path, error, line, held):
    module, name = _TARGETS[path]
    cases = {}
    for mode in _modes(path):
        for n in ((11, 14, 17, 22) if held else (2, 3, 4, 5)):
            args, _ = _fixture(path, mode, n)
            try:
                getattr(module, name)(*args)
            except _ERRORS as exc:
                tb = exc.__traceback__
                while tb.tb_next:
                    tb = tb.tb_next
                if type(exc).__name__ == error and tb.tb_lineno == line:
                    cases[f"{mode}-{n}"] = (mode, n)
    return cases


def _choose(path, cases, ask, held):
    module, name = _TARGETS[path]
    source = Path(module.__file__).read_text(encoding="utf8")
    # Only public installed code and synthetic identifiers enter prompts.
    task = "Independently challenge the input boundary" if held else "Choose a minimal synthetic reproduction"
    prompt = (task + " for the following operational function. Choose one fixture identifier "
              "from this list. Return only a JSON object with key \"case\" and the chosen identifier.\n"
              + json.dumps(list(cases)) + "\n" + ast.get_source_segment(source, _function(path, source)))
    answer = ask(prompt)
    if isinstance(answer, dict) and type(answer.get("case")) is str and answer["case"] in cases:
        return answer["case"]


def _pass(fn, path, case):
    args, check = _fixture(path, *case)
    try:
        return check(fn(*args))
    except _ERRORS:
        return False


def develop(base, item, ask):
    target = _target(base, item)
    if not target:
        return []
    path, error, line = target
    cases = _witnesses(*target, False)
    if not cases or not (key := _choose(path, cases, ask, False)):
        return []
    choices = []
    designs = sorted(_variants(path), key=lambda d: (d[0] in item.get("avoided",()),
                                                    d[0] not in item.get("preferred",())))
    for strategy, source in designs:
        fn = _replay(path, source)
        passed = _pass(fn, path, cases[key])
        choices.append(dict(path=path, strategy=strategy, source=source, baseline=1,
                            score=int(not passed), qualified=passed, variants=1,
                            diagnosis=f"{error} reproduced at {path} line {line} on synthetic input.",
                            fixture="Synthetic malformed input", witness=dict(case=key, error=error, line=line)))
        if len(choices) >= item.get("level",1)+1:
            break
    return choices


def verify(base, item, candidate, ask):
    target = _target(base, item)
    fail = dict(passed=False, reason="Missing or inconsistent independent witness.")
    if not target:
        return fail
    path, error, line = target
    if candidate.get("path") != path or not validate(path, candidate.get("source")):
        return fail
    witness = candidate.get("witness", {})
    training = _witnesses(*target, False)
    key = witness.get("case")
    if key not in training or witness != dict(case=key, error=error, line=line):
        return fail
    held = _witnesses(*target, True)
    if not held or not (challenge := _choose(path, held, ask, True)):
        return fail
    fn = _replay(path, candidate["source"])
    if not all(_pass(fn, path, c) for c in (training[key], held[challenge], *held.values())):
        return fail
    module, name = _TARGETS[path]
    for n in range(1, 25):
        if module is instrument:
            args = (list(range(n)),)
        elif module is calibration:
            args = ([dict(lab="fixture", id=i, weight=2, elapsed_ms=i*120+1) for i in range(n)], {})
        else:
            sample = dict(failures=0, per_minute=10, median_ms=50, p95_ms=120)
            args = (sample, dict(sample, failures=n%4, median_ms=n*50), 2, 2)
        if fn(*args) != getattr(module, name)(*args):
            return fail
    return dict(passed=True, reason="Independent synthetic reproduction and unchanged valid controls.",
                challenge=challenge, controls=24, probes=len(held))
