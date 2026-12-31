"""Read-only, deterministic decision support. No execution or approval authority."""
from copy import deepcopy

COUNT_FIELDS = ("done", "positive", "negative", "findings")
REOPENABLE = ("Denied", "Deferred", "Obsolete", "Expired approval", "Interrupted", "Revision requested")


def history(row):
    """Legacy files retain only their latest state; never fabricate earlier events."""
    if "decision_history" in row:
        return deepcopy(row["decision_history"])
    return [event(row, "Legacy record recovered", row.get("archived", row.get("updated")),
                  "Only this retained record is available; earlier decisions may not be recoverable.")]


def event(row, action, now, note=""):
    # Frozen decision-time context, including a previous paid approval, if any.
    keys = ("status", "revision", "snapshot", "scope", "reason", "settings", "mode",
            "approval", "approved", "detail", "archived", "started", "has_report", "assessment", "previous_archives")
    return dict(action=action, time=now, note=note,
                **{k: deepcopy(row[k]) for k in keys if k in row})


def transition(row, action, now, **changes):
    journal = history(row)
    row.update(changes)
    journal.append(event(row, action, now))
    row["decision_history"] = journal
    return row


def question_topics(snapshot, question):
    # The observer supplements its display shortlist with every tracked question.
    # Exact text matching is a lead, not proof of equivalent protocols.
    history_data = snapshot.get("history", {})
    by_lab = {}
    for t in history_data.get("topics", []) + history_data.get("decision_topics", []):
        if t.get("question") == question:
            by_lab[t["lab"]] = t
    return [by_lab[k] for k in sorted(by_lab)]


def assess(row, snapshot, current):
    scope = row["scope"]
    question = scope["question"]
    peers = question_topics(snapshot, question)
    labs = scope.get("labs", [scope["lab"]])
    matching = [t for t in peers if t["lab"] in labs]
    exact = len(matching) == len(labs)
    counts = {k: sum(t.get(k, 0) for t in matching) for k in COUNT_FIELDS} if exact else None
    delta = {k: counts[k] - scope.get(k, 0) for k in COUNT_FIELDS} if counts else None
    others = [t for t in peers if t["lab"] not in labs]
    coverage = question in snapshot.get("history", {}).get("decision_questions", [])
    # Long questions in the historical observer may have been truncated.
    ambiguous = len(question) >= 300
    eligible = bool(current and exact and not ambiguous)
    if ambiguous:
        label, why = "Inconclusive", "The historical question text may be truncated; exact scope cannot be established."
    elif not exact:
        label, why = "Inconclusive", "No exact current topic match. Absence from a snapshot is not evidence that a question was answered."
    elif delta and any(v<0 for v in delta.values()):
        label, why = "Requires revision", "Recorded evidence decreased or changed; investigate provenance before drawing conclusions."
    elif not current:
        label, why = "Weakened", "The original scope no longer meets the deep-dive screening heuristic; useful science may remain."
    elif delta and (delta["findings"] > 0 or (delta["positive"] > 0 and delta["negative"] > 0)):
        label, why = "Strengthened", "New finding families or contrasting outcomes warrant another look; they do not establish the hypothesis."
    elif others:
        label, why = "Cross-lab lead", "The same recorded question exists in other labs. Compare protocols and controls before inferring a connection."
    else:
        label, why = "Still valuable", "The original scope still meets the screening heuristic."
    return dict(snapshot=snapshot["generated"], label=label, reason=why, eligible=eligible,
                score=current["score"] if eligible else None, counts=counts, delta=delta,
                baseline={k:scope.get(k,0) for k in COUNT_FIELDS},
                current=deepcopy(current) if eligible else None, complete_tracking=coverage,
                peers=[dict(lab=t["lab"], example=t.get("example"),
                            **{k:t.get(k,0) for k in COUNT_FIELDS}) for t in peers],
                recommend=(row["status"] in REOPENABLE and eligible and label in
                           ("Strengthened", "Cross-lab lead", "Still valuable")),
                boundary="Topic aggregates may include rejected trials. Exact question text is not scientific equivalence; no causal, novelty or resource-saving claim is inferred.")


def briefing(row):
    s = row["scope"]
    if row.get("submission"):
        return dict(question=s["question"], plain_english=["Newly submitted research question; no historical evidence is claimed."],
                    motivation=row["reason"], method="One explicitly approved bounded no-tool model session proposes testable hypotheses.",
                    validation="Specify matched controls, negative results, falsifiers, provenance, and independent receiving qualification under STD-KTR-01 and STD-KSE-01.",
                    evidence="Unverified submitted text, not an accepted observation.",
                    limits="No trial or transfer admission, code execution, or production change.",
                    technical=dict(scope=deepcopy(s), resource_policy=deepcopy(row["settings"]),
                                   revision=row["revision"], approval=deepcopy(row.get("approval"))))
    labs = s.get("labs", [s["lab"]])
    cross = len(labs) > 1
    return dict(
        question=s["question"],
        plain_english=[
            "We want to understand why the recorded outcomes differ and whether a more general mathematical explanation can be tested."
            if s.get("positive",0)>=3 and s.get("negative",0)>=3 else
            "We want to see whether the recorded finding families can be explained by a more general mathematical rule.",
            ("Compare the same recorded question across " + ", ".join(labs) + ". Different protocols may explain the differences.")
            if cross else ("Focus on " + str(s["lab"]) + " and its recorded experiments."),
            "Look for a different method rather than repeating the exhausted sweep." if s.get("exhausted") else
            "Look for useful conditions, counterexamples and new ways to test the question.",
            "The output is a proposed investigation, not an experiment or a verified discovery."
        ],
        motivation=row["reason"],
        method="One bounded model session examines the frozen question, topic counts and up to four accepted trial summaries. It proposes mathematical explanations, alternative transforms, controls and falsifiable next experiments.",
        validation="Compare like inputs and protocols, include negative results, state counterexamples and independently verify any proposed experiment through the existing research gates.",
        potential="Better understanding of when a relationship holds or fails; possible reusable research leads. Storage, compute, resilience and novelty benefits are unknown until measured.",
        limits="No tool use, code execution, automatic trial admission, automatic retry, model fallback or production change. Approval authorizes only the selected resource policy.",
        evidence="Recorded aggregate counts are screening signals and may include rejected trials. Accepted examples are loaded at execution. Cross-lab similarity is not proof of transfer.",
        technical=dict(scope=deepcopy(s), resource_policy=deepcopy(row["settings"]), mode=row["mode"],
                       snapshot=row["snapshot"], revision=row["revision"], approval=deepcopy(row.get("approval"))))
