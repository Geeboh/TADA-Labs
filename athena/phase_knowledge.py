"""Private institutional inventory and conservative knowledge matching.

These projections read immutable Git objects and the observer's read-only
ledger snapshot. They do not register labs, mutate research or admit transfers.
"""
from collections import Counter, defaultdict
from hashlib import sha1, sha256
from itertools import islice
import json
import math
import re
import sqlite3
import subprocess
import time

from . import research, synthesis, workspace

SCHEMA = "athena-applicability-1"
_MAX_BLOB = 1 << 20
_MAX_BATCH = 8 << 20
_SAMPLE = 64
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_DIRECTION = re.compile(r"(?:IDEA-059[A-P]|IDEA-034[A-P]|IDEA-042(?:[A-Z]|-A[A-P])|FRA-01[A-Z]|F01-(?:[A-Z]|A[A-V])|(?:CE|ASI|ER)-0[1-8]|(?:BIT|RAD|NUM)-(?:0[1-9]|1[0-5])|CON-(?:0[1-9]|1[0-6])|URO-(?:0[1-9]|[1-9][0-9]|1[0-3][0-9]|140))\Z")
_BRANCHES = {"fra": "research/fra-01", "tessera": "research/lab-002-tessera", "pages": "gh-pages"}
_SOURCES = {
    "main": ("docs/PROJECT-REGISTRY.md", "athena/portfolio.json", "docs/ATHENA-FURL-RESEARCH.md",
             "docs/ATHENA-NEXT-PHASE.md", "docs/IDEA-059-POLYMORPH.md", "docs/ATHENA-RESEARCH.md", "docs/ATHENA-REPRESENTATION.md", "docs/URO-REGISTER.md",
             "projects/LAB-001/ROADMAP.md", "projects/LAB-002/ROADMAP.md",
             "projects/LAB-003/ROADMAP.md", "projects/LAB-004/ROADMAP.md",
             "projects/LAB-005/ROADMAP.md", "docs/athena-library/register.json"),
    "fra": ("projects/FRA-01/ROADMAP.md", "projects/LAB-F01/ROADMAP.md",
            "projects/LAB-F01/TRANSFER.md", "docs/STD-BDL-01.md"),
    "tessera": ("projects/LAB-002/ROADMAP.md",),
    "pages": ("research.json", "athena/activity.json", "athena/preliminary/register.json",
              "athena/reviewed/register.json"),
}
_ROADMAP_OWNERS = {
    "IDEA-059": "POLYMORPH / ATHENA-RESEARCH", "IDEA-034": "LAB-001", "IDEA-042": "LAB-002", "FRA-01": "FRA-01", "F01-": "LAB-F01",
    **{prefix: "FRA-01 / LAB-F01" for prefix in ("BIT-", "RAD-", "CON-", "NUM-")},
    "URO-": "ATHENA-RESEARCH / FRA-01",
    "CE-": "LAB-F01 / FRA-01", "ASI-": "LAB-004 / ATHENA-RESEARCH", "ER-": "LAB-F01 / LAB-003",
}


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _git(root, *args, data=None):
    # Only fixed read-only commands, no worktree mutations, no lazy remote fetch.
    import os
    return subprocess.run(["git", *args], cwd=root, input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True, timeout=4,
                          env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0",
                               "GIT_TERMINAL_PROMPT": "0"}).stdout


def _refs(root):
    installed = root.parent.name == "versions" and _SHA.fullmatch(root.name)
    # Disk-backed installer fixtures and unpacked copies can sit under a
    # checkout. Git must not silently attribute the parent's HEAD to them.
    # A linked worktree has a .git file. Managed runtimes use the exact SHA.
    if not installed and not (root / ".git").exists():
        raise ValueError("Not an inventory source root")
    main = _git(root, "rev-parse", "--verify",
                (root.name if installed else "HEAD")+"^{commit}").decode().strip()
    refs = _git(root, "for-each-ref", "--format=%(refname) %(objectname)",
                *["refs/remotes/origin/"+branch for branch in _BRANCHES.values()],
                *["refs/heads/"+branch for branch in _BRANCHES.values()]).decode().splitlines()
    refs = dict(line.split(" ", 1) for line in refs if " " in line)
    result = {"main": (root.name if installed else "HEAD", main)}
    for key, branch in _BRANCHES.items():
        names = ("refs/remotes/origin/"+branch, "refs/heads/"+branch)
        ref = next((name for name in names if name in refs), names[0])
        result[key] = (ref, refs.get(ref))
    return {k: (ref, rev if isinstance(rev, str) and _SHA.fullmatch(rev) else None)
            for k, (ref, rev) in result.items()}


def _read_sources(root):
    """Bounded immutable object reads, with content integrity verification.

    The source paths are all fixed registry paths. No branch code is imported,
    and no mutable checkout files or public live network resources are read.
    """
    try:
        refs = _refs(root)
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        refs = {k: (None, None) for k in _SOURCES}
    sources = {}
    for key, paths in _SOURCES.items():
        ref, revision = refs[key]
        for path in paths:
            sources[(key, path)] = dict(ref=ref, revision=revision, path=path,
                                        status="unavailable", bytes=None, sha256=None)
    requested = [(k,path) for (k,path), row in sources.items() if row["revision"]]
    data = {}
    if requested:
        try:
            queries = [sources[key]["revision"]+":"+key[1] for key in requested]
            checked = _git(root,"cat-file","--batch-check=%(objectname) %(objecttype) %(objectsize)",
                           data=("\n".join(queries)+"\n").encode()).splitlines()
            if len(checked) != len(requested):
                raise ValueError("incomplete object listing")
            objects = []
            total = 0
            for key, line in zip(requested, checked):
                parts = line.decode().split(" ")
                if len(parts)!=3 or parts[1]!="blob" or not _SHA.fullmatch(parts[0]) or not parts[2].isdigit():
                    continue
                size = int(parts[2])
                if size>_MAX_BLOB or total+size>_MAX_BATCH:
                    sources[key]["status"] = "outside bounded inventory size"
                    continue
                objects.append((key, parts[0], size))
                total += size
            if objects:
                batch = _git(root,"cat-file","--batch",data=("".join(oid+"\n" for _,oid,_ in objects)).encode())
                pos = 0
                for key, oid, size in objects:
                    end = batch.index(b"\n", pos)
                    if batch[pos:end] != f"{oid} blob {size}".encode():
                        raise ValueError("unexpected object identity")
                    item = batch[end+1:end+1+size]
                    header = f"blob {size}\0".encode()
                    hashed = (sha1 if len(oid)==40 else sha256)(header+item).hexdigest()
                    if len(item)!=size or hashed!=oid or batch[end+size+1:end+size+2]!=b"\n":
                        raise ValueError("object hash differs")
                    pos = end+size+2
                    sources[key].update(status="captured", bytes=size, sha256=sha256(item).hexdigest())
                    data[key] = item
                if pos!=len(batch):
                    raise ValueError("unexpected object output")
        except (OSError, ValueError, IndexError, UnicodeError, subprocess.SubprocessError):
            # Fail closed, never silently substitute another source or claim an
            # incomplete/inconsistent capture as current.
            data = {}
            for row in sources.values():
                if row["status"]=="captured":
                    row.update(status="capture failed", bytes=None, sha256=None)
    try:
        after = _refs(root)
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        after = {}
    for key, row in sources.items():
        if key in data and after.get(key[0])!=refs[key[0]]:
            row["status"] = "captured immutable revision; ref changed during observation"
    return sources, data


def _table(blob):
    for line in blob.decode("utf-8", "replace").splitlines():
        if line.startswith("|") and line.endswith("|"):
            yield [x.strip().replace("**", "") for x in line[1:-1].split("|")]


def _object(blob):
    try:
        item = json.loads(blob)
        return item if isinstance(item, dict) else {}
    except (ValueError, UnicodeError, RecursionError):
        return {}


def _source(row):
    return {key: row.get(key) for key in ("ref", "revision", "path", "sha256")}


def _kind(identity):
    if identity.startswith(("URO-", "BIT-", "RAD-", "CON-", "NUM-")):
        return "representation work package"
    return "coordination" if identity.startswith(("CE-","ASI-","ER-")) else "original research ID"


def inventory(base, db=None, *, root=None, captured=None):
    """Generated private index; original authoritative records remain separate."""
    root = workspace.ROOT if root is None else root
    sources, data = _read_sources(root) if captured is None else captured
    if db is None:
        specs = dict(workspace.PORTFOLIO)
        live = {}
    else:
        specs = workspace.portfolio(db)
        live = {lab: dict(enabled=bool(enabled), paused=bool(paused), blocked=bool(blocked),
                          revision=revision or None)
                for lab,enabled,paused,blocked,revision in db.execute(
                    "SELECT lab,enabled,paused,blocked,revision FROM labs")}
    programmes = {}
    for lab, spec in specs.items():
        state = live.get(lab)
        programmes[lab] = dict(id=lab,name=spec["name"],programme=spec["programme"],
            mode=spec["mode"],branch=spec["branch"],runtime=state,source_id=None,
            approval=None,implementation=None,evidence=None,review=None,
            recipient_status=None,production_admitted=None,dependency=None,
            blocker="Runtime not observed" if db is None else
                    "Blocked; inspect local controls" if state and state["blocked"] else None,
            next_action=None,sources=[])
    for row in _table(data.get(("main","docs/PROJECT-REGISTRY.md"),b"")):
        if len(row)>=3 and (row[0] in programmes or re.fullmatch(r"[A-Z][A-Z0-9*-]{2,24}",row[0])):
            key = row[0]
            entry = programmes.setdefault(key,dict(id=key,name=key,runtime=live.get(key),
                mode=None,branch=None,approval=None,implementation=None,evidence=None,review=None,
                recipient_status=None,production_admitted=None,dependency=None,blocker=None,next_action=None,sources=[]))
            if len(row)==5:
                entry.update(source_id=row[1],approval=row[3],evidence=row[4])
                entry["next_action"]="Consult the original approved roadmap and benchmark"
                if key=="LAB-002":
                    entry["dependency"]="LAB-001 handoff condition"
            elif len(row)==3:
                entry.update(programme=row[1],evidence=row[2])
                entry["next_action"]="Consult original programme evidence and disposition"
            entry["sources"].append(_source(sources[("main","docs/PROJECT-REGISTRY.md")]))
    # Preserve institutional and dynamically registered IDs, even if the prose
    # registry or source branch has not been fetched on this installation.
    for lab,name in {"ATHENA":"Director methodology","ATHENA-META":"Institutional learning",
                     "ATHENA-RESEARCH":"Technical research","ATHENA-ENGINEERING":"Operational repair",
                     "EXTRACTION":"Relationship extraction","Documentation":"Discovery documentation"}.items():
        programmes.setdefault(lab,dict(id=lab,name=name,runtime=live.get(lab),mode=None,branch=None,
            approval=None,implementation=None,evidence=None,review=None,recipient_status=None,
            production_admitted=None,dependency=None,blocker="Registry record not captured",next_action=None,sources=[]))
    for lab, entry in programmes.items():
        if lab in specs and ("main","athena/portfolio.json") in data:
            entry["sources"].append(_source(sources[("main","athena/portfolio.json")]))
    directions = {}
    for key, blob in data.items():
        group,path=key
        if not (path.endswith("/ROADMAP.md") or path in ("docs/ATHENA-NEXT-PHASE.md","docs/ATHENA-REPRESENTATION.md","docs/URO-REGISTER.md","docs/IDEA-059-POLYMORPH.md")):
            continue
        for parts in _table(blob):
            if len(parts)<2 or not _DIRECTION.fullmatch(parts[0]):
                continue
            identity=parts[0]
            owner=next(owner for prefix,owner in _ROADMAP_OWNERS.items() if identity.startswith(prefix))
            entry=directions.setdefault(identity,dict(id=identity,owner=owner,records=[],
                kind=_kind(identity),
                production_admitted=None,review=None,recipient_status=None))
            # The exact authored wording remains the evidence and next-action
            # description. It cannot by itself prove implementation or acceptance.
            entry["records"].append(dict(title=parts[1],recorded=parts[2:],source=_source(sources[key])))
    # Advisory external research is namespaced and captured only from the
    # committed intake register. It never enters the trial/public coverage
    # readers or the original direction-ID parser.
    external_key = ("main", "docs/ATHENA-FURL-RESEARCH.md")
    for parts in _table(data.get(external_key, b"")):
        if not parts or not re.fullmatch(r"FURL-[HCP](?:0[1-9]|[1-9][0-9])", parts[0]):
            continue
        if len(parts) != (8 if parts[0].startswith("FURL-H") else 6):
            continue
        identity = parts[0]
        entry = directions.setdefault(identity, dict(id=identity, owner="ATHENA-RESEARCH",
            kind="external research lead", production_admitted=None, review=None,
            recipient_status=None, records=[]))
        entry["records"].append(dict(title=parts[1], recorded=parts[2:],
                                     source=_source(sources[external_key])))
    public = {}
    coverage = None
    for key,blob in data.items():
        group,path=key
        if group=="pages" and path=="research.json":
            record=_object(blob)
            for item in record.get("directions",[]) if isinstance(record.get("directions"),list) else []:
                if not isinstance(item,dict) or not isinstance(item.get("id"),str) or not _DIRECTION.fullmatch(item["id"]):
                    continue
                identity=item["id"]
                owner=next(v for prefix,v in _ROADMAP_OWNERS.items() if identity.startswith(prefix))
                entry=directions.setdefault(identity,dict(id=identity,owner=owner,records=[],
                    kind=_kind(identity),
                    production_admitted=None,review=None,recipient_status=None))
                entry["public"]={k:item.get(k) if isinstance(item.get(k),str) else None for k in ("title","status","level")}
                entry["public"]["source"]=_source(sources[key])
            covered = {k:r["public"].get("status") for k,r in directions.items() if "public" in r}
            if covered:
                coverage=dict(registered=len(covered),recorded_statuses=dict(Counter(v or "unknown" for v in covered.values())),
                              source=_source(sources[key]),
                              limitation="Recorded public direction coverage, including bounded pilots; not qualification")
        elif path.endswith("register.json"):
            record=_object(blob)
            rows=record.get("records")
            if isinstance(rows,list):
                # Trial IDs are catalogued independently of programme IDs.
                public[path]=dict(records=len(rows),identities=[
                    {"id":item["id"],"digest":item.get("digest")} for item in rows if isinstance(item,dict)
                    and isinstance(item.get("id"),str) and 0<len(item["id"])<=120][:500],
                    source=_source(sources[key]),complete_identity_listing=len(rows)<=500)
        elif group=="pages" and path=="athena/activity.json":
            record=_object(blob)
            public[path]=dict(updated=record.get("updated"),reviewed=record.get("reviewed"),
                              preliminary=record.get("preliminary"),source=_source(sources[key]))
    handoffs=[]
    key=("fra","projects/LAB-F01/TRANSFER.md")
    for row in _table(data.get(key,b"")):
        if len(row)==3 and row[0] not in ("Recipient","---"):
            handoffs.append(dict(recipient=row[0],proposal=row[1],revisit=row[2],
                                status="Recorded offer; recipient acceptance not established",source=_source(sources[key])))
    return dict(format=1, generated=time.time(), source_status=list(sources.values()),
                programmes=sorted(programmes.values(),key=lambda x:x["id"]),
                directions=sorted(directions.values(),key=lambda x:x["id"]),
                discovery_collections=public,handoffs=handoffs,public_coverage=coverage,notes=[
                    "Inventory links distinct registers rather than replacing them.",
                    "Captured Git revisions and observed runtime rows are distinct; tracking refs may be stale.",
                    "Recorded titles and status text are source claims, not independently verified qualifications.",
                    "Missing sources, dependencies, review or acceptance remain unknown.",
                    "Private observer output; not a public edition. No ledger or branch mutation."])


def _finite(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def _strings(value):
    if isinstance(value,str):
        return [value] if value else []
    if isinstance(value,(list,tuple)):
        return [v for v in value if isinstance(v,str) and v]
    return []


def _scope(arm):
    contract=arm.get("contract")
    if not isinstance(contract,dict):
        contract={}
    scope=contract.get("domain") or arm.get("scope")
    scope=_strings(scope)
    limits=_strings(contract.get("limits")) + _strings(arm.get("limitations"))
    return ("; ".join(scope) or "The exact synthetic fixture identified by the input digest",limits)


def replay_context(topic, arm, implementation_revision, lab_pin=None):
    """The precise context recorded by a source arm, for candidate matching."""
    domain,_=_scope(arm)
    return dict(topic=topic,protocol=arm.get("protocol"),input_sha256=arm.get("source"),
                implementation_revision=implementation_revision,lab_pin=lab_pin,
                semantics="Exact deterministic synthetic output; "+domain+"; no broader domain inferred")


def applicability_contract(row, topic, decision, *, owner, dependencies=(), counterexamples=(), recipient=None):
    """A versioned, immutable identity for exactly replayable synthetic leads.

    Source validation is required before this constructor (next_phase.compare).
    A successful predicate gives a lead, never proof or recipient admission.
    """
    arms=row.get("arms",[])
    if (not decision.get("supported") or len(arms)!=4 or not isinstance(row.get("id"),str)
            or not isinstance(topic,str) or not isinstance(owner,str)
            or not isinstance(row.get("revision"),str) or not row["revision"]):
        raise ValueError("candidate requires a complete supported source comparison")
    first=arms[0]
    for a in arms:
        if (not isinstance(a,dict) or a.get("checks") is not True
                or any(not isinstance(a.get(k),str) or not _DIGEST.fullmatch(a[k]) for k in ("source","output"))
                or (a.get("source"),a.get("output"),a.get("protocol")) !=
                   (first.get("source"),first.get("output"),first.get("protocol"))):
            raise ValueError("candidate has inconsistent source evidence")
    if [a.get("arm") for a in arms]!=list("ABBA") or not isinstance(first.get("protocol"),str):
        raise ValueError("candidate protocol is incomplete")
    costs=[a.get("cost") for a in arms]
    if any(not isinstance(c,dict) or any(v is not None and not _finite(v) for v in c.values()) for c in costs):
        raise ValueError("candidate costs invalid")
    implementation=row.get("implementation_revision") or row["revision"]
    if not isinstance(implementation,str):
        raise ValueError("candidate implementation revision invalid")
    domain,limits=_scope(first)
    if any(_scope(a)!=(domain,limits) for a in arms):
        raise ValueError("candidate scope changed between arms")
    context=replay_context(topic,first,implementation,row.get("lab_pin"))
    stable=_digest(dict(schema=SCHEMA,context=context,output_sha256=first["output"],owner=owner))
    return dict(schema=SCHEMA,discovery_id="UKR-"+stable, owner=owner,
        original_research_ids=[topic],statement="The recorded comparison passed on its exact synthetic fixture",
        domain=domain,
        preconditions=context,semantic_contract=context["semantics"],
        applicability_predicate={"op":"equal-all","fields":context},
        evidence=dict(id=row["id"],revision=row["revision"],implementation_revision=implementation,output_sha256=first["output"]),
        verification=dict(kind="ABBA source comparison",independent_recipient_required=True,
            replay={"topic":topic,"protocol":first["protocol"],"expected_output":first["output"]}),
        # An unspecified counterexample set stays unknown, not a clean bill of health.
        counterexamples=_strings(counterexamples) or None,
        limits=limits+["Synthetic fixture only","Exact source/implementation identity required",
                "No claim of general applicability or production admission"],
        costs=[dict(arm=a["arm"],**a["cost"]) for a in arms],dependencies=_strings(dependencies),
        candidate_recipients=[recipient] if recipient else [],
        review_state="Source comparison supported; independent recipient review required",
        recipient_status="candidate",production_admitted=False,
        revisit_conditions=["Changed input, semantics, implementation, lab pin, or contradictory evidence",
                            "New recipient oracle and independent counterexamples"])


def applicability_match(contract, context):
    """Only exact, complete context equality admits a lead to a replay queue."""
    if not isinstance(contract,dict) or contract.get("schema")!=SCHEMA or not isinstance(context,dict):
        return False
    predicate=contract.get("applicability_predicate")
    if not isinstance(predicate,dict) or predicate.get("op")!="equal-all":
        return False
    fields=predicate.get("fields")
    names={"topic","protocol","input_sha256","implementation_revision","lab_pin","semantics"}
    if (not isinstance(fields,dict) or set(fields)!=names or not names<=set(context)
            or contract.get("preconditions")!=fields or contract.get("recipient_status") not in ("candidate","reproduced")
            or not isinstance(fields.get("implementation_revision"),str)
            or not _SHA.fullmatch(fields["implementation_revision"])
            or not isinstance(fields.get("input_sha256"),str)
            or not _DIGEST.fullmatch(fields["input_sha256"])):
        return False
    # Confirm the locally generated identity before matching. A checksum
    # establishes self-consistency, not authentication or qualification.
    evidence=contract.get("evidence")
    if (not isinstance(evidence,dict) or evidence.get("implementation_revision")!=fields["implementation_revision"]
            or not isinstance(evidence.get("output_sha256"),str)
            or not _DIGEST.fullmatch(evidence["output_sha256"])
            or not isinstance(contract.get("owner"),str)):
        return False
    # Equality through canonical JSON preserves types (e.g. bool vs int) and
    # rejects non-serialisable/NaN context values.
    try:
        stable="UKR-"+_digest(dict(schema=SCHEMA,context=fields,
                      output_sha256=evidence["output_sha256"],owner=contract["owner"]))
        return stable==contract.get("discovery_id") and _digest(fields)==_digest({k:context[k] for k in names})
    except (ValueError,TypeError,RecursionError):
        return False


def matching_leads(contracts, context, *, limit=16):
    """Find prior leads for a hypothesis without running or accepting them."""
    if type(limit) is not int or not 1<=limit<=64:
        raise ValueError("bounded matching limit required")
    results=[]
    seen=set()
    for item in islice(contracts,128):
        if applicability_match(item,context) and isinstance(item.get("discovery_id"),str) and item["discovery_id"] not in seen:
            seen.add(item["discovery_id"])
            results.append(item)
            if len(results)>=limit:
                break
    return results


def method_sample(db):
    """Recent method outcomes; verified fixed-probe equivalence only.

    Existing synthesis.signature is a digest of 189 fixed byte probes, not
    exhaustive three-byte equivalence. Limit to 64 recent method generations
    by the existing (lab,number) identity index. Never tune admission here.
    """
    counts=Counter()
    signatures=defaultdict(set)
    try:
        rows=db.execute("""SELECT id,number,digest,review,CASE WHEN length(result)<=? THEN result END
                           FROM trials WHERE lab='METHODS' AND state='done'
                           ORDER BY number DESC LIMIT ?""", (_MAX_BLOB,_SAMPLE))
        for identity,number,digest,review,payload in rows:
            counts["observed"]+=1
            try:
                if review=="rejected":
                    counts["rejected"]+=1
                    continue
                if payload is None:
                    raise ValueError("oversized result")
                record=json.loads(payload)
                if (research.digest(record)!=digest or record["lab"]!="METHODS"
                        or record.get("case")!=number or identity!=f"METHODS-{number:05d}"):
                    raise ValueError("unverified result")
                if record["decision"]=="declined":
                    counts["declined"]+=1
                    continue
                if record["decision"]!="admitted":
                    raise ValueError("unknown decision")
                program=record["program"]
                signature=synthesis.signature(program)
                if not any(m.get("program")==program and m.get("signature")==signature
                           for m in record["measurements"]):
                    raise ValueError("missing selected-program witness")
                syntax=tuple(program)
                if signature in signatures:
                    counts["fixed_probe_duplicates"]+=1
                    if syntax not in signatures[signature]:
                        counts["distinct_syntax_same_probe_map"]+=1
                signatures[signature].add(syntax)
                counts["verified_admitted"]+=1
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError):
                counts["unverified"]+=1
    except sqlite3.Error:
        return {"status":"unavailable","scope":"Recent completed METHODS trials"}
    admitted=counts["verified_admitted"]
    return dict(status="sampled",observed=counts["observed"],verified_admitted=admitted,
                declined=counts["declined"],rejected=counts["rejected"],unverified=counts["unverified"],
                probe_count=len(synthesis.PROBES),sample_limit=_SAMPLE,
                distinct_fixed_probe_maps=len(signatures),
                fixed_probe_duplicate_rate=counts["fixed_probe_duplicates"]/admitted if admitted else None,
                distinct_syntax_same_probe_map=counts["distinct_syntax_same_probe_map"],
                semantic_duplication_rate=None,
                limitation="Equality on fixed probes is not exhaustive semantic equivalence.")


def scorecard(history, evidence=(), *, methods=None, observation_time=None):
    """Use the existing institutional analysis; do not repeat its ledger scan."""
    totals=history.get("totals",{})
    def number(key):
        value=totals.get(key)
        return value if _finite(value) else None
    done,accepted,rejected=(number(k) for k in ("done","accepted","rejected"))
    earliest=number("oldest_pending_finished")
    now=time.time() if observation_time is None else observation_time
    oldest_age=now-earliest if _finite(now) and earliest is not None and now>=earliest else None
    known=number("unique_conditions")
    repeated=number("repeated_conditions")
    denominator=known+repeated if known is not None and repeated is not None else None
    # Supported structural savings are heterogeneous metrics. Keep their
    # individual denominators and never add byte, operation and time savings.
    savings=[]
    for entry in islice(evidence,128):
        if not isinstance(entry,dict):
            continue
        verdict=entry.get("decision",{})
        if (isinstance(verdict,dict) and verdict.get("supported") is True
                and _finite(verdict.get("gain")) and verdict["gain"]<=1):
            savings.append(dict(evidence_id=entry.get("evidence_id"),revision=entry.get("revision"),
                                topic=entry.get("topic"),metric=verdict.get("metric"),
                                worst_matched_relative_saving=verdict["gain"]))
    return dict(format=1, history_totals_sha256=_digest(totals), status="observed" if done is not None else "awaiting analysis",
                assignments=done,accepted_trials=accepted,rejected_trials=rejected,
                pending_review=done-accepted-rejected if all(x is not None for x in (done,accepted,rejected))
                                  and accepted+rejected<=done else None,
                distinct_editorial_families=number("findings"),observed_rule_ids=number("rules"),
                distinct_qualified_discoveries=None,qualified_discoveries_per_cpu_hour=None,
                qualified_discoveries_per_joule=None,semantic_duplication_rate=None,
                observed_repeated_condition_rate=repeated/denominator if denominator else None,
                unknown_condition_count=number("unknown_conditions"),methods=methods,
                review_age_seconds=oldest_age,recipient_replay_time_seconds=None,
                completed_cross_lab_transfers=number("transfers"),verified_cross_project_reuse=None,
                useful_negative_trials=number("salvaged"),negative_trials=number("negative"),
                slot_seconds=number("slot_seconds"),contention_seconds_by_department=None,
                verified_recovery_rate=None,domain_coverage=None,measured_structural_savings=savings,
                notes=["Accepted trials are not necessarily distinct qualified discoveries.",
                       "Repeated input conditions include intentional independent replications.",
                       "Slot-seconds are allocated wall time, not measured CPU-seconds.",
                       "Review age, when supplied, is oldest pending completed trial age; unmeasured metrics remain unknown.",
                       "No weighted score and no relaxation of admission requirements."])
