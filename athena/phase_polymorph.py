"""IDEA-059 POLYMORPH: bounded, passive, explicitly typed synthetic studies.

No artifact is executed, auto-detected, fetched or opened by an OS shell.
The pinned SHA-256 in these fixtures models an independently trusted identity,
not a signature, key distribution mechanism or authenticated production format.
"""
import hashlib
import io
import json
import math
import resource
import time
import zipfile
import zlib

PROFILE = "polymorph-v1"
PREFIX = "IDEA-059"
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")
LIMIT = 1 << 20
BLOCK = 1024
TOPICS = {
    "POLYMORPH-formats": ("POLYMORPH", "Compare passive multi-view representations", "Bs", "FRA-01 / LAB-F01 / URO / TESSERA / FORMLAB / WEAVE"),
    "POLYMORPH-no-overlap": ("POLYMORPH", "Falsify reuse on incompatible small views", "Bs", "FRA-01 / LAB-F01 / LAB-002 / CE / WEAVE / embercache"),
    "POLYMORPH-selective": ("POLYMORPH", "Read a declared view by verified ranges", "touched", "LAB-004 / MAKARA / TADA Pocket / NEXUS / rootweave"),
    "POLYMORPH-progressive": ("POLYMORPH", "Verify base view, interrupt and resume refinement", "touched", "LAB-003 / LAB-004 / TADA Pocket / NEXUS / SISYPHUS / VIGIL"),
    "POLYMORPH-degradation": ("POLYMORPH", "Measure view loss under matched byte corruption", "unrecovered", "ER / PHOENIX / ARGUS / SISYPHUS / LAB-005"),
    "POLYMORPH-describe": ("POLYMORPH", "Authenticated schema and intrinsic exact statistics", "touched", "LAB-001 / LAB-002 / LAB-003 / FORMLAB / TADA Pocket / SCRIBE"),
    "POLYMORPH-discovery": ("POLYMORPH", "Discover equivalent chunks against exhaustive oracle", "compute", "METHODS / EXTRACTION / FRA-01 / LAB-F01 / URO / CE / WEAVE"),
    "POLYMORPH-integrity": ("POLYMORPH", "Reject malformed, corrupted and incompatible views", "compute", "PHOENIX / ARGUS / LAB-005 / NEXUS / ER"),
    "POLYMORPH-portability": ("POLYMORPH", "Offline textual reference representations and version rejection", "Bs", "PHOENIX / ARGUS / TADA Pocket / LAB-005 / FORMLAB / SPECTRE"),
}
# Coordination is not a new lab; only existing managed storage/hardware
# studies use existing verified pins. Other recipients are research leads.
OWNERS = {"POLYMORPH-selective": "LAB-004", "POLYMORPH-integrity": "LAB-005"}
DIRECTIONS = {
    "POLYMORPH-formats": "ABGP", "POLYMORPH-no-overlap": "ABNP",
    "POLYMORPH-selective": "DM", "POLYMORPH-progressive": "DILM",
    "POLYMORPH-degradation": "EIKOP", "POLYMORPH-describe": "GH",
    "POLYMORPH-discovery": "BN", "POLYMORPH-integrity": "EOP",
    "POLYMORPH-portability": "CDEFHJKP",
}
LIMITS = [
    "Generated passive bytes only; no upstream image, executable, polyglot or game asset",
    "Trusted fixture manifest digest is paid (32 bytes); no signature or key-management qualification",
    "Bytes touched are logical in-memory ranges, not network transfer or physical I/O",
    "Python standard library and this reference implementation are shared prerequisites, not self-contained runtimes",
    "No browser, native boot, constrained hardware, real dataset or production admission",
]
CONTRACTS = {t: dict(domain="Frozen generated multi-view corpus, two construction and two held-out cases",
                     semantics=spec[1]+"; exact independent full-view reference; explicit passive types",
                     limits=LIMITS) for t,spec in TOPICS.items()}


def original_ids(topic):
    return [PREFIX+letter for letter in DIRECTIONS[topic]]


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(packed(value))


def fixtures(control=False):
    """Fixed, distinct seeds; no source paths, external dependencies or training."""
    out = {}
    for i in range(4):
        size = 8 if control else BLOCK
        blocks = [hashlib.shake_256(f"polymorph-1/{i}/{j}".encode()).digest(size) for j in range(9)]
        if not control and i % 2 == 0:
            blocks[0] = bytes([i])*size
            blocks[1] = bytes(range(256))*(size//256)
        indices = ((0,1,2),(3,4,5),(6,7,8)) if control else ((0,1,2,3),(0,1,2,4),(0,1,5,4))
        out[("held-out" if i>=2 else "construction")+f"-{i}"] = {
            f"v{k}": tuple(blocks[j] for j in seq) for k,seq in enumerate(indices)}
    return out


def oracle(views):
    return {name:b"".join(chunks) for name,chunks in views.items()}


def encode(views, mode):
    """Explicit index and data-only payload. Whole, separate blocks, or shared.
    Each mode pays the identical schema, view digests and trusted index pin.
    """
    if mode not in ('whole','compressed-copies','indexed','cas','capsule'):
        raise ValueError('Unknown explicit representation')
    body = bytearray()
    records, routes, seen = [], {}, {}
    for name,chunks in sorted(views.items()):
        data = b"".join(chunks)
        segments = (data,) if mode in ("whole", "compressed-copies") else chunks
        ids = []
        for segment in segments:
            key = segment  # exact equality, not just hash match
            if mode in ("cas", "capsule") and key in seen:
                ids.append(seen[key])
                continue
            encoded = zlib.compress(segment,9) if mode in ("compressed-copies","capsule") else segment
            codec = "zlib" if len(encoded)<len(segment) else "raw"
            if codec=="raw":
                encoded = segment
            idx = len(records)
            records.append(dict(off=len(body), n=len(encoded), raw=len(segment), sha=sha(segment), codec=codec))
            body.extend(encoded)
            seen[key]=idx
            ids.append(idx)
        routes[name]=dict(type="bytes",refs=ids,n=len(data),sha=sha(data))
    manifest=packed(dict(version=1,kind="passive-byte-views",entries=records,views=routes))
    return manifest, bytes(body), sha(manifest)


def extent(artifact):
    m,b,_=artifact
    return 4+len(m)+len(b)+32  # u32 index length and pinned binary digest


def _hash(value):
    return isinstance(value,str) and len(value)==64 and all(c in "0123456789abcdef" for c in value)


def _int(value, lo, hi):
    return type(value) is int and lo<=value<=hi


class Reader:
    """Mere bytes, explicit view selection; no path extraction or execution."""
    def __init__(self, artifact, *, cache=False):
        m,self.body,pin=artifact
        if not isinstance(m,bytes) or not isinstance(self.body,bytes):
            raise ValueError('Immutable generated artifact required')
        if len(m)>LIMIT or len(self.body)>LIMIT or not _hash(pin) or sha(m)!=pin:
            raise ValueError("Untrusted or oversized index")
        doc=json.loads(m)
        if (packed(doc)!=m or not isinstance(doc,dict)
                or set(doc)!={"version","kind","entries","views"} or type(doc["version"]) is not int
                or doc["version"]!=1 or doc["kind"]!="passive-byte-views"):
            raise ValueError("Unsupported or ambiguous index")
        self.records,self.views=doc["entries"],doc["views"]
        if (not isinstance(self.records,list) or not 1<=len(self.records)<=64
                or not isinstance(self.views,dict) or not 1<=len(self.views)<=8):
            raise ValueError("Invalid index size")
        pos=0
        for entry in self.records:
            if (not isinstance(entry,dict) or set(entry)!={"off","n","raw","sha","codec"}
                    or not _int(entry["off"],pos,pos) or not _int(entry["n"],1,LIMIT)
                    or not _int(entry["raw"],1,LIMIT) or not _hash(entry["sha"])
                    or entry["codec"] not in ("raw","zlib")):
                raise ValueError("Invalid entry")
            pos+=entry["n"]
            if pos>LIMIT:
                raise ValueError("Invalid payload extent")
        if len(self.body)>pos:
            raise ValueError("Trailing undeclared bytes")
        for name,route in self.views.items():
            if (name not in {f"v{i}" for i in range(8)} or not isinstance(route,dict)
                    or set(route)!={"type","refs","n","sha"} or route["type"]!="bytes"
                    or not isinstance(route["refs"],list) or not 1<=len(route["refs"])<=64
                    or not all(_int(j,0,len(self.records)-1) for j in route["refs"])
                    or not _int(route["n"],1,LIMIT) or not _hash(route["sha"])
                    or sum(self.records[j]["raw"] for j in route["refs"])!=route["n"]):
                raise ValueError("Invalid view")
        self.read=4+len(m)+32
        self.hashes=1
        self.cache={} if cache else None

    def segment(self,j):
        if self.cache is not None and j in self.cache:
            return self.cache[j]
        e=self.records[j]
        payload=self.body[e["off"]:e["off"]+e["n"]]
        self.read+=len(payload)
        if len(payload)!=e["n"]:
            raise ValueError("Missing span")
        if e["codec"]=="zlib":
            obj=zlib.decompressobj()
            try:
                data=obj.decompress(payload,e["raw"]+1)
            except zlib.error as exc:
                raise ValueError("Invalid compressed span") from exc
            if not obj.eof or obj.unconsumed_tail or obj.unused_data:
                raise ValueError("Invalid compressed extent")
        else:
            data=payload
        self.hashes+=1
        if len(data)!=e["raw"] or sha(data)!=e["sha"]:
            raise ValueError("Corrupt span")
        if self.cache is not None:
            self.cache[j]=data
        return data

    def view(self,name):
        if name not in self.views:
            raise ValueError("Unknown interpretation")
        r=self.views[name]
        result=b"".join(self.segment(j) for j in r["refs"])
        self.hashes+=1
        if len(result)!=r["n"] or sha(result)!=r["sha"]:
            raise ValueError("View identity mismatch")
        return result


def zip_size(expected):
    """Conventional ZIP with explicit pinned view manifest; no extractall."""
    stream=io.BytesIO()
    manifest=packed(dict(version=1,kind="passive-zip-views",views={
        k:dict(n=len(v),sha=sha(v)) for k,v in expected.items()}))
    pin=sha(manifest)
    with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as f:
        for k,v in expected.items():
            info=zipfile.ZipInfo(k+".bin")
            info.compress_type=zipfile.ZIP_DEFLATED
            f.writestr(info,v,compresslevel=9)
    with zipfile.ZipFile(stream) as f:
        if (sha(manifest)!=pin or set(f.namelist())!={k+".bin" for k in expected}
                or not all(f.read(k+".bin")==v for k,v in expected.items())):
            raise ValueError("ZIP fixture oracle disagreement")
    return len(stream.getvalue())+4+len(manifest)+32


def checked(reader, expected, name):
    value=reader.view(name)
    if value!=expected[name]:
        raise ValueError("Independent oracle disagreement")
    return value


def compare_formats(views, expected, arm, control):
    sizes={"zip":zip_size(expected)}
    payloads={}
    for mode in ("compressed-copies","whole","indexed","cas","capsule"):
        a=encode(views,mode)
        r=Reader(a,cache=True)
        for k in expected:
            checked(r,expected,k)
        sizes[mode]=extent(a)
        payloads[mode]=len(a[1])
    chosen=("whole" if control else "zip") if arm=="A" else "capsule"
    return dict(stored=sizes[chosen],touched=None,compute=None,
                representations=sizes,payload_bytes=payloads,
                logical_view_bytes=sum(map(len,expected.values())),
                unique_raw_chunk_bytes=sum(map(len,{x for v in views.values() for x in v})),
                selected=chosen)


def selective(views,expected,arm,progressive,timing):
    a=encode(views,"capsule")
    first_start=time.perf_counter()
    r=Reader(a,cache=True)
    # A: full artifact acquired before serving; B: acquire only verified ranges.
    first=None
    if arm=="A":
        wire=len(a[0]).to_bytes(4,"big")+a[0]+a[1]+bytes.fromhex(a[2])
        first=len(io.BytesIO(wire).read())
    checked(r,expected,"v0")
    timing["first_verified_use_seconds"]=time.perf_counter()-first_start
    if first is None:
        first=r.read
    if progressive:
        if arm=="A":
            # First full fetch was interrupted after the first verified use;
            # the full-fetch baseline uses no resumable cache.
            r=Reader(a,cache=True)
            for k in expected:
                checked(r,expected,k)
            total=first+len(io.BytesIO(wire).read())
        else:
            # Create a fresh reader; only the pinned manifest and verified
            # chunks survive. Reverify retained bytes before local cache use.
            resumed=Reader(a,cache=True)
            for j,data in r.cache.items():
                entry=resumed.records[j]
                if len(data)!=entry["raw"] or sha(data)!=entry["sha"]:
                    raise ValueError("Invalid resume cache")
                resumed.cache[j]=data
            index_bytes=resumed.read
            for k in expected:
                checked(resumed,expected,k)
            total=first+resumed.read-index_bytes
    else:
        total=first
    return dict(stored=extent(a),touched=total,compute=None,
                first_verified_use_bytes=first,verified_views=len(expected) if progressive else 1,
                full_retained_control_bytes=extent(a),resume_cached=progressive and arm=="B")


def degradation(views,expected,arm):
    a=encode(views,"whole" if arm=="A" else "capsule")
    for k in expected:
        checked(Reader(a),expected,k)
    lost=valid=0
    m,b,pin=a
    # Identical absolute positions, one-byte flip or truncation at each
    # fixed boundary; no claim for arbitrary corruption or external media.
    for offset in (0,1,7,31):
        damaged=bytearray(b)
        damaged[offset]^=1
        for body in (bytes(damaged),b[:offset]):
            r=Reader((m,body,pin))
            for k in expected:
                try:
                    value=r.view(k)
                except ValueError:
                    lost+=1
                else:
                    if value!=expected[k]:
                        raise ValueError("Silent corruption")
                    valid+=1
    return dict(stored=extent(a),touched=None,compute=None,unrecovered=lost,trials=valid+lost)


def describe(views,expected,arm):
    a=encode(views,"capsule")
    stats={k:[len(v),sum(v),min(v),max(v)] for k,v in expected.items()}
    # The index is independently derived at fixture-generation time.
    meta=packed(dict(version=1,kind="unsigned-byte-statistics",artifact_pin=a[2],statistics=stats))
    pin=sha(meta)
    if arm=="A":
        r=Reader(a,cache=True)
        vals={k:list((len(v),sum(v),min(v),max(v))) for k in expected if (v:=checked(r,expected,k))}
        touched=r.read
        total=extent(a)
    else:
        if sha(meta)!=pin:
            raise ValueError("Invalid statistic index")
        vals=json.loads(meta)["statistics"]
        touched=4+len(meta)+32
        total=extent(a)+touched
    if vals!=stats:
        raise ValueError("Statistic oracle disagreement")
    return dict(stored=total,touched=touched,compute=None,statistics=vals)


def discover(views,expected,arm):
    chunks=[c for v in views.values() for c in v]
    roots=[]; checks=0; table={}
    # Independent exhaustive equivalence reference.
    reference=[next(j for j in range(i+1) if chunks[j]==x) for i,x in enumerate(chunks)]
    for i,x in enumerate(chunks):
        if arm=="A":
            for j,y in enumerate(chunks[:i+1]):
                checks+=1
                if x==y:
                    roots.append(j)
                    break
        else:
            h=sha(x)
            matches=table.setdefault(h,[])
            for j in matches:
                checks+=1
                if chunks[j]==x:
                    roots.append(j)
                    break
            else:
                matches.append(i)
                roots.append(i)
    if roots!=reference:
        raise ValueError("Equivalence oracle disagreement")
    return dict(stored=None,touched=None,compute=checks,classes=roots)


def integrity(views,expected,arm):
    a=encode(views,"capsule")
    r=Reader(a,cache=arm=="B")
    for k in expected:
        checked(r,expected,k)
    hashes=r.hashes
    m,b,pin=a
    doc=json.loads(m)
    altered=dict(doc,version=2)
    wrong_type=dict(doc,kind="active")
    malformed=dict(doc,entries=[dict(doc["entries"][0],off=1)]+doc["entries"][1:])
    rejected=0
    for candidate in ((m+b" ",b,pin),(packed(altered),b,sha(packed(altered))),
                      (packed(wrong_type),b,sha(packed(wrong_type))),
                      (packed(malformed),b,sha(packed(malformed))), (m,b+b"x",pin)):
        try:
            Reader(candidate)
        except ValueError:
            rejected+=1
        else:
            raise ValueError("Invalid index accepted")
    bad=bytearray(b);bad[0]^=1
    for candidate in ((m,bytes(bad),pin),(m,b"",pin)):
        try:
            Reader(candidate).view("v0")
        except ValueError:
            rejected+=1
        else:
            raise ValueError("Invalid view accepted")
    try:
        r.view("undeclared")
    except ValueError:
        rejected+=1
    else:
        raise ValueError("Undeclared view accepted")
    return dict(stored=extent(a),touched=r.read,compute=hashes,rejected=rejected)


def portable_packet(views,arm):
    # Textual data-only reference, not HTML or an embedded executable.
    vals={k:v.hex() for k,v in oracle(views).items()}
    if arm=="A":
        doc=dict(version=1,kind="hex-views",views=vals)
    else:
        unique=[];refs={}
        for k,chunks in views.items():
            refs[k]=[]
            for chunk in chunks:
                s=chunk.hex()
                if s not in unique:
                    unique.append(s)
                refs[k].append(unique.index(s))
        doc=dict(version=1,kind="hex-chunks",chunks=unique,views=refs)
    blob=packed(doc)
    return blob,sha(blob)


def portable_decode(blob,pin):
    if not isinstance(blob,bytes) or len(blob)>LIMIT or sha(blob)!=pin:
        raise ValueError("Reference identity mismatch")
    parsed=json.loads(blob)
    if (not isinstance(parsed,dict) or packed(parsed)!=blob or type(parsed.get("version")) is not int
            or parsed["version"]!=1 or parsed.get("kind") not in ("hex-views","hex-chunks")):
        raise ValueError("Unsupported textual version")
    shared=parsed["kind"]=="hex-chunks"
    if set(parsed)!=({"version","kind","views","chunks"} if shared else {"version","kind","views"}):
        raise ValueError("Unrecognised reference field")
    def valid_hex(v):
        return isinstance(v,str) and 0<len(v)<=LIMIT and len(v)%2==0 and all(c in "0123456789abcdef" for c in v)
    chunks=parsed.get("chunks",[])
    if shared and (not isinstance(chunks,list) or not 1<=len(chunks)<=64 or not all(valid_hex(v) for v in chunks)):
        raise ValueError("Invalid textual chunks")
    views=parsed["views"]
    if not isinstance(views,dict) or not 1<=len(views)<=8:
        raise ValueError("Invalid textual views")
    result={}
    for k,v in views.items():
        if k not in {f"v{i}" for i in range(8)}:
            raise ValueError("Invalid view name")
        if shared:
            if (not isinstance(v,list) or not 1<=len(v)<=64 or not all(_int(j,0,len(chunks)-1) for j in v)
                    or sum(len(chunks[j]) for j in v)>LIMIT):
                raise ValueError("Invalid textual references")
            value="".join(chunks[j] for j in v)
        else:
            value=v
        if not valid_hex(value):
            raise ValueError("Invalid textual data")
        result[k]=bytes.fromhex(value)
    return result


def portability(views,expected,arm):
    blob,pin=portable_packet(views,arm)
    decoded=portable_decode(blob,pin)
    if decoded!=expected:
        raise ValueError("Independent reference disagreement")
    return dict(stored=4+len(blob)+32,touched=len(blob)+36,compute=None,
                format="hex-views" if arm=="A" else "hex-chunks",version=1,views=len(decoded))


def probe(topic,arm):
    if topic not in TOPICS or arm not in ("A","B"):
        raise ValueError("Unknown POLYMORPH comparison")
    wall,cpu=time.perf_counter(),time.process_time()
    corpus=fixtures(topic=="POLYMORPH-no-overlap")
    source={k:{v:[sha(x) for x in cs] for v,cs in vs.items()} for k,vs in corpus.items()}
    output={};details={};timings={}
    for name,views in corpus.items():
        case_start=time.perf_counter()
        timings[name]={}
        expected=oracle(views)
        output[name]={k:sha(v) for k,v in expected.items()}
        if topic in ("POLYMORPH-formats","POLYMORPH-no-overlap"):
            result=compare_formats(views,expected,arm,topic.endswith("no-overlap"))
        elif topic in ("POLYMORPH-selective","POLYMORPH-progressive"):
            result=selective(views,expected,arm,topic.endswith("progressive"),timings[name])
        else:
            fn={"POLYMORPH-degradation":degradation,"POLYMORPH-describe":describe,
                "POLYMORPH-discovery":discover,"POLYMORPH-integrity":integrity,
                "POLYMORPH-portability":portability}[topic]
            result=fn(views,expected,arm)
        details[name]=result
        timings[name]["case_seconds"]=time.perf_counter()-case_start
    cost=dict.fromkeys(COSTS);work={}
    def total(key):
        values=[row[key] for row in details.values()]
        return sum(values) if all(v is not None for v in values) else None
    cost["Bs"]=total("stored")
    for k in ("compute","touched"):
        work[k]=total(k)
    if topic=="POLYMORPH-degradation":
        work["unrecovered"]=total("unrecovered")
        cost["R"]=1-work["unrecovered"]/total("trials")
    cost.update(Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-wall,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol="next-phase-1",profile=PROFILE,topic=topic,arm=arm,
                source=digest(source),output=digest(output),checks=True,contract=CONTRACTS[topic],
                details=details,timings=timings,cost=cost,work=work)


def consistent(topic,arms):
    """Cheap receipt consistency checks; do not replay trials in the writer."""
    try:
        cases={"construction-0","construction-1","held-out-2","held-out-3"}
        for a in arms:
            if (a["topic"]!=topic or a["profile"]!=PROFILE or a["contract"]!=CONTRACTS[topic]
                    or set(a["details"])!=cases or set(a["timings"])!=cases):
                return False
            for timing in a["timings"].values():
                fields={"case_seconds"}
                if topic in ("POLYMORPH-selective","POLYMORPH-progressive"):
                    fields.add("first_verified_use_seconds")
                if (set(timing)!=fields or any(type(v) not in (int,float) or not math.isfinite(v) or v<0
                                               for v in timing.values())):
                    return False
            rows=list(a["details"].values())
            for key,target in (("stored",a["cost"]["Bs"]),("compute",a["work"]["compute"]),
                               ("touched",a["work"]["touched"])):
                values=[r[key] for r in rows]
                if any(v is not None and (type(v) is not int or v<0) for v in values):
                    return False
                if target!=(sum(values) if all(v is not None for v in values) else None):
                    return False
            if topic=="POLYMORPH-degradation":
                if any(r["trials"]!=24 or not _int(r["unrecovered"],0,24) for r in rows):
                    return False
                if a["work"]["unrecovered"]!=sum(r["unrecovered"] for r in rows):
                    return False
                if a["cost"]["R"]!=1-a["work"]["unrecovered"]/96:
                    return False
            elif topic=="POLYMORPH-integrity" and any(r["rejected"]!=8 for r in rows):
                return False
            elif topic in ("POLYMORPH-formats","POLYMORPH-no-overlap"):
                chosen=("zip" if topic=="POLYMORPH-formats" else "whole") if a["arm"]=="A" else "capsule"
                if any(r["selected"]!=chosen or r["stored"]!=r["representations"][chosen]
                       for r in rows):
                    return False
            elif topic in ("POLYMORPH-selective","POLYMORPH-progressive"):
                if any(not _int(r["first_verified_use_bytes"],1,r["touched"]) for r in rows):
                    return False
        if topic in ("POLYMORPH-formats","POLYMORPH-no-overlap"):
            if any(arms[0]["details"][name]["representations"]!=arms[1]["details"][name]["representations"]
                   for name in cases):
                return False
        return all(arms[i][k]==arms[j][k] for i,j in ((0,3),(1,2)) for k in ("source","output","details","work")) and all(
            arms[i]["cost"][k]==arms[j]["cost"][k] for i,j in ((0,3),(1,2)) for k in ("Bs","R"))
    except (KeyError,TypeError,ValueError,AttributeError):
        return False
