"""Single-owner, foreground-only update display. No scientific authority.

The installer retains its own process, locks and deadlines. Only same-terminal
stdout/stderr are captured, and only at the CLI entry point. A relay drains the
pipe independently of the nonblocking terminal and a bounded private log sink.
No child progress message can confirm a lifecycle transition.
"""
from collections import deque
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import select
import stat
import sys
import tempfile
import threading
import time
import unicodedata

import runpy
_render=runpy.run_path(str(Path(__file__).with_name("terminal_progress.py")))
bar,duration=_render["bar"],_render["duration"]

MAX_LOG = 32 << 20
MAX_LINE = 65536
HISTORY_LIMIT = 32768
HISTORY_NAME = "terminal-work-v2.json"
STALE = 8.0
PROGRESS = re.compile(r"^ATHENA · Doctor · (.{1,100}?) ([\d,]{1,25})/([\d,]{1,25}) · (.*)$")
CHECKS = re.compile(r"^ATHENA · ([\d,]{1,25})/([\d,]{1,25}) checks completed · (.*)$")
DRAIN = re.compile(r"^ATHENA · Doctor · Drain · Receipt acknowledgements ([\d,]{1,25}) checked · ([\d.]+)s$")
CHECK_START = re.compile(r"^ATHENA · ([\d,]{1,25}) checks across ")
SUMMARY = re.compile(r"^ATHENA · ([\d,]+) passed · ([\d,]+) skipped · ([\d.]+)s$")
PROOFS = re.compile(r"([\d,]{1,25}) unchanged proofs")
VOLUME = re.compile(r"([\d,.]{1,25}) MiB streamed")
RECENT = re.compile(r"([\d,]{1,25})/s recent")
ALLOWED_ACTIONS = {
    "Release qualification", "Trial evidence", "Direct receipts", "Receipt acknowledgements",
    "Parquet startup segments", "Parquet restore trials", "Parquet restore receipts",
    *(f"Parquet {verb} {kind}" for verb in ("preparation","qualification","activation") for kind in ("trials","receipts")),
    *(f"Offline archive {kind}" for kind in ("trials","receipts")),
}


def number(value):
    return int(value.replace(",", ""))


def safe_text(value, width):
    # Child output is data. Never forward ANSI/OSC, control codes or wide glyphs
    # into the terminal framebuffer. The private log keeps original bytes.
    return "".join(c if c.isprintable() and not unicodedata.combining(c)
                   and unicodedata.east_asian_width(c) not in ("W","F") else "?"
                   for c in str(value))[:width]


def valid_number(value, max_value=1e15):
    return type(value) in (int,float) and math.isfinite(value) and 0<=value<=max_value


def history_path(state,key):
    if not re.fullmatch(r"(?:install|update|rollback|launch):[01]:[01]:[01]",key):
        raise ValueError("Unknown timing shape")
    return Path(state)/HISTORY_NAME.replace(".json","-"+key.replace(":","-")+".json")

def load_history(state, key, stages):
    """Bounded optional history; invalid or inaccessible records are ignored."""
    try:
        fd=os.open(history_path(state,key),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            data=stream.read(HISTORY_LIMIT+1)
        if len(data)>HISTORY_LIMIT:
            return None
        raw=json.loads(data)
        if raw.get("key")!=key or len(raw["stages"])!=stages or not isinstance(raw["stages"],list):
            return None
        for s in raw["stages"]:
            if not valid_number(s["seconds"],86400) or not isinstance(s["actions"],list) or len(s["actions"])>12:
                return None
            for a in s["actions"]:
                if a["label"] not in ALLOWED_ACTIONS:
                    return None
                if not all(valid_number(a[n]) for n in ("seconds","total","reused","mib","reuse_rows","reuse_seconds","new_rows","new_seconds","new_mib")):
                    return None
                if (a["reused"]>a["total"] or a["seconds"]>s["seconds"]+.1
                        or a["reuse_rows"]>a["reused"] or a["new_rows"]>a["total"]-a["reused"]
                        or a["new_mib"]>a["mib"]):
                    return None
            if sum(a["seconds"] for a in s["actions"])>s["seconds"]+.1:
                return None
        return raw["stages"]
    except (OSError,ValueError,TypeError,AttributeError,KeyError,OverflowError,RecursionError):
        return None


def save_history(state,key,stages):
    """Atomic optional record, last successful observation wins, never a gate."""
    try:
        data=json.dumps(dict(key=key,stages=stages),allow_nan=False)
        if len(data)>HISTORY_LIMIT:
            return
        with tempfile.TemporaryDirectory(dir=state) as temp:
            path=Path(temp)/"work"
            path.write_text(data,encoding="ascii")
            os.replace(path,history_path(state,key))
    except (OSError,ValueError,TypeError,OverflowError):
        pass


class Action:
    def __init__(self,label,now):
        self.label=label
        self.started=self.last=now
        self.count=self.reused=0
        self.total=None
        self.mib=0.
        self.recent=None
        self.fresh_streak=0
        self.fresh_tail_rows=0
        self.reuse_rows=self.reuse_seconds=self.new_rows=self.new_seconds=self.new_mib=0.
        self.detail=""
        self.estimated=False

    def sample(self,count,total,now,*,reused=None,mib=None,recent=None,detail="",estimated=False):
        if count<self.count or (total is not None and count>total):
            return
        reused=self.reused if reused is None else reused
        mib=self.mib if mib is None else mib
        if not (valid_number(count) and valid_number(reused) and valid_number(mib) and self.reused<=reused<=count and mib>=self.mib and reused-self.reused<=count-self.count):
            return
        delta=count-self.count
        old=self.count
        elapsed=now-self.last
        if 0<=reused<=count and reused>=self.reused and mib>=self.mib and delta and elapsed>0:
            reused_delta=reused-self.reused
            if reused_delta==0:
                self.fresh_streak+=1
                self.fresh_tail_rows+=delta
            else:
                self.fresh_streak=self.fresh_tail_rows=0
            # Only homogeneous observations identify separate rates. Mixed
            # samples cannot establish exclusive time per class.
            if reused_delta==delta:
                self.reuse_rows+=delta
                self.reuse_seconds+=elapsed
            elif reused_delta==0:
                self.new_rows+=delta
                self.new_seconds+=elapsed
                self.new_mib+=mib-self.mib
        if delta:
            self.recent=recent if recent is not None else delta/elapsed if elapsed>0 else None
            self.last=now
        elif recent is not None and count==0:
            self.recent=recent
        elif old==count:
            self.recent=None
        self.count,self.total,self.reused,self.mib=count,total,reused,mib
        self.detail,self.estimated=detail,estimated

    def profile(self,now):
        if self.label not in ALLOWED_ACTIONS or self.total is None or self.count!=self.total or self.estimated:
            return None
        return dict(label=self.label,seconds=max(0,now-self.started),total=self.total,
                    reused=self.reused,mib=self.mib,reuse_rows=self.reuse_rows,reuse_seconds=self.reuse_seconds,
                    new_rows=self.new_rows,new_seconds=self.new_seconds,new_mib=self.new_mib)

    def eta(self,now,prior=None):
        if self.total is None or self.count>self.total:
            return None,"unknown"
        if self.count==self.total:
            return (None,"snapshot exhausted") if self.estimated else (0,"count complete")
        if now-self.last>STALE:
            return None,"awaiting progress"
        remaining=self.total-self.count
        # A single record (or a handful during first-page setup) is not a
        # representative evidence rate. Keep the ETA unknown until sampled.
        if (self.label.startswith("Parquet qualification") or
                self.label in ("Trial evidence","Direct receipts")) and self.count<min(64,self.total):
            return None,"collecting rate sample"
        # Prior corpus size bounds the *estimated* reusable cohort. It is not
        # proof of unchanged data. After fresh work starts, don't assume the
        # remaining work is all cached. Current and historical pure samples
        # estimate row and payload costs; a mixed sample is never a pure rate.
        if prior and ("trials" in self.label or "receipts" in self.label.lower() or self.label=="Trial evidence") and not self.estimated:
            likely_reused=max(0,min(remaining,min(self.total,prior["total"])-self.count))
            if self.count>self.reused:
                likely_reused=min(likely_reused,round(remaining*self.reused/max(1,self.count)))
            # A sustained fresh run is stronger current evidence than a
            # historical corpus-size prior (especially append-ordered Parquet
            # receipts). Forecast conservatively as fresh until reuse resumes.
            tail=self.fresh_streak>=2 or self.fresh_tail_rows>=1000
            if tail:
                likely_reused=0
            fresh=remaining-likely_reused
            def rate(rows,seconds):
                n,t=getattr(self,rows),getattr(self,seconds)
                if n>0 and t>0:
                    return n/t
                n,t=prior[rows],prior[seconds]
                return n/t if n>0 and t>0 else None
            rr=rate("reuse_rows","reuse_seconds")
            nr=rate("new_rows","new_seconds")
            if tail and self.recent and self.recent>0:
                nr=min(nr,self.recent) if nr else self.recent
            if (not likely_reused or rr) and (not fresh or nr):
                cost=likely_reused/rr if likely_reused else 0
                if fresh:
                    fresh_cost=fresh/nr
                    # Bytes and rows describe overlapping work: use the
                    # greater estimate, never add both for the same cohort.
                    sample=self if self.new_mib>0 and self.new_rows>0 and self.new_seconds>0 else None
                    size=(sample.new_mib/sample.new_rows if sample else
                          prior["new_mib"]/prior["new_rows"] if prior["new_rows"] else 0)
                    throughput=(prior["new_mib"]/prior["new_seconds"] if prior["new_seconds"] and prior["new_mib"] else
                                sample.new_mib/sample.new_seconds if sample else 0)
                    if size and throughput:
                        fresh_cost=max(fresh_cost,fresh*size/throughput)
                    cost+=fresh_cost
                return max(1,math.ceil(cost)),("fresh-tail estimate" if tail else "proof/volume estimate")
            # Insufficient data for a known fresh cohort: do not use fast
            # reused-proof throughput to predict a fresh-data tail.
            return None,"missing cohort rate"
        if self.recent and self.recent>0:
            return max(1,math.ceil(remaining/self.recent)),("recent rate; mix unknown" if not prior and ("trials" in self.label or "receipts" in self.label.lower() or self.label=="Trial evidence") else "recent rate")
        return None,"awaiting progress"


class Model:
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.started=clock()
        self.stage_started=self.started
        self.index=self.total=0
        self.stage_label="Checking prerequisites"
        self.action=Action("Checking prerequisites",self.started)
        self.stages=[]
        self.actions=[]
        self.history=None
        self.fallback=None
        self.complete=False
        self.history_valid=True
        self.last_message=""
        self.last_forecast=None
        # Keep a bounded failure tail independently of the optional file sink.
        # Test identifiers survive even when a long traceback fills the tail.
        self.diagnostic_tail=deque(maxlen=24)
        self.failure_headers=deque(maxlen=4)
        self.qualification=""
        self.coverage=""
        self.install_message=""
        self.dashboard_url=""
        self.safety_notices=[]
        self.receipt_total=None
        self.state=self.key=None

    def _end_action(self,now):
        a=self.action.profile(min(now,self.action.last) if self.action.count==self.action.total else now)
        if a and len(self.actions)<12:
            self.actions.append(a)

    def _end_stage(self,now):
        self._end_action(now)
        self.stages.append(dict(seconds=max(0,now-self.stage_started),actions=self.actions))
        self.actions=[]

    def event(self,data):
        now=self.clock()
        name=data["event"]
        if name=="stage":
            if not self.index<data["index"]<=data["total"]<=20:
                return
            if data["index"]!=self.index+1:
                self.history_valid=False
            if self.index:
                self._end_stage(now)
            self.index,self.total=data["index"],data["total"]
            self.stage_label=data["label"]
            self.stage_started=now
            self.action=Action(self.stage_label,now)
        elif name=="config":
            self.state,self.key=data["state"],data["key"]
            self.history=data.get("history")
            self.fallback=data.get("fallback")
        elif name=="completed":
            if self.index and self.index==self.total and not self.complete:
                self._end_stage(now)
                self.complete=True

    def _sample(self,label,count,total,**kwargs):
        now=self.clock()
        if self.action.label!=label or count<self.action.count:
            self._end_action(now)
            self.action=Action(label,now)
        self.action.sample(count,total,now,**kwargs)

    def feed(self,line):
        if line.strip() and not line.startswith("ATHENA · Waiting for evidence progress ·"):
            self.diagnostic_tail.append(line[:240])
            if line.startswith(("FAIL: ","ERROR: ","ATHENA · Failed check: ")):
                self.failure_headers.append(line[:240])
        now=self.clock()
        match=PROGRESS.fullmatch(line)
        if match and match[1] in ALLOWED_ACTIONS:
            if self.last_message.startswith("ATHENA · Waiting for evidence progress"):
                self.last_message=""
            label,count,total,detail=match.groups()
            count,total=number(count),number(total)
            p,b,r=PROOFS.search(detail),VOLUME.search(detail),RECENT.search(detail)
            if label in ("Direct receipts","Parquet qualification receipts"):
                self.receipt_total=total
            self._sample(label,count,total,reused=number(p[1]) if p else 0,
                         mib=float(b[1].replace(",","")) if b else 0.,
                         recent=number(r[1]) if r else None)
            return
        match=CHECK_START.match(line)
        if match:
            self._sample("Release qualification",0,number(match[1]))
            return
        match=CHECKS.fullmatch(line)
        if match:
            self._sample("Release qualification",number(match[1]),number(match[2]),detail=match[3])
            return
        match=SUMMARY.fullmatch(line)
        if match:
            count=number(match[1])+number(match[2])
            self._sample("Release qualification",count,count)
            self.qualification=line.removeprefix("ATHENA · ")
            return
        match=DRAIN.fullmatch(line)
        if match:
            count=number(match[1])
            total=self.receipt_total if self.receipt_total and count<self.receipt_total else None
            self._sample("Receipt acknowledgements",count,total,estimated=True)
            return
        if line.startswith("ATHENA · Qualification coverage"):
            self.coverage=line.removeprefix("ATHENA · ")
        if line.startswith(("LAN access enabled.","ATHENA · Operational dashboard available","Dashboard already running.")):
            if len(self.safety_notices)<6:
                self.safety_notices.append(line[:500])
        if line.startswith("Installed "):
            self.install_message=line[:500]
        if line.startswith("ATHENA dashboard http"):
            self.dashboard_url=line[:250]
        # Child heartbeat notices remain in the log but must not overwrite
        # a fresh estimate or supply a second, contradictory elapsed clock.
        if line.startswith("ATHENA · Waiting for evidence progress"):
            return
        if line.strip():
            self.last_message=line[:500]

    def estimates(self,now):
        if self.complete:
            return 1.,0,0,"complete"
        stage=self.history[self.index-1] if self.history and 0<self.index<=len(self.history) else None
        prior=None
        offset=None
        if stage:
            for i,a in enumerate(stage["actions"]):
                if i>=len(self.actions) and a["label"]==self.action.label:
                    prior,offset=a,i
                    break
        action_eta,source=self.action.eta(now,prior)
        total_eta=None
        if self.index and self.total:
            if stage and offset is not None and action_eta is not None:
                # Current action replaces its historical cost, rather than
                # adding to it. Unobserved later actions retain prior costs.
                overhead=max(0,stage["seconds"]-sum(a["seconds"] for a in stage["actions"]))
                observed_overhead=max(0,self.action.started-self.stage_started-sum(a["seconds"] for a in self.actions))
                overhead=max(0,overhead-observed_overhead)
                later=sum(a["seconds"] for a in stage["actions"][offset+1:])
                remaining_stage=action_eta+later+overhead
                if action_eta==0:
                    remaining_stage-=max(0,now-self.action.last)
                if remaining_stage>0:
                    total_eta=remaining_stage+sum(s["seconds"] for s in self.history[self.index:])
            elif not prior and (self.history or self.fallback):
                durations=[s["seconds"] for s in self.history] if self.history else self.fallback
                remaining=durations[self.index-1]-(now-self.stage_started)
                if remaining>0 and source!="recent rate; mix unknown" and (self.action.total is None or action_eta is not None):
                    total_eta=max(remaining,action_eta or 0)+sum(durations[self.index:])
        if total_eta is None:
            return None,None,action_eta,source
        total_eta=max(1,math.ceil(total_eta))
        # Elapsed/estimated total is duration-weighted and can be revised
        # downward. Confirmed stage count remains independently monotonic.
        elapsed=max(0,now-self.started)
        return min(.999,elapsed/(elapsed+total_eta)),total_eta,action_eta,source

    def lines(self,columns,rows,log,dropped):
        now=self.clock()
        weighted,eta,action_eta,source=self.estimates(now)
        action=self.action
        stale=False
        # Freeze (do not count down) a like-for-like estimate between sparse
        # evidence page reports. Never reuse another action or corpus estimate.
        identity=(action,action.count,action.total)
        evidence=action.label.startswith("Parquet") or action.label in ("Trial evidence","Direct receipts")
        if evidence and action_eta is not None and action_eta>0:
            self.last_forecast=(identity,weighted,eta,action_eta)
        elif (evidence and source=="awaiting progress" and now-action.last>STALE
              and self.last_forecast and self.last_forecast[0]==identity):
            _,weighted,eta,action_eta=self.last_forecast
            stale=True
            source=f"last estimate · {now-action.last:.0f}s since progress"
        progress=(action.count/action.total if action.total else
                  1. if action.total==0 else None)
        if action.estimated and progress==1:
            progress=None
        if self.complete:
            progress=1.
        w=max(4,min(28,columns-43))
        label="Completed" if self.complete else self.stage_label
        action_label=action.label
        if not self.complete and progress==1 and now-action.last>2:
            action_label="Awaiting stage confirmation"
            progress=None
            action_eta=None
        count=f"{action.count:,}"+ (f"/{'~' if action.estimated else ''}{action.total:,}" if action.total is not None else "")
        lines=[f"ATHENA · {label}",
               f"Action: {action_label}",
               f"Action {bar(progress,w)}  {count}  ETA {duration(action_eta)}"+(" (stale)" if stale else ""),
               f"Total  {bar(weighted,w)}  estimated time-weighted",
               f"Total ETA: {'~' if eta and not self.complete else ''}{duration(eta)}"+(" (stale)" if stale and eta is not None else ""),
               f"{self.total if self.complete else max(0,self.index-1)}/{self.total or '?'} stages confirmed",
               f"Elapsed {duration(now-self.started)} · {source}"]
        if action.total is not None and (action.reused or action.mib):
            lines.append(f"{action.reused:,} unchanged · {action.count-action.reused:,} fresh · {action.mib:,.1f} MiB streamed")
        if action.recent and now-action.last<=STALE:
            lines.append(f"{action.recent:,.0f}/s recent")
        if action.detail:
            lines.append(action.detail)
        if self.qualification:
            lines.append(self.qualification)
        if self.coverage:
            lines.append(self.coverage)
        if evidence and now-action.last>STALE and not self.complete and progress!=1:
            lines.append(f"Waiting for evidence progress · {now-action.last:.0f}s since last confirmed count")
        if self.last_message:
            lines.append(self.last_message)
        lines.append(f"Log: {log}"+(f" · {dropped:,} log bytes omitted" if dropped else ""))
        if rows<9:
            short=[f"ATHENA · {label}",f"{count} · ETA {duration(action_eta)}"+(" (stale)" if stale else ""),
                   f"Total ETA {duration(eta)}"+(" (stale)" if stale and eta is not None else ""),f"{self.total if self.complete else max(0,self.index-1)}/{self.total or chr(63)} stages confirmed"]
            return [safe_text(s,columns-1) for s in short[:max(1,rows-1)]]
        if columns<75:
            # Preserve counts/ETA rather than truncating them on narrow terms.
            lines[2:3]=[f"Action {bar(progress,w)}",f"{count} · ETA {duration(action_eta)}"+(" (stale)" if stale else "")]
        return [safe_text(s,columns-1) for s in lines[:max(1,rows-1)]]


class Capture:
    """Only the main CLI may establish this view; child processes inherit logs.

    Two threads: relay owns the screen/model and never performs log I/O;
    log sink owns its file. Bounded queue and nonblocking TTY writes mean a
    stalled display or log cannot hold lifecycle authority or reset a deadline.
    """
    def __init__(self,terminal,log_fd,log_name):
        self.terminal=terminal
        self.log_fd=log_fd
        self.log_name=log_name
        self.model=Model()
        self.token=("ATHENA-UI-"+secrets.token_hex(16)+" ").encode()
        self.messages=queue.Queue(maxsize=128)
        self.dropped=0
        self.logged=0
        self.stop=threading.Event()
        self.log_stop=threading.Event()
        self.saved=[]
        self.reader=None
        self.relay=None
        self.writer=None
        self.partial=b""
        self.log_error=False
        self.actual_completion=False
        self.config_snapshot=(None,None)
        self.entered=False

    def event(self,event,**data):
        if event=="completed":
            self.actual_completion=True
        try:
            # Single atomic short write preserves ordering with stage logs.
            payload=b"\n"+self.token+json.dumps(dict(event=event,**data),allow_nan=False).encode()+b"\n"
            if len(payload)<=4096:
                fd=os.open("/proc/self/fd/2",os.O_WRONLY|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOCTTY)
                try:
                    os.write(fd,payload)
                finally:
                    os.close(fd)
        except (OSError,ValueError,TypeError,OverflowError):
            pass

    def configure(self,state,key,stages,fallback):
        # History is optional, read once under the same installer owner.
        history=load_history(state,key,stages)
        # Larger records need not travel through the data pipe; an immutable
        # snapshot is assigned once, before the ordered configuration marker.
        self.config_snapshot=(history,fallback)
        self.event("config",state=str(state),key=key)

    def _write_terminal(self,frame):
        try:
            return os.write(self.terminal,frame)==len(frame)
        except (OSError,ValueError):
            pass

    def _log(self,data):
        if not data:
            return
        if self.logged+len(data)>MAX_LOG or self.log_error:
            self.dropped+=len(data)
            return
        try:
            self.messages.put_nowait(data)
            self.logged+=len(data)
        except queue.Full:
            self.dropped+=len(data)

    def _sink(self):
        try:
            with os.fdopen(self.log_fd,"wb",buffering=0) as stream:
                while not self.log_stop.is_set() or not self.messages.empty():
                    try:
                        data=self.messages.get(timeout=.1)
                    except queue.Empty:
                        continue
                    try:
                        if stream.write(data)!=len(data):
                            self.log_error=True
                    except OSError:
                        self.log_error=True
                if self.dropped:
                    stream.write(f"\nATHENA · {self.dropped} log bytes omitted (bounded presentation log)\n".encode())
        except OSError:
            self.log_error=True

    def _line(self,line):
        if line.startswith(self.token):
            try:
                data=json.loads(line[len(self.token):])
                if data["event"]=="config":
                    data["history"],data["fallback"]=self.config_snapshot
                self.model.event(data)
            except (ValueError,TypeError,AttributeError,KeyError,OverflowError,RecursionError):
                pass
            return
        self._log(line+b"\n")
        try:
            self.model.feed(line.decode("utf8","replace").rstrip("\r"))
        except (ValueError,TypeError,OverflowError,RecursionError):
            pass

    def _consume(self,data):
        try:
            self._consume_lines(data)
        except Exception:
            self.partial=b""

    def _consume_lines(self,data):
        self.partial+=data
        while b"\n" in self.partial:
            line,self.partial=self.partial.split(b"\n",1)
            self._line(line)
        if len(self.partial)>MAX_LINE:
            self._log(self.partial)
            self.partial=b""

    def _frame(self):
        try:
            size=os.get_terminal_size(self.terminal)
            columns=max(20,min(240,size.columns or 80))
            rows=max(4,min(30,size.lines or 24))
            lines=self.model.lines(columns,rows,self.log_name,self.dropped)
            # A bounded whole-screen frame, with no cursor-relative scrolling.
            self._write_terminal(("\x1b[H\x1b[2J"+"\r\n".join(lines)).encode("utf8","replace"))
        except Exception:
            pass

    def _read(self):
        os.set_blocking(self.reader,False)
        next_frame=0.
        poller=select.poll()
        poller.register(self.reader,select.POLLIN|select.POLLHUP|select.POLLERR)
        try:
            while not self.stop.is_set():
                ready=poller.poll(100)
                if ready:
                    try:
                        data=os.read(self.reader,65536)
                    except BlockingIOError:
                        continue
                    if not data:
                        break
                    self._consume(data)
                now=time.monotonic()
                if now>=next_frame:
                    self._frame()
                    next_frame=now+.25
            # Drain any already-buffered output on forced teardown. Bound
            # this path even if an unexpected descendant retains a writer.
            for _ in range(32):
                try:
                    data=os.read(self.reader,65536)
                except BlockingIOError:
                    break
                if not data:
                    break
                self._consume(data)
            if self.partial:
                self._line(self.partial)
                self.partial=b""
            self._frame()
        finally:
            os.close(self.reader)
            self.log_stop.set()

    def start(self):
        # All setup is reversible prior to entering lifecycle code.
        sys.stdout.flush()
        sys.stderr.flush()
        self.saved=[os.dup(1),os.dup(2)]
        self.reader,write=os.pipe()
        try:
            self.writer=threading.Thread(target=self._sink,name="athena-ui-log",daemon=True)
            self.relay=threading.Thread(target=self._read,name="athena-ui-relay",daemon=True)
            self.writer.start()
            self.entered=True
            if not self._write_terminal(b"\x1b[?1049h"):
                raise OSError("Terminal display unavailable")
            self.relay.start()
            os.dup2(write,1)
            os.dup2(write,2)
        finally:
            os.close(write)

    def close(self):
        # Restore real descriptors before printing exception or result.
        # Do not wait indefinitely on a descendant, blocked TTY or log device.
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError,ValueError):
            pass
        for dest,fd in enumerate(self.saved,1):
            try:
                os.dup2(fd,dest)
            finally:
                os.close(fd)
        self.saved=[]
        if self.relay and self.relay.ident is not None:
            self.relay.join(timeout=.5)
            if self.relay.is_alive():
                self.stop.set()
                self.relay.join(timeout=.5)
        elif self.reader is not None:
            os.close(self.reader)
        self.log_stop.set()
        if self.writer and self.writer.ident is not None:
            self.writer.join(timeout=.5)
        else:
            os.close(self.log_fd)
        # Only a genuine completed() event emitted after ownership release
        # permits a completed observation to be stored. Never mark failure OK.
        if self.relay and not self.relay.is_alive() and self.model.complete and self.model.history_valid and self.model.state:
            # Ignore failed/missing presentation history. Do not block the
            # installer on writing it: the bounded sink already finished.
            t=threading.Thread(target=save_history,args=(self.model.state,self.model.key,self.model.stages),daemon=True)
            try:
                t.start()
                t.join(timeout=.2)
            except RuntimeError:
                pass
        if self.entered:
            for _ in range(4):
                if self._write_terminal(b"\x1b[?1049l"):
                    break
                time.sleep(.025)
        status="Completed · 100% · ETA 0s" if self.actual_completion else "Display ended (see diagnostic log and exit status)"
        notice=f"ATHENA · {status}\r\nATHENA · Log: {self.log_name}"
        if self.dropped or self.log_error or (self.writer and self.writer.is_alive()):
            notice+=" (log may be incomplete)"
        self._write_terminal((safe_text(notice.split("\r\n")[0],240)+"\r\n"+
                              safe_text(notice.split("\r\n")[1],240)+"\r\n").encode("utf8","replace"))
        for line in (*self.model.safety_notices,self.model.install_message,self.model.dashboard_url,self.model.qualification,self.model.coverage,self.model.last_message if not self.actual_completion else ""):
            if line:
                self._write_terminal((safe_text(line,240)+"\r\n").encode("utf8","replace"))
        # A stopped relay owns no live terminal writes; if it failed to exit
        # in the bounded time, leave its descriptor until process exit.
        if not self.actual_completion and self.relay and not self.relay.is_alive():
            # The relay owns these buffers until it exits. Do not read them
            # concurrently or wait for the optional log writer. Output is
            # bounded, sanitized and advisory; the original exit remains.
            tail=list(self.model.diagnostic_tail)
            headers=[line for line in self.model.failure_headers if line not in tail]
            diagnostics=headers+tail
            if diagnostics:
                self._write_terminal(b"ATHENA \xc2\xb7 Recent failure diagnostics:\r\n")
                for line in diagnostics:
                    self._write_terminal((safe_text(line,240)+"\r\n").encode("utf8","replace"))
        if not self.relay or not self.relay.is_alive():
            os.close(self.terminal)


def open_capture():
    """No capture for non-TTY, different redirections or background jobs."""
    if os.environ.get("ATHENA_PROGRESS","").lower()=="plain" or os.environ.get("TERM","") in ("","dumb"):
        return None
    terminal=log_fd=None
    try:
        if not os.isatty(1) or not os.isatty(2):
            return None
        size=os.get_terminal_size(2)
        if 0<size.columns<40 or 0<size.lines<9:
            return None
        a,b=os.fstat(1),os.fstat(2)
        if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):
            return None
        try:
            if os.tcgetpgrp(2)!=os.getpgrp():
                return None
        except OSError:
            pass  # PTY without controlling terminal; still same endpoint.
        terminal=os.open("/proc/self/fd/2",os.O_WRONLY|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOCTTY)
        c=os.fstat(terminal)
        if (b.st_dev,b.st_ino)!=(c.st_dev,c.st_ino):
            os.close(terminal)
            return None
        log_fd,name=tempfile.mkstemp(prefix="athena-update-",suffix=".log")
        return Capture(terminal,log_fd,name)
    except (OSError,ValueError):
        for fd in (terminal,log_fd):
            if fd is not None:
                os.close(fd)
        return None
