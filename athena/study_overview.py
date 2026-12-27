"""Read-only view of technical research, independent of science worker slots."""
import math
import time

from . import next_phase as phase

_READ_ERRORS = (OSError, ValueError, TypeError, OverflowError, RecursionError)


def _atlas(latest):
    items = []
    for topic, (programme, title, metric, _) in phase.phase_atlas.TOPICS.items():
        item = dict(topic=topic, programme=programme, title=title, metric=metric,
                    atlas=True, latest=None, status="Queued", reason=None)
        items.append(item)
        row = latest.get(topic)
        if row is None:
            continue
        # Only return verified costs and comparison messages. Private study
        # reports, arbitrary recorded errors and fixture details stay local.
        arms = row["arms"]
        checked = phase.compare(topic, arms)
        item["latest"] = row["time"]
        if row.get("implementation_revision", phase.w.ROOT.name) != phase.w.ROOT.name:
            item["status"] = "Incomplete or inconsistent"
            item["reason"] = "Implementation revision mismatch"
            continue
        if "gain" not in checked or checked != row["decision"]:
            item["status"] = "Incomplete or inconsistent"
            item["reason"] = checked["reason"] if "gain" not in checked else "Recorded decision mismatch"
            continue
        item["reason"] = checked["reason"]
        item["values"] = [a["cost"].get(metric, a["work"].get(metric)) for a in arms[:2]]
        item["status"] = "Lower" if checked["gain"] > 0 else "Higher" if checked["gain"] < 0 else "Equal"
    return items


def _progress(base, folder, now, previous):
    # Unversioned progress is only useful inside the session which wrote it.
    marker = base/"dashboard.session"
    if marker.is_symlink() or not marker.is_file():
        return {}
    row = phase.q.read_report(folder/"progress.json") or {}
    stamp, topic, step = row.get("time"), row.get("topic"), row.get("step")
    if (row.get("revision", phase.w.ROOT.name) != phase.w.ROOT.name
            or type(stamp) not in (int, float) or not now-120 <= stamp <= now
            or stamp < marker.stat().st_mtime or stamp <= previous
            or not isinstance(topic, str) or topic not in phase.TOPICS
            or type(step) is not int or not 1 <= step <= 4
            or type(row.get("total")) is not int or row["total"] != 4):
        return {}
    return dict(topic=topic, step=step, total=4, time=stamp)


def _headroom(folder):
    # This is a live eligibility check, never an attempted or failed study.
    try:
        phase.memory_research.resources(folder)
    except RuntimeError as exc:
        return {"Insufficient known memory headroom": "Memory headroom unknown or below 832 MiB",
                "Insufficient scratch space": "Scratch space below 576 MiB"}.get(
                    str(exc), "Resource headroom unavailable")
    except _READ_ERRORS:
        return "Resource headroom unavailable"
    return ""


def _snapshot(base):
    """Validate the same release, comparison identities and progress in both views."""
    folder = base/"next-phase-research"
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Invalid study directory")
    rows = phase.history(base)
    now = time.time()
    current = {}
    for row in rows:
        if not 0 <= row["time"] <= now:
            raise ValueError("Invalid study timestamp")
        if row.get("revision") == phase.w.ROOT.name:
            current.setdefault(row["topic"], row)
    previous = rows[0]["time"] if rows else -1
    return now, previous, current, _progress(base, folder, now, previous)


def detailed(base, pin_status=None):
    """Keep the department's other programmes and the historical study picker."""
    try:
        _, _, current, progress = _snapshot(base)
        report = phase.dashboard(base, pin_status)
    except _READ_ERRORS:
        # An unreadable local study must not break other Intelligence tabs.
        return dict(unavailable=True, agenda=[], progress={}, studies=[], transfers=[])
    atlas = {r["topic"]: r for r in _atlas(current)}
    report["agenda"] = [atlas.get(r["topic"], r) for r in report["agenda"]]
    report["progress"] = progress
    report["revision"] = phase.w.ROOT.name
    # Never send an invalid atlas comparison to the result plot or transfer list.
    # Keep the attempt visible, without modifying a cached or persisted report.
    safe = []
    for row in report["studies"]:
        if row["topic"] in atlas:
            check = phase.compare(row["topic"], row["arms"])
            if ("gain" not in check or check != row["decision"] or
                    row.get("implementation_revision", row.get("revision")) != row.get("revision")):
                row = dict(row, arms=[], decision=dict(supported=False, reason="Incomplete or inconsistent"))
        safe.append(row)
    report["studies"] = safe
    report["transfers"] = [r for r in report["transfers"] if r["topic"] not in atlas
                           or (atlas[r["topic"]].get("values") and atlas[r["topic"]]["latest"] == r["time"])]
    return report


def overview(base):
    """Project current-version results and earliest eligibility, without acquiring locks."""
    revision = phase.w.ROOT.name
    summary = dict(revision=revision, atlas=_atlas({}), progress={}, next_topic=None,
                   next_title="", latest={}, wait_seconds=0, deferred="")
    folder = base/"next-phase-research"
    try:
        now, previous, current, summary["progress"] = _snapshot(base)
        summary["atlas"] = _atlas(current)
        if current:
            last = next(iter(current.values()))
            summary["latest"] = dict(topic=last["topic"], time=last["time"])

        # Preserve the cross-release cooldown. Ask the real scheduler which
        # topic wins when it expires. Only look at daily repeats if none wins.
        ready = max(now, previous + 300) if previous >= 0 else now
        topic = phase.due(base, ready)
        if topic is None:
            pins = {lab for lab in ("LAB-004", "LAB-005") if phase.pin(base, lab)}
            eligible = [k for k in phase.TOPICS if phase.owner_lab(k) in pins | {None}]
            if not all(k in current for k in eligible):
                # A study or pin changed between the snapshot and due().
                raise ValueError("Study state changed")
            ready = max(ready, min(current[k]["time"] for k in eligible) + 86400)
            topic = phase.due(base, ready)
        summary.update(next_topic=topic, next_title=phase.TOPICS[topic][1] if topic else "",
                       wait_seconds=math.ceil(ready-now))
        if topic and ready == now and not summary["progress"]:
            summary["deferred"] = _headroom(folder if folder.is_dir() else base)
    except _READ_ERRORS:
        summary["unavailable"] = True
        summary["deferred"] = "Technical research state unavailable"
    return summary
