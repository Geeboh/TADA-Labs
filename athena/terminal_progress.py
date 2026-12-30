"""Presentation-only terminal progress; never an authority or heartbeat.

Use fixed, bounded terminal rows; plain logs when redirected. Stage weights
are equal, not time weights. Estimates use observed work, not elapsed budgets.
"""
from functools import wraps
import os
import re
import sys
import time
import textwrap
import unicodedata

_STAGE = "ATHENA_UI_STAGE"
_RECEIPTS = "ATHENA_UI_RECEIPTS"
_COUNT = r"[0-9][0-9,]{0,24}"
_DOCTOR = re.compile(r"^ATHENA · Doctor · (.+?) ("+_COUNT+r")/("+_COUNT+r") · (.*)$")
_DRAIN = re.compile(r"^ATHENA · Doctor · Drain · Receipt acknowledgements ("+_COUNT+r") checked · ([0-9.]+)s$")
_CHECKS = re.compile(r"^ATHENA · ("+_COUNT+r")/("+_COUNT+r") checks completed · (.*)$")
_RECENT = re.compile(r"("+_COUNT+r")/s recent")
_AVG = re.compile(r"("+_COUNT+r")/s avg")


def interactive(stream=None):
    stream = sys.stderr if stream is None else stream
    return (os.environ.get("ATHENA_PROGRESS", "").lower() != "plain"
            and os.environ.get("TERM", "") not in ("", "dumb")
            and stream.isatty())


def stage(index, total):
    os.environ[_STAGE] = f"{index}/{total}"


def _plan():
    try:
        n, total = map(int, os.environ.get(_STAGE, "").split("/"))
        if 1 <= n <= total <= 20:
            return n, total
    except ValueError:
        pass
    return None


def _int(value):
    return int(value.replace(",", ""))


def duration(seconds):
    if seconds is None:
        return "unknown"
    s = max(0, round(seconds))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}h {m:02}m {s:02}s" if h else f"{m:02}m {s:02}s" if m else f"{s}s"


def fraction(count, total):
    if total is None:
        return None
    if total == 0:
        return 1.0 if count == 0 else None
    return count / total if 0 <= count <= total else None


def bar(value, width):
    if value is None:
        return "[" + "·"*width + "]  --%"
    # Do not round an incomplete stage to 100%.
    cells = min(width, int(value * width))
    pct = 100 if value == 1 else min(99, int(100*value))
    return "[" + "█"*cells + "░"*(width-cells) + f"] {pct:3d}%"


def presentation(fn):
    """Optional terminal decoration cannot fail authority work."""
    @wraps(fn)
    def wrapped(self,*args,**kwargs):
        try:
            return fn(self,*args,**kwargs)
        except Exception:
            if not self.decorated:
                raise
            self.enabled=False
            self.rows=0
            if fn.__name__ in ("feed","log") and args:
                try:
                    print(args[0],file=self.stream,flush=True)
                except Exception:
                    pass
    return wrapped


class View:
    def __init__(self, stream=None, *, enabled=None, width=None, clock=time.monotonic):
        self.stream = sys.stderr if stream is None else stream
        self.enabled = interactive(self.stream) if enabled is None else enabled
        self.decorated = self.enabled
        self.last_width = None
        self.width = width
        self.clock = clock
        self.rows = 0
        self.label = None
        self.last_count = 0
        self.last_time = self.started = clock()
        self.receipt_total = None
        self.receipt_estimate = None
        try:
            value = int(os.environ.get(_RECEIPTS, "0"))
            if value > 0:
                self.receipt_estimate = value
        except ValueError:
            pass

    def _columns(self):
        if self.width is not None:
            return self.width
        try:
            return os.get_terminal_size(self.stream.fileno()).columns
        except (OSError, ValueError, AttributeError):
            return 80

    @presentation
    def clear(self):
        if self.rows:
            if self.last_width!=self._columns():
                self.finish()
                return
            self.stream.write("\r\x1b[2K")
            for _ in range(self.rows-1):
                self.stream.write("\x1b[1A\r\x1b[2K")
            self.rows = 0
            self.stream.flush()

    @presentation
    def log(self, line):
        if self.enabled:
            self.clear()
        print(line, file=self.stream, flush=True)

    @presentation
    def update(self, label, count, total, *, recent=None, average=None, detail="",
               part=None, estimated=False, finished=False):
        if not self.enabled:
            return
        now = self.clock()
        if label != self.label or count < self.last_count:
            self.label = label
            self.last_count = 0
            self.last_time = self.started = now
        if recent is None and now > self.last_time and count > self.last_count:
            recent = (count-self.last_count)/(now-self.last_time)
        if recent is None and average is not None:
            recent = average
        if average is None and now > self.started:
            average = count/(now-self.started)
        value = fraction(count,total)
        if estimated and not finished and value == 1:
            value = None
        eta = ((total-count)/recent if value is not None and value < 1 and recent
               else 0 if value == 1 else None)
        if finished:
            value, eta = 1, 0
        # Doctor has two sequential corpus phases. Equal stage weights are
        # labelled as such: these are not bytes or remaining wall-clock time.
        phase = value
        if part is not None:
            phase = (part-1+(value or 0))/2 if (value is not None or part > 1) else None
        plan = _plan()
        overall = phase
        total_note = "operation stages" if part else "current operation"
        if plan:
            stage_index, stages = plan
            # Startup inventory and activation may have further checks. Only
            # the outer installer can announce that the final stage succeeded.
            if label == "Parquet startup segments":
                phase = 0
            overall = (stage_index-1+(phase or 0))/stages
            if overall == 1 and label != "Completed":
                overall = .999
            total_note = f"installer stage {stage_index}/{stages}"
        final_stage = not plan or plan[0] == plan[1]
        final_part = part is None or part == 2
        overall_eta = duration(eta) if final_stage and final_part and not plan else (
            f"~{duration(eta)} + unmeasured later work" if eta is not None and eta > 0 else "later work unknown")
        if finished and final_part and (not plan or label == "Completed"):
            overall_eta = "0s"
        width = self._columns()
        # Terminal escape strings are generated only here, not from child logs.
        # No wrapping: leave a column spare for terminal auto-wrap behaviour.
        # For extremely narrow terminals, consume progress as readable lines
        # rather than leaving partially wrapped ANSI rows.
        if width < 24:
            self.log(f"{label}: {count:,} / {total if total is not None else '?'} · ETA {duration(eta)}")
            self.last_count, self.last_time = count, now
            return
        width = width-1
        w = min(28, max(4, width-32))
        count_text = f"{count:,}" + (f"/{'~' if estimated else ''}{total:,}" if total is not None else "")
        rows = [f"ATHENA · {label}",
                f"Action {bar(value,w)}  {count_text}  ETA {duration(eta)}",
                f"Total  {bar(overall,w)}  {total_note}",
                f"Total ETA: {overall_eta}"]
        stats = []
        if recent is not None:
            stats.append(f"{recent:,.0f}/s recent")
        if average is not None:
            stats.append(f"{average:,.0f}/s avg")
        stats.append(f"{duration(now-self.started)} elapsed")
        if detail:
            stats.append(detail)
        if stats:
            rows.append(" · ".join(stats))
        # Narrow terminals split vital counts/ETA instead of truncating them.
        if len(rows[1]) > width:
            rows[1:2] = [f"Action {bar(value,w)}", f"{count_text} · ETA {duration(eta)}"]
        # Preserve action and total counts on reasonably sized terminals;
        # split long notes rather than letting the terminal wrap live rows.
        safe = ["".join(c if unicodedata.east_asian_width(c) not in ("W","F") else "?"
                        for c in row if c.isprintable() and not unicodedata.combining(c)) for row in rows]
        encoding = getattr(self.stream, "encoding", None) or "utf-8"
        safe = [row.encode(encoding, "replace").decode(encoding) for row in safe]
        safe = [line for row in safe for line in textwrap.wrap(row,width=width,
                break_long_words=True,break_on_hyphens=False) or [""]]
        self.clear()
        self.stream.write("\n".join(safe))
        self.stream.flush()
        self.rows = len(safe)
        self.last_width = width+1
        self.last_count, self.last_time = count, now
        # Retire the live display before subsequent stages/output. A fully
        # completed count is not itself permission to activate anything.
        if finished or (value == 1 and not estimated):
            self.finish()

    @presentation
    def finish(self):
        if self.rows:
            self.stream.write("\n")
            self.stream.flush()
            self.rows = 0

    @presentation
    def feed(self, line):
        """Recognise existing progress protocol; leave all other logs intact."""
        match = _DOCTOR.fullmatch(line)
        if match and match[1] in ("Direct receipts", "Parquet qualification receipts"):
            self.receipt_total = _int(match[3])
        if not self.enabled:
            self.log(line)
            return
        if match:
            label, count, total, detail = match.groups()
            count, total = _int(count), _int(total)
            recent, average = _RECENT.search(detail), _AVG.search(detail)
            part = 1 if label.endswith("trials") or label == "Trial evidence" else (
                2 if label.endswith("receipts") else None)
            # Keep useful evidence/volume and do not display the embedded ETA
            # twice. The underlying log protocol remains unchanged.
            extra = " · ".join(s for s in detail.split(" · ")
                               if "unchanged proofs" in s or "MiB streamed" in s)
            self.update(label,count,total,recent=_int(recent[1]) if recent else None,
                        average=_int(average[1]) if average else None,detail=extra,part=part)
            if not self.enabled:
                self.log(line)
            return
        match = _DRAIN.fullmatch(line)
        if match:
            count = _int(match[1])
            total = self.receipt_estimate if self.receipt_estimate and count < self.receipt_estimate else None
            self.update("Receipt acknowledgements",count,total,estimated=total is not None,
                        average=count/max(.001,float(match[2])))
            if not self.enabled:
                self.log(line)
            return
        if line.startswith("ATHENA · Doctor · Drain · Verified drained authority"):
            self.clear()
            self.log(line)
            return
        match = _CHECKS.fullmatch(line)
        if match:
            self.update("Release qualification",_int(match[1]),_int(match[2]),detail=match[3])
            if not self.enabled:
                self.log(line)
            return
        self.log(line)


# Direct CLI mode is explicitly enabled only for foreground doctor/storage
# commands. Background jobs and piped child progress always remain plain.
_direct = None


def enable_direct():
    global _direct
    _direct = View()


def direct_report(line):
    if _direct is not None and _direct.enabled:
        _direct.feed(line)
    else:
        print(line, file=sys.stderr, flush=True)


def end_direct():
    if _direct is not None:
        _direct.finish()
