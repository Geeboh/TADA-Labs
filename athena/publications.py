"""Reconstruct reviewed and preliminary public editions from synthetic trials."""
import json
import re

from . import editions, fieldwork, frontier, method_checks, methods, research, synthesis, workspace

SEED = workspace.ROOT / "docs" / "athena-library" / "register.json"


def _identity(row, review="accepted"):
    lab, case = row["lab"], row["case"]
    if (type(case) is not int or not 0 <= case < 2**63 or row["review"] != review
            or row["id"] != f"{lab}-{case:05d}" or not re.fullmatch("[a-f0-9]{64}", row["digest"])):
        raise ValueError("invalid public trial")
    return lab, case


def _search(case, recipe):
    """Rebuild a search card from its public decision, never its private search history."""
    generation = case - methods.OFFSET
    program, expression = recipe["program"], recipe["expression"]
    if program is None and expression is None:
        finding = f"Generation {generation} found no new pair that passed both gates."
        cases = [dict(label="Admission", before="Prediction and matched edits", after="Declined",
                      interpretation="No pair qualified for transfer in this search.")]
    else:
        synthesis.validate(program)
        synthesis.validate(expression)
        checks = method_checks.qualify(program, generation)
        if not checks["passed"]:
            raise ValueError("method failed qualification")
        finding = (f"Generation {generation} admitted {' '.join(program)}. "
                   f"Rank edits by {' '.join(expression)}.")
        cases = [dict(label=m["label"], before=f"{m['raw']} B identity", after=f"{m['bytes']} B predicted",
                      interpretation=f"Complete frame size changed by {m['bytes'] - m['raw']:+d} B.")
                 for m in checks["measurements"]]
    return dict(question=methods.QUESTION, finding=finding, cases=cases,
                outcome="Positive" if program else "Negative", next=[],
                why="A predictor changes the cost of an edit. The second formula ranks sites "
                    "for a fixed number of high-bit changes.",
                boundary="These synthetic tests establish neither general savings nor novelty outside the probe set.",
                maths="Read each postfix rule from left to right. L, U and D represent left, upper and "
                      "upper-left bytes for prediction, or column, row and sample for ranking. "
                      "Compare ranked edits with the same number of suffix edits.",
                recipient=", ".join(methods.LABS) if program else methods.LAB,
                transfer="Test on fresh synthetic frames." if program else "Try a fresh search.")


def _record(row, recipe=None, *, review="accepted"):
    """Only validated identifiers, hashes and data-only formulas may affect public prose."""
    lab, case = _identity(row, review)
    if case <= methods.OFFSET:
        if fieldwork.valid(lab):
            result = fieldwork.run(lab, case)
            engine = fieldwork.engine()
        else:
            result = research.investigate(lab, case)
            engine = research.engine()
        if research.digest(result) != row["digest"] or recipe is not None:
            raise ValueError("public evidence differs from replay")
    else:
        engine = methods.engine()
        if set(recipe) != {"program", "expression"}:
            raise ValueError("invalid method recipe")
        if lab == methods.LAB:
            result = _search(case, recipe)
            source = row["result"]["input_sha256"]
            if not re.fullmatch("[a-f0-9]{64}", source):
                raise ValueError("invalid method input identity")
            result["input_sha256"] = source
        else:
            # The parent digest belongs to the private ledger. It affects no measurement.
            result = methods.experiment(lab, case, dict(recipe, digest=None))
    if row["engine"] != engine:
        raise ValueError("incompatible evidence engine")
    revision = row["revision"]
    if not re.fullmatch("[a-f0-9]{40}", revision or ""):
        revision = "unrecorded"
    return dict(id=row["id"], lab=lab, case=case, review=review, digest=row["digest"],
                engine=engine, revision=revision, parent=None, result=result, recipe=recipe)


def _local(db, trial, review):
    row = dict(trial)
    lab, case = _identity(row, review)
    result = json.loads(row.pop("result"))
    if research.digest(result) != row["digest"]:
        raise ValueError("corrupt public evidence")
    recipe = None
    if fieldwork.valid(lab):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='field_labs' AND type='table'").fetchone():
            raise ValueError("missing field register")
        pin = db.execute("SELECT runtime FROM field_labs WHERE lab=?", (lab,)).fetchone()
        if not pin:
            raise ValueError("missing field runtime")
        row["engine"] = pin[0]
    elif case > methods.OFFSET:
        frontier.check(db, lab, case, result)
        row.update(engine=methods.engine(), result=result)
        design = result.get("design") or result
        recipe = dict(program=result["program"], expression=design.get("expression"))
    else:
        row["engine"] = db.execute("SELECT engine FROM director").fetchone()[0]
    return _record(row, recipe, review=review)


def _accepted(db):
    if db is not None:
        for trial in db.execute("""SELECT id, lab, number AS 'case', revision, digest, review, result
                                  FROM trials WHERE state='done' AND review='accepted' ORDER BY id"""):
            yield _local(db, trial, "accepted")


def _render(records, *, reviewed=True):
    files = dict(editions.emit(records.values(), reviewed=reviewed))
    register = json.loads(files["register.json"])
    for row in register["records"]:
        recipe = records[row["id"]]["recipe"]
        if recipe is not None:
            row["recipe"] = recipe
        row["public_sha256"] = research.digest(row)
    files["register.json"] = (research.dump(register) + "\n").encode()
    return files


PRELIMINARY = b'<span class="tag">Preliminary findings</span>'


def preliminary(db, reviewed):
    """A rolling selection only. Never copy HTML or unpublished prose from any source."""
    selected = {}
    if db is not None:
        from . import highlights
        for identity in highlights.selected(db):
            if identity in reviewed:
                continue
            trial = db.execute("""SELECT id, lab, number AS 'case', revision, digest, review, result
                                FROM trials WHERE id=? AND state='done' AND review='pending'""",
                               (identity,)).fetchone()
            if not trial:
                continue
            try:
                row = _local(db, trial, "pending")
            except (KeyError, TypeError, IndexError, ValueError, AttributeError, RecursionError):
                # An unreproducible draft must disappear without blocking other withdrawals.
                continue
            if len(row["result"]["cases"]) >= 2:
                selected[row["id"]] = row
    files = _render(selected, reviewed=False)
    explanation = (b"ATHENA replayed these synthetic trials. Their interpretations still await "
                   b"independent review." if selected else b"No preliminary findings are currently on display.")
    notice = (b'<p class="lede">' + explanation +
              b' <a href="../reviewed/index.html">Browse reviewed findings</a>.</p>')
    for name, data in files.items():
        if name.endswith(".html"):
            label = b'<span class="tag">Internal review</span>'
            if data.count(label) != 1:
                raise ValueError("missing preliminary label")
            files[name] = data.replace(label, PRELIMINARY).replace(b"</h1>", b"</h1>" + notice, 1)
    return files


def _previous(previous):
    """Ignore old markup. Reject any register that cannot be regenerated exactly."""
    records = {}
    if previous:
        data = previous["register.json"]
        for row in json.loads(data)["records"]:
            if row.pop("public_sha256") != research.digest(row) or row["id"] in records:
                raise ValueError("invalid public trial or duplicate identifier")
            records[row["id"]] = _record(row, row.get("recipe"))
        if _render(records)["register.json"] != data:
            raise ValueError("noncanonical public register")
    return records


def export(db, previous: dict[str, bytes]) -> dict[str, bytes]:
    """Union the first reviewed campaign, prior publications and new accepted results."""
    try:
        records = _previous(previous)
        seed = json.loads(SEED.read_bytes())
        if seed["reviewed_only"] is not True:
            raise ValueError("expected the reviewed founding edition")
        for source in (map(_record, seed["records"]), _accepted(db)):
            for row in source:
                # The same synthetic observation can be reproduced at different lab revisions.
                old = records.setdefault(row["id"], row)
                if old["digest"] != row["digest"] or old["recipe"] != row["recipe"]:
                    raise ValueError("conflicting accepted trial identifier")
        return _render(records)
    except (KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        raise ValueError("malformed public or accepted evidence") from exc
