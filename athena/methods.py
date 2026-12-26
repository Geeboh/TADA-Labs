"""Develop paired prediction and falsification procedures in the isolated worker."""
from pathlib import Path
import zlib

from . import interventions, method_checks, research, synthesis
from .science import LABS

LAB = "METHODS"
OFFSET = 100_000  # The original finite case space ends below this.
QUESTION = "Can a new reversible predictor and a matched stress test pass qualification?"


def engine():
    files = (__file__, synthesis.__file__, method_checks.__file__, interventions.__file__)
    return research.digest([research.engine(), zlib.ZLIB_RUNTIME_VERSION,
                            *(Path(path).read_text(encoding="utf8") for path in files)])


def develop(number, inputs):
    generation = number - OFFSET
    seen = set(inputs["seen"])
    parents = inputs["parents"]
    finalists = synthesis.invent(generation, seen, [p["program"] for p in parents])
    checks, cases = [], []
    selected = design = None
    for candidate in finalists:
        program = candidate["program"]
        key = synthesis.signature(program)
        if key in seen or key in synthesis.BASELINES or candidate["signature"] != key:
            raise ValueError("duplicate or misidentified predictor")
        seen.add(key)
        verdict = method_checks.qualify(program, generation)
        checks.append(dict(candidate, validation=verdict))
        cases.append(dict(label=" ".join(program), before=f"{candidate['score']} B training",
                          after="Qualified" if verdict["passed"] else "Declined",
                          interpretation=verdict["reason"]))
        if verdict["passed"] is True and selected is None:
            proposal = interventions.design(program, generation, set(inputs["designs"]),
                                            [p["expression"] for p in parents])
            if proposal:
                if proposal["signature"] in inputs["designs"]:
                    raise ValueError("repeated intervention")
                synthesis.validate(proposal["expression"])
                selected, design = candidate, proposal
    if selected:
        reason = "Qualified for independent recipient trials."
        finding = (f"Generation {generation} admitted {' '.join(selected['program'])}. "
                   f"Rank edits by {' '.join(design['expression'])}. {reason}")
    else:
        reason = "No novel pair passed both gates. Try a fresh search."
        finding = f"Generation {generation} tested {len(checks)} predictors. {reason}"
    cases.append(dict(label="Matched stress test", before="Same edit count",
                      after="Qualified" if design else "Declined", interpretation=reason))
    return dict(lab=LAB, case=number, generation=generation, question=QUESTION,
                finding=finding, outcome="Positive" if selected else "Negative",
                why="A predictor can change the cost of an edit. The second formula decides "
                    "where to perturb the sample while holding the number of edits fixed.",
                boundary="Local novelty is measured on fixed probes. Passing these gates "
                         "establishes neither priority nor a general advantage on new data.",
                maths="Postfix byte arithmetic. Use left, upper and diagonal neighbours for "
                      "prediction. For the intervention use column, row and original sample. "
                      "Compare high-bit flips with an equal-length suffix on fresh data.",
                input_sha256=research.digest(inputs), measurements=checks, cases=cases,
                decision="admitted" if selected else "declined", reason=reason,
                program=selected["program"] if selected else None, design=design,
                recipient=", ".join(LABS) if selected else LAB,
                transfer="Test on fresh synthetic frames." if selected else reason, next=[])


def experiment(lab, number, inputs):
    if lab not in LABS:
        raise ValueError("unsupported method recipient")
    generation = number - OFFSET
    program, expression = inputs["program"], inputs["expression"]
    result = method_checks.investigate(lab, number, program, generation)
    method_checks.verify(lab, number, program, generation, result)
    stress = []
    for label, raw, width in method_checks.fixtures(lab, number, generation):
        row = interventions.apply(program, expression, raw, width)
        stress.append(row)
        delta = row["intervention"] - row["control"]
        result["cases"].append(dict(label=label + " · ranked edits",
            before=f"{row['control']} B suffix", after=f"{row['intervention']} B ranked",
            interpretation=f"Flip bit 7 at {row['count']} sites in each arm. "
                           f"The ranked frame costs {delta:+d} B relative to the suffix."))
    result["maths"] += (" Rank by " + " ".join(expression) +
                        " using column, row and sample as L, U and D. Compare against suffix "
                        "edits separately from the primary compression outcome.")
    result.update(stress=stress, expression=expression, method_digest=inputs["digest"])
    return result


def run(lab, number, inputs):
    if number <= OFFSET or inputs["engine"] != engine():
        raise ValueError("wrong method generation or engine")
    return develop(number, inputs) if lab == LAB else experiment(lab, number, inputs)


def verify(lab, number, inputs, result):
    if research.digest(run(lab, number, inputs)) != research.digest(result):
        raise ValueError("method replay differs")
