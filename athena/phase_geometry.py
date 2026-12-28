"""Adaptive Mathematical Geometry: bounded synthetic cross-lab comparisons."""
import hashlib
import json
import random
import resource
import struct
import time
import zlib
from functools import lru_cache

PROFILE = "amg-v1"
TOPICS = {
    "AMG-dimensions": ("AMG", "Discover hidden dimensions including prime strides", "Bs", "FRA-01 / LAB-001 / LAB-003"),
    "AMG-seams": ("AMG", "Transform-dependent seam energy and adaptive partitions", "Bs", "LAB-001 / LAB-002 / LAB-003"),
    "AMG-invariance": ("AMG", "Do seams move when the prediction axis changes?", "touched", "LAB-001 / LAB-003 / FRA-01"),
    "AMG-folding": ("AMG", "Reversible similarity folding with paid inverse map", "Bs", "LAB-003 / FRA-01 / LAB-F01"),
    "AMG-access": ("AMG", "Choose geometry for exact selective queries under a byte budget", "touched", "URO-95 / LAB-003 / LAB-004"),
    "AMG-certainty": ("AMG", "Scalable question-aware prefix certainty", "compute", "FRA-01 / LAB-F01 / LAB-003 / SISYPHUS"),
    "AMG-resilience": ("AMG", "Spread contiguous erasures at identical parity cost", "unrecovered", "URO-13 / SISYPHUS / PHOENIX / ARGUS"),
    "AMG-noise": ("AMG", "Challenge adaptive geometry on incompressible noise", "Bs", "LAB-003 / FRA-01"),
}
PRIORITY = ("RAD-14", "BIT-06", "URO-41", "URO-61", "URO-95", "URO-134",
            "URO-13", "URO-20", "BIT-11", "URO-116")
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")
FIXED = (1, 2, 4, 8, 16, 32)
WIDTHS = tuple(range(1, 33))
HEADER = struct.Struct(">HHBH")  # samples, stride, mode, payload bytes
QUERIES = ((5, 14), (17, 20), (61, 78), (124, 130), (189, 200), (256, 260))
LIMITS = ["Synthetic fixtures only; no physical I/O or energy estimate",
          "Whole encoded packets including headers and inverse permutations",
          "No production format, real corpus or unbounded optimality claim"]
CONTRACTS = {
    t: dict(domain="Frozen synthetic unsigned-byte streams with exact input and output",
            limits=LIMITS, semantics="Independent lossless frames; exact selective count/sum; equal byte budget for access")
    for t in ("AMG-dimensions", "AMG-seams", "AMG-folding", "AMG-access", "AMG-noise")
}
CONTRACTS["AMG-invariance"] = dict(domain="Synthetic 17 by 19 byte image; exact full-row, full-column and partial edits",
    limits=["Changed residual symbols, not encoded bytes or actual rewrite I/O",
            "First row or column literals included; fixed axis in each arm"],
    semantics="Compare horizontal and vertical reversible differences before/after the same edits")
CONTRACTS["AMG-certainty"] = dict(domain="Uniform unsigned integers, widths 8/16/32/64; exact divisibility by three",
    limits=["Logical prefixes; no bit-level physical I/O or compression claim",
            "Only 8-bit domain exhaustive; wider counts analytical and inverse sampled",
            "A dedicated one-bit predicate index answers immediately but costs a separate bit per record"],
    semantics="Bijective implicit rank/unrank, exact predicate; primary metric unresolved 8-bit states")
CONTRACTS["AMG-resilience"] = dict(domain="First 64 bytes of each frozen synthetic stream; known contiguous erasures 1..5 bytes",
    limits=["Equal 80 coded bytes per case, 16 XOR parity bytes; no unknown-corruption claim",
            "Layout/profile assumed intact; all recovered answers independently checked"],
    semantics="Compare grouped and interleaved parity packets; count unrecovered erasure trials")

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",",":"), allow_nan=False).encode()).hexdigest()

def fixtures():
    r = random.Random(7123)
    base16, base17 = r.randbytes(16), r.randbytes(17)
    rows = [r.randbytes(19) for _ in range(4)]
    shuffled = [bytes((x + i//4 % 3) % 256 for x in rows[i%4]) for i in range(24)]
    r.shuffle(shuffled)
    return {
        "period16": base16*24,
        "period17": base17*24,
        "change": bytes([4])*67 + bytes(range(112)) + bytes([201])*97 + bytes(range(87)),
        "shuffled_rows": b"".join(shuffled),
        "mixed_period": r.randbytes(17)*9+r.randbytes(19)*11,
        "noise": r.randbytes(408),
    }

def residual(data, stride):
    return bytes((x - (data[i-stride] if i>=stride else 0)) % 256 for i,x in enumerate(data))

def invert(data, stride):
    out = bytearray()
    for i,x in enumerate(data):
        out.append((x+(out[i-stride] if i>=stride else 0))%256)
    return bytes(out)

def energy(data, stride):
    """Circular residual magnitude, not the raw gradient of the source."""
    return [min(x,256-x) for x in residual(data,stride)]

def seam_cuts(data, stride):
    """Top three separated changes in local residual energy; no sample removed."""
    e=energy(data,stride)
    radius=8
    scores=[(abs(sum(e[i-radius:i])-sum(e[i:i+radius])),i)
            for i in range(max(radius,stride),len(data)-radius+1)]
    cuts=[]
    for _,i in sorted(scores, key=lambda p:(-p[0],p[1])):
        if all(abs(i-j)>=16 for j in cuts+[0,len(data)]):
            cuts.append(i)
            if len(cuts)==3:
                break
    return tuple(sorted(cuts))

def order_rows(data,width):
    if len(data)%width or not 2<=len(data)//width<=32 or width<3:
        return None
    rows=[data[i:i+width] for i in range(0,len(data),width)]
    order=[0]
    left=set(range(1,len(rows)))
    while left:
        a=rows[order[-1]]
        j=min(left,key=lambda j:(sum(abs(x-y) for x,y in zip(a,rows[j])),j))
        order.append(j)
        left.remove(j)
    return bytes(order),b"".join(rows[i] for i in order)

@lru_cache(maxsize=4096)
def frame(data,width,fold):
    candidates=[(0,data),(1,zlib.compress(data,9)),(2,zlib.compress(residual(data,1),9)),
                (3,zlib.compress(residual(data,width),9))]
    if fold and (ordered:=order_rows(data,width)):
        mapping,arranged=ordered
        candidates.extend(((4,mapping+zlib.compress(arranged,9)),
                           (5,mapping+zlib.compress(residual(arranged,1),9))))
    mode,body=min(candidates,key=lambda v:(len(v[1]),v[0]))
    return HEADER.pack(len(data),width,mode,len(body))+body

def decompress(body, size):
    obj=zlib.decompressobj()
    data=obj.decompress(body,size+1)
    if len(data)!=size or not obj.eof or obj.unused_data or obj.unconsumed_tail:
        raise ValueError("Invalid compressed frame")
    return data

def decode_frame(packet):
    n,width,mode,size=HEADER.unpack_from(packet)
    if not 1<=n<=512 or not 1<=width<=32 or size!=len(packet)-HEADER.size:
        raise ValueError("Invalid frame header")
    body=packet[HEADER.size:]
    if mode==0:
        data=body
    elif mode in (1,2,3):
        data=decompress(body,n)
        if mode!=1:
            data=invert(data,1 if mode==2 else width)
    elif mode in (4,5):
        if n%width or not 2<=n//width<=32:
            raise ValueError("Invalid fold shape")
        count=n//width
        order=list(body[:count])
        if sorted(order)!=list(range(count)):
            raise ValueError("Invalid fold permutation")
        arranged=decompress(body[count:],n)
        if mode==5:
            arranged=invert(arranged,1)
        rows=[b""]*count
        for pos,row in enumerate(order):
            rows[row]=arranged[pos*width:(pos+1)*width]
        data=b"".join(rows)
    else:
        raise ValueError("Invalid frame mode")
    if len(data)!=n:
        raise ValueError("Invalid frame extent")
    return data

def packet(data,width,cuts,fold,local=False):
    bounds=(0,)+tuple(cuts)+(len(data),)
    frames=[min((frame(data[a:b],w,fold) for w in WIDTHS),key=len) if local else frame(data[a:b],width,fold)
            for a,b in zip(bounds,bounds[1:])]
    return struct.pack(">H",len(frames))+b"".join(frames)

def pieces(p):
    count=struct.unpack_from(">H",p)[0]
    if not 1<=count<=4:
        raise ValueError("Invalid frame count")
    pos=2
    result=[]
    for _ in range(count):
        n,_,_,size=HEADER.unpack_from(p,pos)
        end=pos+HEADER.size+size
        if not 1<=n<=512 or end>len(p):
            raise ValueError("Invalid packet")
        result.append((n,p[pos:end]))
        pos=end
    if pos!=len(p):
        raise ValueError("Trailing bytes")
    return result

def restore(p):
    return b"".join(decode_frame(f) for _,f in pieces(p))

def query_work(p, execute=False):
    """No physical I/O claim. Each request starts cold at a frame boundary."""
    work,answers=0,[]
    for lo,hi in QUERIES:
        offset=0
        selected=bytearray()
        for n,f in pieces(p):
            end=offset+n
            if lo<end and hi>offset:
                work+=n
                if execute:
                    selected.extend(decode_frame(f)[max(0,lo-offset):min(n,hi-offset)])
            offset=end
        if execute:
            answers.append([len(selected),sum(selected)])
    return work,answers

def candidates(data,widths,adaptive,fold,local=False):
    fixed=tuple(len(data)*i//4 for i in (1,2,3))
    for w in widths:
        options=[(),fixed]
        if adaptive:
            options.append(seam_cuts(data,w))
        for cuts in dict.fromkeys(options):
            p=packet(data,w,cuts,fold,local)
            yield p,w,cuts

def geometry(topic,b):
    inputs=fixtures()
    if topic=="AMG-noise":
        inputs={"noise":inputs["noise"]}
    details={}
    total_bytes=total_work=0
    outputs=[]
    for name,data in inputs.items():
        # Isolate each addition: prime dimensions, then transform-relative
        # boundaries, then paid noncontiguous folding. Access compares both
        # complete banks under one common byte budget and fixed cold requests.
        if topic=="AMG-dimensions":
            base=(FIXED,False,False); alternative=(WIDTHS,False,False)
        elif topic=="AMG-seams":
            base=(WIDTHS,False,False,True); alternative=(WIDTHS,True,False,True)
        elif topic=="AMG-folding":
            base=(WIDTHS,True,False); alternative=(WIDTHS,True,True)
        else:
            base=(FIXED,False,False); alternative=(WIDTHS,True,True)
        controls=list(candidates(data,*base))
        choices=list(candidates(data,*alternative)) if b else controls
        baseline=min(len(p) for p,_,_ in controls)
        budget=baseline+(baseline+3)//4
        if topic=="AMG-access":
            eligible=[v for v in choices if len(v[0])<=budget]
            chosen=min(eligible,key=lambda v:(query_work(v[0])[0],len(v[0]),v[1],v[2]))
        else:
            chosen=min(choices,key=lambda v:(len(v[0]),v[1],v[2]))
        p,w,cuts=chosen
        recovered=restore(p)
        work,answers=query_work(p,True)
        expected=[[len(data[lo:hi]),sum(data[lo:hi])] for lo,hi in QUERIES]
        if recovered!=data or answers!=expected:
            raise ValueError("Geometry oracle disagreement")
        total_bytes+=len(p);total_work+=work
        outputs.append([name,recovered.hex(),answers])
        details[name]=dict(bytes=len(p),width=w,cuts=list(cuts),logical_samples=work,
                           modes=[HEADER.unpack_from(f)[2] for _,f in pieces(p)],
                           frame_strides=[HEADER.unpack_from(f)[1] for _,f in pieces(p)],
                           worst_single_frame_loss=max(n for n,_ in pieces(p)),budget=budget,
                           layout_trials=len(choices),raw_source_bytes=len(data),
                           energy_delta_seams=list(seam_cuts(data,1)),
                           energy_selected_stride_seams=list(seam_cuts(data,w)))
    return [QUERIES,[[name,d.hex()] for name,d in inputs.items()]],outputs,total_bytes,total_work,details

def axis_difference(data, width, vertical):
    return bytes((x-(data[i-width] if vertical and i>=width else
                     data[i-1] if not vertical and i%width else 0))%256
                 for i,x in enumerate(data))

def axis_inverse(data,width,vertical):
    out=bytearray()
    for i,x in enumerate(data):
        previous=out[i-width] if vertical and i>=width else out[i-1] if not vertical and i%width else 0
        out.append((x+previous)%256)
    return bytes(out)

def invariance(b):
    h,w=17,19
    original=bytes((5*i+3*(i//w))%256 for i in range(h*w))
    edits={"row":[3*w+i for i in range(w)], "column":[i*w+5 for i in range(h)],
           "partial_row":[3*w+i for i in range(11)]}
    base=axis_difference(original,w,b)
    source=[original.hex()];outputs=[];details={};work=0
    for key,indices in edits.items():
        modified=bytearray(original)
        for i in indices:
            modified[i]^=128
        new=axis_difference(modified,w,b)
        if axis_inverse(new,w,b)!=modified or axis_inverse(base,w,b)!=original:
            raise ValueError("Axis inverse disagreement")
        changed=[i for i,(x,y) in enumerate(zip(base,new)) if x!=y]
        work+=len(changed)
        details[key]=dict(changed=len(changed),locations=changed)
        source.append(indices);outputs.append(modified.hex())
    return source,outputs,work,details

def rank(x,n):
    return x//3 if x%3==0 else (n+2)//3+x-x//3-1

def unrank(r,n):
    count=(n+2)//3
    if r<count:
        return 3*r
    q,rem=divmod(r-count,2)
    return 3*q+1+rem

def ambiguity(bits,k,b):
    n,width=1<<bits,1<<(bits-k)
    if width<4:
        raise ValueError("Outside declared prefix domain")
    return width*bool(((n+2)//3)%width) if b else n

def certainty(b):
    rows=[]; witnesses=[]
    for bits,k in ((8,4),(16,8),(32,16),(64,32)):
        n=1<<bits
        count=(n+2)//3
        rows.append([bits,k,ambiguity(bits,k,b),n])
        rng=random.Random(bits)
        xs=list(range(n)) if bits==8 else [0,1,2,n-1,n-2]+[rng.randrange(n) for _ in range(1024)]
        bins={}
        for x in xs:
            r=rank(x,n)
            if not 0<=r<n or unrank(r,n)!=x or (r<count)!=(x%3==0):
                raise ValueError("Rank inverse disagreement")
            y=r if b else x
            width=1<<(bits-k);lo=y//width*width
            answer=(lo+width<=count if lo+width<=count or lo>=count else unrank(y,n)%3==0) if b else y%3==0
            if answer!=(x%3==0):
                raise ValueError("Predicate disagreement")
            witnesses.append(int(answer))
            if bits==8:
                bins.setdefault(y//width,set()).add(answer)
        if bits==8 and sum(len(v)>1 for v in bins.values())*width!=rows[0][2]:
            raise ValueError("Prefix census disagreement")
    return rows,witnesses

def xor(values):
    result=0
    for v in values:
        result^=v
    return result

def resilience(b):
    inputs=fixtures();details={};outputs=[];failures=trials=0
    for name,stream in inputs.items():
        data=stream[:64]
        groups=[list(data[i:i+4]) for i in range(0,64,4)]
        words=[g+[xor(g)] for g in groups]
        order=[(g,j) for j in range(5) for g in range(16)] if b else [(g,j) for g in range(16) for j in range(5)]
        wire=bytes(words[g][j] for g,j in order)
        count=total=0
        for length in range(1,6):
            for start in range(len(wire)-length+1):
                restored=[[None]*5 for _ in words]
                for i,(g,j) in enumerate(order):
                    if not start<=i<start+length:
                        restored[g][j]=wire[i]
                valid=True
                for g in restored:
                    absent=[j for j,v in enumerate(g) if v is None]
                    if len(absent)>1:
                        valid=False
                    elif absent:
                        g[absent[0]]=xor(v for v in g if v is not None)
                if valid and bytes(x for g in restored for x in g[:4])!=data:
                    raise ValueError("Silent wrong repair")
                count+=not valid;total+=1
        failures+=count;trials+=total
        details[name]=dict(failed=count,trials=total,coded_bytes=len(wire))
        outputs.append(data.hex())
    return [[name,d[:64].hex()] for name,d in inputs.items()],outputs,failures,trials,details

def probe(topic,arm):
    if topic not in TOPICS or arm not in ("A","B"):
        raise ValueError("Unknown geometry comparison")
    frame.cache_clear()
    wall,cpu=time.perf_counter(),time.process_time()
    b=arm=="B";cost=dict.fromkeys(COSTS);work=dict(compute=None,touched=None)
    if topic=="AMG-certainty":
        rows,result=certainty(b)
        source=[[n,k,size] for n,k,_,size in rows]
        work["compute"]=rows[0][2]
        details=dict(census=rows,metric_units="Ambiguous uniform 8-bit states",dedicated_index_bits_per_record=1)
    elif topic=="AMG-invariance":
        source,result,work["touched"],details=invariance(b)
    elif topic=="AMG-resilience":
        source,result,fail,trials,details=resilience(b)
        work["unrecovered"]=fail
        cost["Bs"]=sum(v["coded_bytes"] for v in details.values())
        cost["R"]=(trials-fail)/trials
    else:
        source,result,cost["Bs"],work["touched"],details=geometry(topic,b)
    frame.cache_clear()
    cost.update(Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-wall,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol="next-phase-1",profile=PROFILE,topic=topic,arm=arm,contract=CONTRACTS[topic],
                source=digest(source),output=digest(result),checks=True,details=details,cost=cost,work=work)

def consistent(topic,arms):
    for a in arms:
        if a.get("profile")!=PROFILE or a.get("topic")!=topic or a.get("contract")!=CONTRACTS[topic] or not isinstance(a.get("details"),dict):
            return False
        if topic=="AMG-certainty":
            rows=[[n,k,ambiguity(n,k,a["arm"]=="B"),1<<n] for n,k in ((8,4),(16,8),(32,16),(64,32))]
            if a["details"].get("census")!=rows or a["work"].get("compute")!=rows[0][2]:
                return False
        elif topic=="AMG-invariance":
            if sum(v["changed"] for v in a["details"].values())!=a["work"]["touched"]:
                return False
        elif topic=="AMG-resilience":
            if set(a["details"])!=set(fixtures()) or any(v["trials"]!=390 or v["coded_bytes"]!=80 or not 0<=v["failed"]<=390 for v in a["details"].values()):
                return False
            rows=a["details"].values()
            if sum(v["failed"] for v in rows)!=a["work"]["unrecovered"] or sum(v["coded_bytes"] for v in rows)!=a["cost"]["Bs"] or a["cost"]["R"]!=(sum(v["trials"]-v["failed"] for v in rows)/sum(v["trials"] for v in rows)):
                return False
        else:
            if set(a["details"])!=({"noise"} if topic=="AMG-noise" else set(fixtures())):
                return False
            rows=a["details"].values()
            if sum(v["bytes"] for v in rows)!=a["cost"]["Bs"] or sum(v["logical_samples"] for v in rows)!=a["work"]["touched"]:
                return False
    return all(arms[i][k]==arms[j][k] for i,j in ((0,3),(1,2)) for k in ("details","work")) and all(
        arms[i]["cost"][k]==arms[j]["cost"][k] for i,j in ((0,3),(1,2)) for k in ("Bs","R"))
