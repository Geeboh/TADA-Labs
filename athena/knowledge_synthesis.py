"""STD-KSE-01: bounded advisory relationship index for the existing META census.

One historical-learning executor owns the rolling index. No authority writes,
new database, unbounded join, cross-repository deployment or approval action.
Only a completed census is shown as reconciled; it is not an MVCC snapshot.
"""
from hashlib import sha256
import json
import time

MAX_QUESTIONS = 128
MAX_EXAMPLES = 16
MAX_VIEW = 24
MAX_TRANSFERS = 24
OUTCOMES = ("Positive", "Negative", "Mixed", "Inconclusive")


def _key(value):
    return sha256(json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def blank():
    return dict(questions={}, transfers={}, omitted=0, example_omitted=0,
                transfer_omitted=0, observations=0, started=time.time())


def observe(scan, identity, lab, review, question, outcome, input_digest):
    """Digest-checked packet fields only; exact question text is a lead."""
    index = scan["synthesis"]
    if (review == "rejected" or not isinstance(question, str) or not question
            or outcome not in OUTCOMES):
        return
    index["observations"] += 1
    key = _key(question)
    groups = index["questions"]
    if key not in groups:
        rank = _key([scan["cycle"], key])
        if len(groups) >= MAX_QUESTIONS:
            worst=index.get("cutoff")
            if worst not in groups:
                worst=max(groups,key=lambda k:groups[k]["rank"])
                index["cutoff"]=worst
            if rank >= groups[worst]["rank"]:
                index["omitted"] += 1
                return
            index["omitted"] += groups.pop(worst)["n"]
            index.pop("cutoff",None)
        groups[key] = dict(rank=rank, question=question[:240], n=0, outcomes={},
                           examples={})
    group = groups[key]
    group["n"] += 1
    group["outcomes"][outcome] = group["outcomes"].get(outcome, 0) + 1
    # Keep a deterministic sample per lab/outcome. Prefer independently
    # accepted examples, without treating a digest check as qualification.
    slot = _key([lab, outcome])
    examples = group["examples"]
    example = dict(id=identity, lab=lab, outcome=outcome, review=review,
                   input_sha256=input_digest if isinstance(input_digest, str)
                   and len(input_digest) == 64 and all(c in "0123456789abcdef" for c in input_digest) else None)
    if slot not in examples and len(examples) >= MAX_EXAMPLES:
        index["example_omitted"] += 1
        worst = max(examples)
        if slot >= worst:
            return
        del examples[worst]
    old = examples.get(slot)
    if old is not None and (old["review"] == "accepted", old["id"]) >= (review == "accepted", identity):
        return
    examples[slot] = example


def transfer(scan, row):
    index = scan["synthesis"]
    # Preserve the recorded transfer, including its outcome status. This
    # route is not an assertion that either experiment is valid today.
    key = _key([row["source"], row["target"]])
    items = index["transfers"]
    if len(items) >= MAX_TRANSFERS and key not in items:
        index["transfer_omitted"] += 1
        if key >= max(items):
            return
        del items[max(items)]
    items[key] = dict(source=row["source"], target=row["target"],
                      sender=row["sender"], recipient=row["recipient"],
                      state=row["target_state"], review=row["target_review"])


def _relationship(key, group):
    examples = sorted(group["examples"].values(), key=lambda v: (v["lab"], v["outcome"], v["id"]))
    labs = sorted({v["lab"] for v in examples})
    if len(labs) < 2:
        return None
    contrast = any(a["lab"] != b["lab"] and {a["outcome"], b["outcome"]} == {"Positive", "Negative"}
                   for a in examples for b in examples)
    same_input = any(a["lab"] != b["lab"] and a["input_sha256"]
                     and a["input_sha256"] == b["input_sha256"]
                     for a in examples for b in examples)
    kind = "Contrasting outcomes" if contrast else "Shared research question"
    return dict(id=key, kind=kind, question=group["question"], labs=labs,
                observations=group["n"], outcomes=group["outcomes"], examples=examples,
                shared_input_witness=bool(same_input),
                explanation=("Different labs recorded positive and negative outcomes for this question. "
                             "Compare controls, conditions and protocols to explain the difference."
                             if contrast else "Different labs recorded this question. Compare their assumptions "
                             "and controls before testing whether the methods can be combined."),
                validation="Advisory candidate; no equivalence, causality or transfer established.",
                next_test="Reproduce both source results, then compare matched input and control conditions. "
                          "Test the combined method against both baselines and retain negative results.")


def dashboard(state):
    scan = state["previous"] or state["scan"]
    index = scan.get("synthesis")
    if index is None:
        return dict(status="Awaiting synthesis census")
    links = [link for key, group in index["questions"].items()
             if (link := _relationship(key, group)) is not None]
    links.sort(key=lambda v: (v["kind"] != "Contrasting outcomes", -len(v["labs"]),
                              -v["observations"], v["id"]))
    current = state["scan"]
    step = state.get("last_step", {})
    elapsed = step.get("seconds", 0)
    upper = current["upper"]
    return dict(status="Reconciled rolling pass" if state["previous"] and not index.get("partial")
                else "Partial rolling pass",
                as_of=scan.get("finished"), started=index["started"], cycles=state["cycles"],
                observations=index["observations"], retained_questions=len(index["questions"]),
                omitted=index["omitted"], example_omitted=index["example_omitted"],
                transfer_omitted=index["transfer_omitted"], cross_lab_candidates=len(links),
                relationships=links[:MAX_VIEW], transfers=list(index["transfers"].values()),
                nomination_count=state.get("composite_nominated", 0),
                progress=dict(cursor=current["cursor"], upper=upper,
                              source_index=current["source"],
                              remaining_sequence_span=max(0, upper-current["cursor"]) if upper is not None else None),
                throughput=dict(last_rows=step.get("rows"), last_seconds=step.get("seconds"),
                                last_budget=step.get("budget"), source=step.get("source"),
                                new_sequence_span=max(0,step["source_latest"]-step["source_upper"])
                                if "source_latest" in step else None, rows_per_second=round(step.get("rows",0)/elapsed,2)
                                if elapsed > 0 else None, last_at=step.get("at")),
                boundary="Local, sampled rolling census. Evidence references and review statuses are as observed, "
                         "not live qualification. Sequence span is not a row count. Absence is not negative evidence. "
                         "STD-KTR-01: all recipients must independently qualify and admit changes.")
