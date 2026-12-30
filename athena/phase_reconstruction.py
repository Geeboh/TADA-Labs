"""PCGR / AMPS: finite, offline constraint reconstruction comparisons.

No recovery from an arbitrary digest is claimed. The oracle knows the synthetic
source only for verification; repair sees only declared surviving witnesses.
Counters describe logical work, not instructions, disk traffic or energy.
"""
import hashlib
import itertools
from functools import lru_cache
import json
import math
import resource
import struct
import time
import zlib

PROFILE = "pcgr-amps-v1"
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")
TOPICS = {
    "PCGR-01": ("PCGR", "CRC erasure inversion versus enumeration", "touched", "FRA-01 / SISYPHUS"),
    "PCGR-02": ("PCGR", "Hierarchical digest localisation", "compute", "LAB-004 / PHOENIX"),
    "PCGR-03": ("PCGR", "Intersect multidimensional constraints", "touched", "LAB-001 / LAB-003"),
    "PCGR-04": ("PCGR", "Statistical fingerprint reconstruction", "touched", "FRA-01 / LAB-002"),
    "PCGR-05": ("PCGR", "Progressive uncertainty elimination", "touched", "FRA-01 / LAB-F01"),
    "PCGR-06": ("PCGR", "Adaptive bounded digest-guided candidate search", "touched", "SISYPHUS / PHOENIX"),
    "PCGR-07": ("PCGR", "Repair through exact cross-dataset relationships", "touched", "LAB-001 / LAB-003"),
    "PCGR-08": ("PCGR", "Retrospective recovery using newly applicable rules", "touched", "EXTRACTION / LAB-F01"),
    "PCGR-09": ("PCGR", "Minimum-cost distinguishing reconstruction properties", "Bs", "FRA-01 / LAB-004"),
    "PCGR-10": ("PCGR", "Constraint repair of reversible residual frames", "touched", "LAB-003 / LAB-004"),
    "PCGR-11": ("PCGR", "Information-theoretic recovery boundaries", "touched", "FRA-01 / LAB-F01"),
    "PCGR-12": ("PCGR", "Joint query, storage and recovery cost", "Bs", "LAB-001 / LAB-004"),
    "AMPS-01": ("AMPS", "Cost of fused exact property calculation", "touched", "LAB-001 / CE"),
    "AMPS-02": ("AMPS", "Cost of storing exact properties", "Bs", "FRA-01 / LAB-004"),
    "AMPS-03": ("AMPS", "Marginal and joint distinguishing information", "touched", "FRA-01 / LAB-F01"),
    "AMPS-04": ("AMPS", "Class-specific unique descriptions", "Bs", "LAB-F01 / LAB-003"),
    "AMPS-05": ("AMPS", "Algebraically redundant property elimination", "Bs", "CE / LAB-F01"),
    "AMPS-06": ("AMPS", "Adaptive property frontiers with query and repair constraints", "touched", "LAB-004 / ER"),
}
LIMITS = {
    "PCGR-01": "Known contiguous 12 missing bits in four bytes; sample full 32-bit erasures separately. Intact CRC; rank deficiency or inconsistent systems do not certify repair. CRC is not authentication.",
    "PCGR-02": "Eight 8-byte fixed leaves; one known-to-exist changed leaf or intact fixture. Intact SHA-256 tree, no adversarial guarantee; charge extra hashes and count hashed bytes separately.",
    "PCGR-03": "All four cells in a 2x2 nibble grid unknown; exact row and column sums. Return full solution sets, including ambiguous and inconsistent constraints.",
    "PCGR-04": "Four ordered nibbles, exact min/max/sum/product and sum of squares. Statistical equality does not imply order or identity.",
    "PCGR-05": "Four nibbles, successive independently retained exact properties. Full candidate sets at every stage; no probabilistic constraint may discard a valid candidate.",
    "PCGR-06": "One erased byte with intact interval, modulo residue and SHA-256 witness. Budget exhaustion is incomplete, not unique; test incorrect witnesses and ambiguous weak checks.",
    "PCGR-07": "Paired synthetic byte blocks with declared exact modular offsets, one erased byte and independently retained digest. Drift or a wrong relation must fail; no extrapolation to real correlated data.",
    "PCGR-08": "Archived byte pair with one survivor and unchanged digest; newly applicable exact equality for a declared duplicated-value class. Unsupported class or wrong relation does not grant repair.",
    "PCGR-09": "All ordered pairs of nibbles; fixed field layouts with paid selector byte. Find least stored bytes among the enumerated globally injective property subsets, not a universal optimum.",
    "PCGR-10": "Reversible modular byte differences, one known erased residual and intact sum modulo 256 plus digest; malformed/mismatching witness rejected. No multiple-erasure guarantee.",
    "PCGR-11": "Two nibbles, exact sum, possible multiple matches; duplicate constraints add no information. Even exhaustive search cannot distinguish identical witnesses.",
    "PCGR-12": "Eight rows of eight synthetic bytes; each known single erasure, same exact row-sum query and SHA-256. Charge all data, metadata and independent verification bytes; no multiple-erasure guarantee.",
    "AMPS-01": "Fixed synthetic byte corpus, exact count/sum/min/max/sum of squares/XOR; logical item visits, not elapsed-time advantage.",
    "AMPS-02": "Fixed 16-byte records; encode exact sum, sum of squares, min and max with paid version byte and round-trip decoder; no original recovery claim.",
    "AMPS-03": "Uniform ordered pairs of nibbles; census of exact signature partitions. Candidate counts and conditional information are not serialized bits or independent entropy claims.",
    "AMPS-04": "Two declared synthetic classes: repeated nibble and all ordered nibble pairs. Pay class selector; reject invalid class descriptions. A classifier is not valid for unknown data.",
    "AMPS-05": "Exact integer pairs of nibbles; derive sum of squares from sum and product. No floating-point or overflow equivalence claim.",
    "AMPS-06": "Exhaustive finite subsets of six exact pair properties; charge selector and byte-widths. Require a directly retained exact sum field and unique repair; retain the entire Pareto set, not a universal weighted objective.",
}
CONTRACTS = {t: dict(domain="Bounded deterministic offline integer fixtures: "+t,
                     limits=limit,
                     semantics="Exact declared output or complete candidate census; synthetic only",
                     work_units="Candidate visits, logical item visits or explicitly counted digest evaluations",
                     stored_bytes="Logical encoded data/witness bytes for the stated frame only")
             for t,limit in LIMITS.items()}
PRIORITY = ("PCGR-01", "PCGR-04", "PCGR-05", "PCGR-06", "PCGR-11",
            "AMPS-03", "AMPS-06")
NIBBLES = range(16)
PAIRS = tuple(itertools.product(NIBBLES, repeat=2))
@lru_cache(maxsize=1)
def quads():
    return tuple(itertools.product(NIBBLES, repeat=4))
EXAMPLES = ((2,5,9,12),(0,0,0,0),(1,1,3,7),(15,14,13,12),(3,7,3,7))
ROWS = tuple(bytes((r*31+c*13+r*c)%256 for c in range(8)) for r in range(8))


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def sha(data):
    return hashlib.sha256(data).digest()


def crc_solutions(base, positions, target):
    """Solve an affine CRC-32 system over GF(2). Return rank and one solution
    only when unique, or None for contradiction/ambiguity. Bit positions are
    declared erasures in an otherwise intact byte string."""
    if (not isinstance(base,bytes) or not 0<=target<2**32 or len(positions)>32
            or len(set(positions))!=len(positions)
            or any(type(p) is not int or not 0<=p<8*len(base) for p in positions)):
        raise ValueError("Invalid CRC erasure frame")
    raw=bytearray(base)
    for p in positions:
        raw[p//8]&=~(1<<(p%8))
    fixed=zlib.crc32(raw)
    basis={}
    for j,p in enumerate(positions):
        raw[p//8]^=1<<(p%8)
        col=zlib.crc32(raw)^fixed
        raw[p//8]^=1<<(p%8)
        mask=1<<j
        while col:
            bit=col.bit_length()-1
            if bit not in basis:
                basis[bit]=(col,mask)
                break
            v,m=basis[bit]
            col^=v; mask^=m
    rhs=target^fixed; answer=0
    while rhs:
        bit=rhs.bit_length()-1
        if bit not in basis:
            return "contradictory",len(basis),None
        v,m=basis[bit]; rhs^=v; answer^=m
    if len(basis)!=len(positions):
        return "ambiguous",len(basis),None
    for j,p in enumerate(positions):
        raw[p//8]|=((answer>>j)&1)<<(p%8)
    recovered=bytes(raw)
    if zlib.crc32(recovered)!=target:
        raise ValueError("CRC inversion mismatch")
    return "unique",len(basis),recovered


def pc01(b,w,c):
    cases=[bytes.fromhex(x) for x in ("12345678","00000000","ffffffff","a8b9473d")]
    out=[]; ranks=[]
    pos=tuple(range(12))
    for data in cases:
        base=bytes([0,data[1]&240])+data[2:]
        target=zlib.crc32(data)
        if b:
            status,rank,recovered=crc_solutions(base,pos,target)
            w["touched"]+=len(pos)+2 # CRC evaluations including final verification
            if status!="unique": raise ValueError(status)
            matches=[recovered]
            ranks.append(rank)
        else:
            matches=[]
            for v in range(4096):
                raw=bytes([v&255,base[1]|(v>>8)])+base[2:]
                w["touched"]+=1
                if zlib.crc32(raw)==target: matches.append(raw)
        if matches!=[data]: raise ValueError("CRC oracle mismatch")
        out.append([m.hex() for m in matches])
    # Separate common correctness controls (not counted in search metric).
    for data in cases:
        if crc_solutions(bytes(4),tuple(range(32)),zlib.crc32(data))!=("unique",32,data):
            raise ValueError("32-bit sampled CRC recovery failed")
    if crc_solutions(b"\0",(),zlib.crc32(b"\x01"))[0]!="contradictory":
        raise ValueError("Contradiction not rejected")
    return [d.hex() for d in cases],out,dict(cases=len(cases),ranks=ranks,full32_sampled=len(cases))


def pc02(b,w,c):
    hashes={(i,n):sha(b"".join(ROWS[i:i+n])) for n in (1,2,4,8) for i in range(0,8,n)}
    c["Bs"]=sum(map(len,ROWS))+32*(len(hashes) if b else 8)
    out=[]
    for index in range(-1,8):
        data=list(ROWS)
        if index>=0: data[index]=bytes([data[index][0]^1])+data[index][1:]
        def changed(i,n):
            raw=b"".join(data[i:i+n])
            w["compute"]+=1; w["touched"]+=len(raw)
            if sha(raw)==hashes[i,n]: return []
            if n==1: return [i]
            return changed(i,n//2)+changed(i+n//2,n//2)
        found=changed(0,8) if b else [j for i in range(8) for j in changed(i,1)]
        if found!=([] if index<0 else [index]): raise ValueError("Localisation mismatch")
        out.append(found)
    return [v.hex() for v in ROWS],out,dict(cases=len(out))


def grid_sums(a):
    x,y,z,v=a
    return (x+y,z+v,x+z,y+v)


def pc03(b,w,c):
    cases=[grid_sums(a) for a in EXAMPLES]+[(0,0,1,0)]
    out=[]
    for s in cases:
        if b:
            domain=((x,s[0]-x,s[2]-x,s[1]-s[2]+x) for x in NIBBLES)
        else: domain=quads()
        found=[]
        for a in domain:
            w["touched"]+=1
            if all(0<=v<=15 for v in a) and grid_sums(a)==s: found.append(a)
        out.append(found)
    return cases,out,dict(cardinalities=list(map(len,out)))


def props(a):
    return (sum(a),math.prod(a),min(a),max(a),sum(v*v for v in a))


def pc04(b,w,c):
    witnesses=[props(a) for a in EXAMPLES]+[(1,1,0,1,1)]
    out=[]
    for p in witnesses:
        target,_,lo,hi,_=p
        if b:
            domain=(prefix+(target-sum(prefix),) for prefix in itertools.product(range(lo,hi+1),repeat=3))
        else: domain=quads()
        found=[]
        for a in domain:
            w["touched"]+=1
            if all(0<=v<=15 for v in a) and props(a)==p: found.append(a)
        out.append(found)
    return witnesses,out,dict(cardinalities=list(map(len,out)))


def pc05(b,w,c):
    out=[]; counts=[]
    for a in EXAMPLES:
        p=props(a); stages=[]; pool=quads()
        checks=(lambda x:sum(x)==p[0],lambda x:min(x)==p[2],
                lambda x:max(x)==p[3],lambda x:sum(v*v for v in x)==p[4],
                lambda x:math.prod(x)==p[1],lambda x:sha(bytes(x))==sha(bytes(a)))
        for i,check in enumerate(checks):
            domain=pool if b else quads()
            w["touched"]+=len(domain)
            pool=tuple(x for x in domain if (check(x) if b else all(f(x) for f in checks[:i+1])))
            if a not in pool: raise ValueError("False elimination")
            stages.append(digest(pool))
            counts.append(len(pool))
        if pool!=(a,): raise ValueError("Nonunique final census")
        out.append(stages)
    return EXAMPLES,out,dict(stage_counts=counts,stages_per_case=6)


def bounded_search(domain,accept,budget):
    """Never certify a partial enumeration or choose one of multiple matches."""
    matches=[]; tried=0
    for x in domain:
        if tried==budget: return "incomplete",matches,tried
        tried+=1
        if accept(x): matches.append(x)
    return ("unique" if len(matches)==1 else "ambiguous" if matches else "contradictory"),matches,tried


def pc06(b,w,c):
    cases=[(lo,lo+31,v%7,sha(bytes([v])).hex(),256) for lo,v in ((0,21),(32,57),(96,99),(224,255))]
    cases += [(0,31,1,sha(b"\xff").hex(),256)]
    out=[]
    for lo,hi,res,witness,budget in cases:
        domain=range(lo+(res-lo)%7,hi+1,7) if b else range(256)
        status,matches,tried=bounded_search(domain,lambda v: lo<=v<=hi and v%7==res and sha(bytes([v])).hex()==witness,budget)
        w["touched"]+=tried
        out.append([status,matches])
    if out[-1][0]!="contradictory" or any(s!="unique" for s,m in out[:-1]):
        raise ValueError("Digest checks failed")
    if bounded_search(range(256),lambda x:x==0,1)[0]!="incomplete":
        raise ValueError("Incomplete interpreted as unique")
    if bounded_search(range(16),lambda x:x%4==1,16)[0]!="ambiguous":
        raise ValueError("Weak witness interpreted as unique")
    return cases,out,dict(statuses=[s for s,m in out])


def pc07(b,w,c):
    cases=[(x,k,sha(bytes([(x+k)%256])).hex()) for x,k in ((0,1),(72,15),(250,19),(255,0))]
    cases += [(72,16,cases[1][2])] # one deliberately wrong relationship
    out=[]
    for x,k,witness in cases:
        domain=[(x+k)%256] if b else range(256)
        status,matches,tried=bounded_search(domain,lambda v:v==(x+k)%256 and sha(bytes([v])).hex()==witness,256)
        w["touched"]+=tried; out.append([status,matches])
    if out[-1][0]!="contradictory": raise ValueError("Drift not detected")
    return cases,out,dict(statuses=[s for s,m in out])


def pc08(b,w,c):
    # Same archived record, no extra data written after the loss. Class rule
    # supplied by a newly validated evaluator; it must still match the digest.
    cases=[(x,sha(bytes([x,x])).hex(),True) for x in (0,1,127,255)]
    cases += [(7,sha(bytes([7,8])).hex(),True),(9,sha(bytes([9,10])).hex(),False)]
    out=[]
    for x,witness,known in cases:
        domain=[x] if b and known else range(256)
        status,matches,tried=bounded_search(domain,lambda y:(not known or x==y) and sha(bytes([x,y])).hex()==witness,256)
        w["touched"]+=tried; out.append([status,matches])
    if out[-2][0]!="contradictory" or out[-1]!=["unique",[10]]:
        raise ValueError("Bad retrospective scope")
    return cases,out,dict(statuses=[s for s,m in out])


# Pair properties and their exact logical serialized byte widths. Every
# selected subset pays a one-byte bitmap; fixed schema/version external.
P_NAMES=("sum","product","min","max","weighted","squares")
P_BYTES=(1,1,1,1,1,2)
SUBSETS=tuple(mask for mask in range(1,1<<len(P_NAMES)))


def pair_props(a):
    x,y=a
    return x+y,x*y,min(x,y),max(x,y),x+2*y,x*x+y*y


def signature(a,mask):
    return tuple(v for i,v in enumerate(pair_props(a)) if mask&(1<<i))


def size(mask):
    return 1+sum(n for i,n in enumerate(P_BYTES) if mask&(1<<i))


def classes(domain,mask):
    groups={}
    for a in domain: groups.setdefault(signature(a,mask),[]).append(a)
    return groups


def wire(a,mask):
    return bytes([mask])+b"".join(v.to_bytes(P_BYTES[i],"big") for i,v in enumerate(pair_props(a)) if mask&(1<<i))


def read_wire(raw):
    if not raw or raw[0] not in SUBSETS or len(raw)!=size(raw[0]):
        raise ValueError("Malformed property frame")
    mask=raw[0]; pos=1; out=[]
    for i,n in enumerate(P_BYTES):
        if mask&(1<<i):
            out.append(int.from_bytes(raw[pos:pos+n],"big"));pos+=n
    return mask,tuple(out)


def pc09(b,w,c):
    valid=[m for m in SUBSETS if len(classes(PAIRS,m))==len(PAIRS)]
    baseline=(1<<0)|(1<<4) # sum plus weighted sum is already injective
    best=min(valid,key=lambda m:(size(m),m))
    chosen=best if b else baseline
    lookup=classes(PAIRS,chosen)
    out=[]
    for a in PAIRS:
        frame=wire(a,chosen); mask,sig=read_wire(frame)
        matches=lookup[sig]
        if matches!=[a] or mask!=chosen: raise ValueError("Property frame mismatch")
        out.append(matches[0])
    c["Bs"]=sum(len(wire(a,chosen)) for a in PAIRS)
    return list(PAIRS),out,dict(mask=chosen,injective_subsets=len(valid),bytes_per_frame=size(chosen))


def residual(data):
    return bytes((v-(data[i-1] if i else 0))%256 for i,v in enumerate(data))


def restore(data):
    out=[]; v=0
    for delta in data: v=(v+delta)%256; out.append(v)
    return bytes(out)


def pc10(b,w,c):
    out=[]
    for data in ROWS:
        r=residual(data); witness=sha(data); mod=sum(r)%256
        for i in range(len(r)):
            remain=r[:i]+r[i+1:]
            domain=[(mod-sum(remain))%256] if b else range(256)
            def accept(v):
                values=r[:i]+bytes([v])+r[i+1:]
                return sum(values)%256==mod and sha(restore(values))==witness
            status,matches,tried=bounded_search(domain,accept,256)
            w["touched"]+=tried
            if status!="unique" or matches!=[r[i]]: raise ValueError("Residual recovery failed")
            out.append(restore(r[:i]+bytes(matches)+r[i+1:]).hex())
    c["Bs"]=sum(len(r)+1+32 for r in ROWS)
    c["R"]=1
    return [r.hex() for r in ROWS],out,dict(recovered=len(out))


def pc11(b,w,c):
    sums=(0,1,8,15,20,30,31)
    out=[]
    for s in sums:
        # Duplicate observation cannot reduce the feasible set.
        domain=PAIRS
        w["touched"]+=len(domain)
        matches=[a for a in domain if sum(a)==s and (not b or sum(a)==s)]
        out.append(matches)
    if len(out[3])!=16 or out[-1]: raise ValueError("Ambiguity census wrong")
    return sums,out,dict(cardinalities=list(map(len,out)),duplicate_witness=True)


def pc12(b,w,c):
    out=[]
    for row in ROWS:
        total=sum(row); witness=sha(row)
        # A stores a complete backup and the query summary. B reuses query
        # summary for repair. Both retain the same independent verification.
        backup=None if b else row
        for i in range(len(row)):
            survive=row[:i]+row[i+1:]
            v=total-sum(survive) if b else backup[i]
            if not 0<=v<=255: raise ValueError("Impossible retained sum")
            found=survive[:i]+bytes([v])+survive[i:]
            if sha(found)!=witness or sum(found)!=total: raise ValueError("Bad repair")
            out.append([total,found.hex()])
    c["Bs"]=sum(len(row)+2+32+(0 if b else len(row)) for row in ROWS)
    c["R"]=1
    return [r.hex() for r in ROWS],out,dict(recovered=len(out))


def amps01(b,w,c):
    out=[]
    for row in ROWS:
        if b:
            n=total=squares=xor=0; lo=255; hi=0
            for v in row:
                n+=1;total+=v;squares+=v*v;xor^=v;lo=min(lo,v);hi=max(hi,v);w["touched"]+=1
        else:
            n=len(row);total=sum(row);squares=sum(v*v for v in row);lo=min(row);hi=max(row)
            xor=0
            for v in row: xor^=v
            w["touched"]+=5*len(row) # sum, square, min, max, xor; length O(1)
        out.append([n,total,squares,lo,hi,xor])
    return [r.hex() for r in ROWS],out,dict(records=len(out))


def amps02(b,w,c):
    out=[]; c["Bs"]=0
    for row in ROWS:
        data=row+row; p=(sum(data),sum(v*v for v in data),min(data),max(data))
        fmt=">HIBB" if b else ">IIII"
        frame=bytes([1 if b else 0])+struct.pack(fmt,*p)
        read_fmt={0:">IIII",1:">HIBB"}[frame[0]]
        decoded=struct.unpack(read_fmt,frame[1:])
        if decoded!=p: raise ValueError("Property serialization mismatch")
        out.append(decoded);c["Bs"]+=len(frame)
    return [r.hex() for r in ROWS],out,dict(records=len(out))


def amps03(b,w,c,domain=PAIRS):
    out=[]
    for mask in SUBSETS:
        if b:
            groups=classes(domain,mask); w["touched"]+=len(domain)
            counts=[len(groups[signature(a,mask)]) for a in domain]
            w["touched"]+=len(domain)
        else:
            counts=[]
            for a in domain:
                key=signature(a,mask)
                counts.append(sum(signature(other,mask)==key for other in domain))
                w["touched"]+=len(domain)
        out.append(counts)
    # Include the exact conditional candidate counts for each subset in output
    # digest; compact aggregate observations only on the managed receipt.
    summaries=[dict(mask=m,unique=sum(n==1 for n in row),worst=max(row),total=sum(row))
               for m,row in zip(SUBSETS,out)]
    return [list(domain),SUBSETS],out,dict(census=summaries)


def amps04(b,w,c):
    out=[]; c["Bs"]=0
    for class_id,domain in enumerate((tuple((x,x) for x in NIBBLES),PAIRS)):
        mask=1 if b and class_id==0 else 17
        lookup=classes(domain,mask)
        for a in domain:
            frame=bytes([class_id])+wire(a,mask)
            decoded_mask,sig=read_wire(frame[1:])
            found=lookup[sig]
            if decoded_mask!=mask or found!=[a] or frame[0]!=class_id: raise ValueError("Class reconstruction mismatch")
            out.append(found[0]); c["Bs"]+=len(frame)
    return [list(PAIRS),[0,1]],out,dict(records=len(out))


def amps05(b,w,c):
    out=[]; c["Bs"]=0
    for a in PAIRS:
        s,p=pair_props(a)[:2]; sq=sum(v*v for v in a)
        frame=bytes([1,s,p]) if b else bytes([0,s,p])+struct.pack(">H",sq)
        computed=frame[1]**2-2*frame[2] if b else struct.unpack(">H",frame[3:])[0]
        if computed!=sq: raise ValueError("Derived property mismatch")
        c["Bs"]+=len(frame);out.append([s,p,computed])
    return list(PAIRS),out,dict(records=len(out))


def amps06(b,w,c,domain=PAIRS):
    # Return the same complete feasible subset frontier. All candidate subsets
    # must already answer the exact sum query; only then test injectivity.
    # Cost of every evaluated partition is counted; prune only provably
    # infeasible masks, never by a heuristic.
    feasible=[]
    for m in SUBSETS:
        if b and not m&1: continue
        groups=classes(domain,m);w["touched"]+=len(domain)
        if m&1 and len(groups)==len(domain):
            feasible.append([m,size(m),m.bit_count()])
    # Minimize actual bytes AND property computation count proxy.
    frontier=[p for p in feasible if not any(q[1]<=p[1] and q[2]<=p[2] and q[1:]!=p[1:] for q in feasible)]
    return [list(domain),SUBSETS],frontier,dict(frontier=frontier,feasible_count=len(feasible))


STUDIES=dict(zip(TOPICS,(pc01,pc02,pc03,pc04,pc05,pc06,pc07,pc08,pc09,pc10,pc11,pc12,
                         amps01,amps02,amps03,amps04,amps05,amps06)))


# Follow-ups systematically challenge whether a result generalises across
# tighter alphabets and as order/equality assumptions change. They share the
# existing revision/recipe deduplication and carry their own source contracts.
FOLLOWUPS = {"AMPS-03":amps03,"AMPS-06":amps06}
ALPHABETS = (4,8,12,16)
CLASSES = ("all","ordered","equal")


def followup_domain(topic,params):
    if (topic not in FOLLOWUPS or type(params) is not dict
            or set(params)!={"alphabet","class"} or type(params["alphabet"]) is not int
            or params["alphabet"] not in ALPHABETS or params["class"] not in CLASSES
            or params=={"alphabet":16,"class":"all"}):
        raise ValueError("Unknown property condition")
    return tuple((x,y) for x,y in itertools.product(range(params["alphabet"]),repeat=2)
                 if params["class"]=="all" or (params["class"]=="ordered" and x<=y)
                 or (params["class"]=="equal" and x==y))


def describe(topic,params):
    followup_domain(topic,params)
    return f"{TOPICS[topic][1]} · alphabet {params['alphabet']} · {params['class']} pairs"


def contract(topic,params):
    if params is None:
        return CONTRACTS[topic]
    return dict(CONTRACTS[topic],domain=describe(topic,params))


def children(topic,params,decision,arms,compare):
    if topic not in FOLLOWUPS:
        return []
    checked=compare(topic,params,arms)
    if "gain" not in checked or decision!=checked:
        return []
    if not params:
        return [{"alphabet":8,"class":k} for k in CLASSES]
    followup_domain(topic,params)
    index=ALPHABETS.index(params["alphabet"])
    # Positive results challenge larger domains first; ties/losses test a
    # simpler domain first. Both adjacent contexts remain eligible; unique
    # recipe identity prevents cycles and convergence from rerunning work.
    steps=(1,-1) if checked["gain"]>0 else (-1,1)
    return [{"alphabet":ALPHABETS[index+d],"class":params["class"]}
            for d in steps if 0<=index+d<len(ALPHABETS)
            and (ALPHABETS[index+d],params["class"])!=(16,"all")]


def probe(topic,arm,params=None):
    if topic not in STUDIES or arm not in ("A","B"):
        raise ValueError("Unknown constraint comparison")
    start=time.perf_counter();cpu=time.process_time()
    cost=dict.fromkeys(COSTS); work=dict(compute=0,touched=0)
    if params is None:
        source,result,detail=STUDIES[topic](arm=="B",work,cost)
    else:
        source,result,detail=FOLLOWUPS[topic](arm=="B",work,cost,followup_domain(topic,params))
    cost.update(Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol="next-phase-1",profile=PROFILE,topic=topic,arm=arm,
                params=params,contract=contract(topic,params),source=digest([params,source]),output=digest(result),
                checks=True,details=detail,cost=cost,work=work,
                observation=digest([detail,work,cost["Bs"],cost["R"]]))


def consistent(topic,arms,params=None):
    """Verify profile, contract, observation commitment and ABBA repeat parity.
    This is not independent scientific review or an authenticated signature."""
    try:
        expected=contract(topic,params)
        for a in arms:
            if (a["profile"]!=PROFILE or a["topic"]!=topic or a["params"]!=params
                    or a["contract"]!=expected or type(a["details"]) is not dict
                    or a["observation"]!=digest([a["details"],a["work"],a["cost"]["Bs"],a["cost"]["R"]])):
                return False
        return all(arms[i][k]==arms[j][k] for i,j in ((0,3),(1,2))
                   for k in ("observation","source","output"))
    except (KeyError,TypeError,ValueError,OverflowError):
        return False
