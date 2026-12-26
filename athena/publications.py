"""Build the public, accepted-only ATHENA edition without copying a private library."""
import json
import re

from . import editions, frontier, method_checks, methods, research, synthesis, workspace

SEED = workspace.ROOT / "docs" / "athena-library" / "register.json"


def _identity(row):
    lab, case = row["lab"], row["case"]
    if (type(case) is not int or not 0 <= case < 2**63 or row["review"] != "accepted"
            or row["id"] != f"{lab}-{case:05d}" or not re.fullmatch("[a-f0-9]{64}", row["digest"])):
        raise ValueError("invalid accepted trial")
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


def _record(row, recipe=None):
    """Only validated identifiers, hashes and data-only formulas may affect public prose."""
    lab, case = _identity(row)
    if case <= methods.OFFSET:
        result = research.investigate(lab, case)
        if research.digest(result) != row["digest"] or recipe is not None:
            raise ValueError("accepted evidence differs from replay")
        engine = research.engine()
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
    return dict(id=row["id"], lab=lab, case=case, review="accepted", digest=row["digest"],
                engine=engine, revision=revision, parent=None, result=result, recipe=recipe)


def _accepted(db):
    if db is None:
        return
    engine = db.execute("SELECT engine FROM director").fetchone()[0]
    for trial in db.execute("""SELECT id, lab, number AS 'case', revision, digest, review, result
                              FROM trials WHERE state='done' AND review='accepted' ORDER BY id"""):
        row = dict(trial, engine=engine)
        lab, case = _identity(row)
        result = json.loads(row.pop("result"))
        if research.digest(result) != row["digest"]:
            raise ValueError("corrupt accepted evidence")
        recipe = None
        if case > methods.OFFSET:
            frontier.check(db, lab, case, result)
            row.update(engine=methods.engine(), result=result)
            design = result.get("design") or result
            recipe = dict(program=result["program"], expression=design.get("expression"))
        yield _record(row, recipe)


def _render(records):
    files = dict(editions.emit(records.values(), reviewed=True))
    register = json.loads(files["register.json"])
    for row in register["records"]:
        recipe = records[row["id"]]["recipe"]
        if recipe is not None:
            row["recipe"] = recipe
        row["public_sha256"] = research.digest(row)
    files["register.json"] = (research.dump(register) + "\n").encode()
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
