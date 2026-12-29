"""Versioned, offline research grammar. Every candidate has a bounded decoder.

Each hypothesis compares two complete independently framed representations on
a declared synthetic workload. No generated Python or external inputs execute.
"""
from functools import lru_cache
import hashlib
import json
import math
import resource
import struct
import sys
import time
import zlib

PROFILE = "discovery-1"
TOPIC = "DISCOVERY"
OPS = ("delta", "xor", "reverse", "nibble", "planes", "zigzag")
FAMILIES = ("terrain", "imagery", "multichannel", "periodic", "sparse", "noise")
SIZES = (256, 512, 1024, 2048, 4096)
BLOCKS = (32, 64, 128, 256, 512, 1024, 2048, 4096)
OBJECTIVES = ("Bs", "touched", "unrecovered")
INVOLUTIONS = {"reverse", "nibble", "planes"}
# The format has a one-byte operation count. Limit by measured packet overhead
# and the smallest input block: an operation costs one description byte.
HEADER = struct.Struct(">HBBI")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def normalize(ops):
    """Cancel adjacent involutions and sort commuting pointwise/reversal maps."""
    out=list(ops)
    if any(op not in OPS for op in out):
        raise ValueError("Unknown primitive")
    i=0
    while i<len(out)-1:
        a,b=out[i:i+2]
        if a==b and a in INVOLUTIONS:
            del out[i:i+2]
            i=max(0,i-1)
        elif a>b and {a,b}<={"reverse","nibble","zigzag"} and "reverse" in (a,b):
            out[i:i+2]=b,a
            i=max(0,i-1)
        else:
            i+=1
    return tuple(out)


@lru_cache(maxsize=4096)
def _semantic_tokens(ops):
    """Pure pointwise-map compilation; bounded and independent of block size."""
    tokens=[]
    mapping=bytes(range(256))
    for op in (*ops,None):
        if op in ("nibble","zigzag"):
            mapping=transform(mapping,op)
            continue
        if mapping!=bytes(range(256)):
            tokens.append("map:"+mapping.hex())
        mapping=bytes(range(256))
        if op:
            tokens.append(op)
    return tuple(tokens)


def semantic(spec):
    """Exact full-byte map for pointwise segments; retain other operations."""
    # Never expose the cached tuple as mutable shared state.
    return [spec[0],len(spec[1]),list(_semantic_tokens(tuple(spec[1])))]


def validate(p):
    if (type(p) is not dict or set(p)!={"family","size","stress","objective","a","b"}
            or p["family"] not in FAMILIES or p["objective"] not in OBJECTIVES
            or type(p["size"]) is not int or p["size"] not in SIZES
            or type(p["stress"]) is not int or not 0<=p["stress"]<=7):
        raise ValueError("Outside discovery contract")
    for spec in (p["a"],p["b"]):
        if (type(spec) is not list or len(spec)!=2 or type(spec[0]) is not int
                or spec[0] not in BLOCKS or spec[0]>p["size"] or type(spec[1]) is not list
                or len(spec[1])>=min(spec[0]-HEADER.size,256)
                or list(normalize(spec[1]))!=spec[1]):
            raise ValueError("Invalid representation")
    if p["a"]>=p["b"]:
        raise ValueError("Noncanonical comparison")
    return p


def recipe(family,size,stress,objective,a,b):
    def spec(x):
        return [x[0],list(normalize(x[1]))]
    a,b=sorted((spec(a),spec(b)))
    if a==b:
        return None
    p=dict(family=family,size=size,stress=stress,objective=objective,a=a,b=b)
    if len(json.dumps(p,sort_keys=True,separators=(",",":")))>2048:
        return None
    return validate(p)


def question(p):
    validate(p)
    def rep(s):
        return f'{s[0]} byte blocks / '+(" then ".join(s[1]) or "identity")
    units={"Bs":"fully framed bytes","touched":"selective read bytes decoded","unrecovered":"bytes lost after one damaged frame"}
    return f'On {p["family"]} ({p["size"]} bytes, stress {p["stress"]}), compare {rep(p["a"])} vs {rep(p["b"])} for {units[p["objective"]]}.'


def fixture(p):
    # All variation has a declared structural meaning. No seed-only repeats.
    family,size,stress=p["family"],p["size"],p["stress"]
    noise=hashlib.shake_256(b"ATHENA discovery controls").digest(size)
    period=3+stress*5
    data=[]
    for i in range(size):
        if family=="terrain":
            value=(i//32)*(stress+1)+(i%32)*(stress+1)+(17 if i%period==0 else 0)
        elif family=="imagery":
            value=(i//32//(stress+1))*31+(i%32//(stress+1))*17
        elif family=="multichannel":
            value=(i//4)*(stress+1)+(i%4)*((stress+1)**2)
        elif family=="periodic":
            value=(i%period)**2
        elif family=="sparse":
            value=noise[i] if i%period==0 else 0
        else:
            value=noise[i] if i%8<=stress else i%period
        data.append(value%256)
    return bytes(data)


def transform(data,op,inverse=False):
    if op in ("delta","xor"):
        prev=0
        out=bytearray()
        for x in data:
            y=(x+prev if inverse else x-prev)&255 if op=="delta" else x^prev
            out.append(y)
            prev=y if inverse else x
        return bytes(out)
    if op=="reverse":
        return data[::-1]
    if op=="nibble":
        return bytes((x>>4)|(x<<4&255) for x in data)
    if op=="zigzag":
        return bytes(((x//2)^-(x&1))&255 for x in data) if inverse else bytes(((x<<1)&255)^(255 if x>=128 else 0) for x in data)
    if op=="planes":
        if len(data)%8:
            raise ValueError("Partial plane")
        return bytes(sum(((data[i+r]>>c)&1)<<r for r in range(8))
                     for i in range(0,len(data),8) for c in range(8))
    raise ValueError("Unknown transform")


def frame(data,ops):
    body=data
    for op in ops:
        body=transform(body,op)
    compressed=zlib.compress(body,9)
    mode=int(len(compressed)<len(body))
    payload=compressed if mode else body
    return HEADER.pack(len(payload),len(ops),mode,zlib.crc32(data))+bytes(OPS.index(x) for x in ops)+payload


def decode(packet,size):
    if len(packet)<HEADER.size:
        raise ValueError("Short frame")
    n,count,mode,crc=HEADER.unpack_from(packet)
    if mode not in (0,1) or HEADER.size+count+n!=len(packet) or size>4096:
        raise ValueError("Invalid frame")
    ops=packet[HEADER.size:HEADER.size+count]
    payload=packet[HEADER.size+count:]
    if mode:
        reader=zlib.decompressobj()
        payload=reader.decompress(payload,size+1)
        if not reader.eof or reader.unused_data or reader.unconsumed_tail:
            raise ValueError("Invalid compressed frame")
    if len(payload)!=size or any(x>=len(OPS) for x in ops):
        raise ValueError("Invalid decoded domain")
    for op in reversed(ops):
        payload=transform(payload,OPS[op],True)
    if zlib.crc32(payload)!=crc:
        raise ValueError("Checksum mismatch")
    return payload


def frame_directory(size,block,packets):
    """Identical wire-format offsets, constructed in linear rather than quadratic work."""
    directory=bytearray(4+4*len(packets))
    struct.pack_into(">HH",directory,0,size,block)
    offset=0
    for i,packet in enumerate(packets):
        struct.pack_into(">I",directory,4+4*i,offset)
        offset+=len(packet)
    return bytes(directory)


def measure(p,arm):
    source=fixture(p)
    block,ops=p["a" if arm=="A" else "b"]
    packets=[frame(source[i:i+block],ops) for i in range(0,len(source),block)]
    # Offset directory charged in all three objectives; fixed size and block size
    # stored as two 16-bit fields. Each frame is independently decodable.
    directory=frame_directory(len(source),block,packets)
    container=directory+b"".join(packets)
    # Separate reader derives frame offsets only from the serialized directory.
    size,span=struct.unpack_from(">HH",container)
    start=4+4*(size//span)
    offsets=[start+struct.unpack_from(">I",container,4+4*i)[0] for i in range(size//span)]+[len(container)]
    def read_frame(i):
        return decode(container[offsets[i]:offsets[i+1]],span)
    restored=b"".join(read_frame(i) for i in range(size//span))
    # Fixed query set shared by both arms. Decode each demanded frame once.
    indices={0,len(source)//3,len(source)//2,len(source)-1}
    selected={j//block for j in indices}
    pointer_ids={k for i in selected for k in (i,i+1) if k<len(packets)}
    touched=4+4*len(pointer_ids)+sum(len(packets[i])+block for i in selected)
    demanded={i:read_frame(i) for i in {j//block for j in indices}}
    read={j:demanded[j//block][j%block] for j in indices}
    # Explicit fault model: erase the frame containing the middle byte. No
    # claim of recovering that frame; verify all surviving frames exactly.
    lost=len(source)//2//block
    damaged=container[:offsets[lost]]+bytes(offsets[lost+1]-offsets[lost])+container[offsets[lost+1]:]
    surviving=all(decode(damaged[offsets[i]:offsets[i+1]],block)==source[i*block:(i+1)*block]
                  for i in range(len(packets)) if i!=lost)
    values=dict(Bs=len(directory)+sum(map(len,packets)),touched=touched,unrecovered=block)
    return values,restored==source and surviving and all(source[j]==x for j,x in read.items()),hashlib.sha256(source).hexdigest()


def probe(p,arm):
    validate(p)
    if arm not in ("A","B"):
        raise ValueError("Invalid arm")
    began=time.perf_counter()
    cpu=time.process_time()
    values,ok,source=measure(p,arm)
    return dict(protocol="next-phase-1",profile=PROFILE,topic=TOPIC,arm=arm,params=p,
                source=source,output=source,checks=ok,values=values,
                cost=dict(Bs=values["Bs"],Twall=time.perf_counter()-began,Tcpu=time.process_time()-cpu,
                          M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024),
                work={k:values[k] for k in ("touched","unrecovered")})


def compare(p,arms):
    try:
        validate(p)
        if [r["arm"] for r in arms]!=list("ABBA"):
            raise ValueError
        identity=hashlib.sha256(fixture(p)).hexdigest()
        for r in arms:
            if (r["profile"]!=PROFILE or r["protocol"]!="next-phase-1" or r["topic"]!=TOPIC
                    or validate(r["params"])!=p or r["source"]!=identity or r["output"]!=identity
                    or r["checks"] is not True or set(r["values"])!=set(OBJECTIVES)
                    or any(type(v) is not int or not 0<v<1<<24 for v in r["values"].values())
                    or r["values"]["unrecovered"]!=p["a" if r["arm"]=="A" else "b"][0]
                    or r["cost"]["Bs"]!=r["values"]["Bs"]
                    or r["work"]!={k:r["values"][k] for k in ("touched","unrecovered")}
                    or any(type(r["cost"][k]) not in (int,float) or not math.isfinite(r["cost"][k])
                           or r["cost"][k]<0 for k in ("Twall","Tcpu","M"))):
                raise ValueError
        if arms[0]["values"]!=arms[3]["values"] or arms[1]["values"]!=arms[2]["values"]:
            raise ValueError
        a,b=arms[0]["values"],arms[1]["values"]
        # Recompute structural measurements from the immutable synthetic contract.
        # Wall time and memory observations are not decision inputs.
        for tag,reported in (("A",a),("B",b)):
            expected,ok,_=measure(p,tag)
            if not ok or reported!=expected:
                raise ValueError
        gain=1-b[p["objective"]]/a[p["objective"]]
        return dict(gain=gain,supported=gain>0,metric=p["objective"],values=[a[p["objective"]],b[p["objective"]]],
                    tradeoffs=[k for k in OBJECTIVES if b[k]>a[k]],
                    reason="Verified synthetic comparison; "+("candidate lower" if gain>0 else "candidate higher" if gain<0 else "equal")+
                    " on selected objective. Recipient qualification required.")
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return dict(supported=False,reason="Invalid discovery comparison")


def proposals(p,decision,arms):
    """Counterexamples, cross-domain transfer, tradeoff and composition tests."""
    if "gain" not in decision:
        return
    winner=p["b"] if decision["gain"]>0 else p["a"]
    other=p["a"] if decision["gain"]>0 else p["b"]
    kwargs=[p["family"],p["size"],p["stress"],p["objective"]]
    # Move a measured disagreement to an adjacent structural condition.
    stress=p["stress"]+(1 if decision["gain"]>0 else -1)
    if stress in range(8):
        yield "Boundary / counterexample",recipe(p["family"],p["size"],stress,p["objective"],p["a"],p["b"])
    next_family=FAMILIES[(FAMILIES.index(p["family"])+1)%len(FAMILIES)]
    yield "Cross-domain transfer",recipe(next_family,*kwargs[1:],p["a"],p["b"])
    # A loser on one axis can be valuable on another. Reopen the same pair
    # only when a measured tradeoff reverses the ordering.
    for metric in OBJECTIVES:
        if metric!=p["objective"] and (arms[0]["values"][metric]-arms[1]["values"][metric])*decision["gain"]<0:
            # Both costs are already measured. Probe the reversal at a new
            # frame size rather than executing the identical comparison twice.
            resized=[max(32,other[0]//2),other[1]]
            if len(resized[1])<min(resized[0]-HEADER.size,256):
                yield "Contradictory objective / changed frame boundary",recipe(*kwargs[:3],metric,winner,resized)
    # Extend only when the winning chain pays its description cost. A tie or
    # loss is still usable as a control for replacement by a different primitive.
    if decision["gain"]!=0 and p["objective"]=="Bs":
        for op in OPS:
            chain=normalize(winner[1]+[op])
            if len(chain)<min(winner[0]-HEADER.size,256) and len(chain)>len(winner[1]):
                yield "Compose measured winner / reconsider loser",recipe(*kwargs,winner,[winner[0],list(chain)])


if __name__=="__main__":
    soft,hard=resource.getrlimit(resource.RLIMIT_AS)
    cap=256<<20
    resource.setrlimit(resource.RLIMIT_AS,(min(soft,cap) if soft!=resource.RLIM_INFINITY else cap,hard))
    print(json.dumps(probe(json.loads(sys.argv[1]),sys.argv[2]),allow_nan=False))
