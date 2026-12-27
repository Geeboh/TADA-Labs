"""Bounded, offline CE and ER studies.

The matched arms answer exactly the same declared question, using integer
arithmetic and synthetic inputs only. Structural counters are operation/item
counts, not timings or physical I/O. Each report includes its narrow contract;
no result is an admission of a production change or a general theorem.
"""
import hashlib
import json
import resource
import time
from itertools import permutations

PROTOCOL = "next-phase-1"
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")

TOPICS = {
    "CE-01": ("CE", "Canonical expression identities and equivalence classes", "compute", "LAB-F01/FRA-01, METHODS"),
    "CE-02": ("CE", "Independently checked algebraic rewrite", "compute", "LAB-F01/FRA-01, EXTRACTION"),
    "CE-03": ("CE", "Proof-constrained irrelevant input elimination", "compute", "LAB-001, FRA-01"),
    "CE-04": ("CE", "Dependency-aware incremental recomputation", "compute", "ATHENA, TADA"),
    "CE-05": ("CE", "Content-addressed intermediate reuse", "compute", "ATHENA, LAB-F01"),
    "CE-06": ("CE", "Transform fusion without materialisation", "touched", "LAB-001, LAB-003"),
    "CE-07": ("CE", "Exact run-length-domain queries", "touched", "FRA-01, TESSERA"),
    "CE-08": ("CE", "Compatible evaluator replacement on immutable frames", "compute", "FRA-01, LAB-F01"),
    "ER-01": ("ER", "Observation independence versus observation quantity", "touched", "LAB-F01/FRA-01, SISYPHUS"),
    "ER-02": ("ER", "Dual-purpose query and recovery metadata", "Bs", "LAB-001, SISYPHUS"),
    "ER-03": ("ER", "Protected secondary meaning in equivalent expressions", "Bs", "LAB-F01/FRA-01, SISYPHUS"),
    "ER-04": ("ER", "Progressive certainty before reconstruction", "compute", "LAB-003, PHOENIX"),
    "ER-05": ("ER", "Functional survival of declared queries after partial loss", "Bs", "TADA, SISYPHUS"),
    "ER-06": ("ER", "Simulated heterogeneous fragment distribution", "Bs", "PHOENIX, SISYPHUS"),
    "ER-07": ("ER", "Integrity, ambiguity and independent recovery witnesses", "compute", "ARGUS, SISYPHUS"),
    "ER-08": ("ER", "Long-term evaluator compatibility and recoverability", "compute", "FRA-01, PHOENIX"),
}

CONTRACTS = {
    "CE-01": ("Exact signed integer addition, three terms and inputs -8..8", "Commutativity/associativity of integer addition; do not apply to subtraction, floating-point reassociation or overflow."),
    "CE-02": ("Exact integers -128..127, constant factor 6", "Distributive rewrite; no rounding, bounded overflow or mixed factors."),
    "CE-03": ("Exact integer tile differences with shared offsets -4..4, cells -8..8", "Only the internal difference observable is invariant; clipping, differing offsets and absolute values are not."),
    "CE-04": ("64 integer terms, sum of squares after 32 single-cell replacements", "Dependency graph contains only independent square terms and exact summation; replaced index must be known."),
    "CE-05": ("Repeated immutable synthetic byte blocks, SHA-256 evaluator context", "Cache key covers bytes, domain, evaluator version and parameter; identities computed once for immutable blocks and counted with evaluator SHA calls. Equal decoded values alone are insufficient."),
    "CE-06": ("Two exact integer affine maps over 256 signed cells", "Composition preserves order and exact integer semantics; rounding and clipping do not generally commute."),
    "CE-07": ("Nonnegative lengths and exact signed RLE values in a small framed fixture", "Count, sum and positional weighted sum only; malformed lengths rejected. Not a general compressed-domain evaluator."),
    "CE-08": ("Immutable v1 affine bytecode; signed integer inputs -64..63", "Restricted add/multiply instructions, no intermediate overflow, masks or rounding; reject unknown versions/opcodes."),
    "ER-01": ("Affine sequences a+b*i mod 256, independent adjacent observations", "Two adjacent observations determine a and b; 128 even-position observations cannot distinguish slopes differing by 128."),
    "ER-02": ("16x16 byte grid; intact 16-bit row/column sums and one known erased row", "Exact known erasure only; multiple row losses can be ambiguous, unknown corruption is not certified."),
    "ER-03": ("Seven-bit coefficient and one protected order bit in equivalent integer expressions", "Canonicalisation can erase secondary order information; independent integrity digest detects changed tagged payload, not arbitrary recovery."),
    "ER-04": ("Exact known prefixes of 64 values in [-8,8]; sum interval", "Bounds require a correct declared range; correlated missingness does not narrow the interval on its own."),
    "ER-05": ("Exact row-sum queries on 16x16 bytes after exactly one known row erasure", "Retained summaries answer declared aggregates only, not arbitrary values or full reconstruction."),
    "ER-06": ("Two independent data shards and one XOR shard on three simulated routes; one known route loss", "Integrity witness independent and intact; correlated losses and unknown corruption are not covered by this erasure claim."),
    "ER-07": ("One byte in [0,255] and optional intact independent residues mod 16 and mod 17", "Return all consistent candidates; missing or contradictory witnesses are explicit, never silently choose one."),
    "ER-08": ("Immutable v1 exact signed affine records and a known independent integrity digest", "Independent recovery parser for this declared format; unsupported versions, truncation and digest mismatch are rejected."),
}


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def tile():
    return [[(r*31+c*13+r*c)%256 for c in range(16)] for r in range(16)]


def ce01(b, work, cost):
    # Independent operand order and parenthesis variants of exact expressions.
    variants=[]
    for ordering in permutations((0,1,2)):
        variants.extend((("+",("+",ordering[0],ordering[1]),ordering[2]),
                         ("+",ordering[0],("+",ordering[1],ordering[2]))))
    values=[(x,y,z) for x in range(-8,9) for y in range(-8,9) for z in range(-8,9)]
    def normal(expr):
        if isinstance(expr,int):
            return (expr,)
        if expr[0]!="+":
            raise ValueError("Unsupported equivalence operator")
        return tuple(sorted(normal(expr[1])+normal(expr[2])))
    def evaluate(expr,v):
        if isinstance(expr,int):
            return v[expr]
        work["compute"]+=1
        return evaluate(expr[1],v)+evaluate(expr[2],v)
    cache={}
    result=[]
    for v in values:
        out=[]
        for expr in variants:
            if b:
                key=(v,normal(expr))
                if key not in cache:
                    cache[key]=evaluate(expr,v)
                out.append(cache[key])
            else:
                out.append(evaluate(expr,v))
        result.append(out)
    try:
        normal(("-",0,1))
        rejected=False
    except ValueError:
        rejected=True
    checks=rejected and all(all(x==sum(v) for x in out) for v,out in zip(values,result))
    return [variants,values],result,checks


def ce02(b,work,cost):
    values=list(range(-128,128))
    result=[]
    for x in values:
        # Unfolded addition chain vs exact factorization.
        if b:
            result.append(6*x)
            work["compute"]+=1
        else:
            v=x
            for _ in range(5):
                v+=x
                work["compute"]+=1
            result.append(v)
    # Independent closed-form equality over the complete finite input domain.
    checks=all(value==sum([x]*6) for x,value in zip(values,result))
    checks &= (6*7 != sum([7]*5+[8]))
    return [values,6],result,checks


def ce03(b,work,cost):
    fixture=[(x,y,k) for x in range(-8,9) for y in range(-8,9) for k in range(-4,5)]
    result=[]
    for x,y,k in fixture:
        if b:
            result.append(y-x)
            work["compute"]+=1
        else:
            result.append((y+k)-(x+k))
            work["compute"]+=3
    def clip(x): return min(8,max(-8,x))
    checks=all(v==y-x for v,(x,y,k) in zip(result,fixture))
    checks &= (clip(8+2)-clip(7+2)!=8-7) and ((5+3)-(2+2)!=5-2)
    return fixture,result,checks


def ce04(b,work,cost):
    initial=list(range(-32,32))
    changes=[((i*7)%64, i-16) for i in range(32)]
    current=initial[:]
    result=[]
    if b:
        terms=[x*x for x in current]
        work["compute"]+=len(terms)
        total=sum(terms)
        work["compute"]+=len(terms)-1
        for index,value in changes:
            new=value*value
            total=total-terms[index]+new
            terms[index]=new
            work["compute"]+=3
            result.append(total)
    else:
        for index,value in changes:
            current[index]=value
            result.append(sum(x*x for x in current))
            work["compute"]+=2*len(current)-1
    oracle=[]
    current=initial[:]
    for index,value in changes:
        current[index]=value
        oracle.append(sum(x*x for x in current))
    checks=result==oracle and result[0]!=sum(x*x for x in initial) # stale dependency differs.
    return [initial,changes],result,checks


def ce05(b,work,cost):
    blocks=[hashlib.shake_256(bytes([i])).digest(64) for i in range(8)]
    contexts=[("signed-v1",0),("signed-v1",1),("signed-v2",0)]
    requests=[(i,c) for c in contexts for i in list(range(8))*8]
    cache={}
    result=[]
    def operation(data,context):
        # The context changes the actual evaluator result, not just the cache key.
        return hashlib.sha256(data+json.dumps(context).encode()).hexdigest()
    # One immutable content identity per block includes all key SHA calls,
    # while the reference evaluates directly without cache overhead.
    identities=[hashlib.sha256(data).digest() for data in blocks] if b else []
    work["compute"]+=len(identities)
    for i,context in requests:
        data=blocks[i]
        if not b:
            result.append(operation(data,context))
            work["compute"]+=1
            continue
        key=(identities[i],data,context,"exact-bytes")
        if key not in cache:
            cache[key]=operation(data,context)
            work["compute"]+=1
        result.append(cache[key])
    oracle=[operation(blocks[i],ctx) for i,ctx in requests]
    checks=result==oracle and operation(blocks[0],contexts[0])!=operation(blocks[0],contexts[1])
    return [[x.hex() for x in blocks],requests],result,checks


def ce06(b,work,cost):
    values=list(range(-128,128))
    # Affine first map followed by second; retain order.
    if b:
        result=[(3*x+7)*(-2)+1 for x in values]
        work["touched"]=len(values)
    else:
        intermediate=[3*x+7 for x in values]
        result=[(-2)*v+1 for v in intermediate]
        work["touched"]=len(values)+len(intermediate)
    oracle=[-6*x-13 for x in values]
    checks=result==oracle and ((-2)*(3*2+7)+1 != 3*((-2)*2+1)+7)
    return [values,[3,7,-2,1]],result,checks


def rle_query(runs, compressed, work):
    if any(type(v)!=int or type(n)!=int or not 0<=n<=128 for v,n in runs):
        raise ValueError("Invalid RLE")
    if compressed:
        pos=0; total=0; weighted=0
        for v,n in runs:
            total+=v*n
            weighted+=v*n*(2*pos+n-1)//2
            pos+=n
            work["touched"]+=1
        return [pos,total,weighted]
    data=[v for v,n in runs for _ in range(n)]
    work["touched"]+=len(data)
    return [len(data),sum(data),sum(i*v for i,v in enumerate(data))]


def ce07(b,work,cost):
    runs=[(i-16,i+17) for i in range(32)]+[(4,0)]
    result=rle_query(runs,b,work)
    oracle=rle_query(runs,False,{"touched":0})
    try:
        rle_query([(2,-1)],b,{"touched":0})
        rejected=False
    except ValueError:
        rejected=True
    return runs,result,result==oracle and rejected


def decode_affine(frame):
    # v1 bytes: version, opcode/biased signed-byte operand pairs. Fixed exact integer semantics.
    if not frame or frame[0]!=1 or len(frame)<3 or len(frame)%2!=1:
        raise ValueError("Bad frame header")
    ops=tuple((frame[i],frame[i+1]-128) for i in range(1,len(frame),2))
    if any(op not in (1,2) for op,_ in ops):
        raise ValueError("Bad opcode")
    return ops


def independent_affine(frame,x):
    if frame[:1]!=b"\x01" or len(frame)<3 or (len(frame)-1)%2:
        raise ValueError("Unsupported stream")
    # Separately interpret directly from immutable bytes.
    for opcode, encoded in zip(frame[1::2],frame[2::2]):
        v=encoded-128
        if opcode==1:
            x+=v
        elif opcode==2:
            x*=v
        else:
            raise ValueError("Unsupported opcode")
    return x


def compiled_affine(frame):
    m,k=1,0
    for op,v in decode_affine(frame):
        if op==1:
            k+=v
        else:
            m*=v;k*=v
    return m,k


def ce08(b,work,cost):
    frame=bytes((1,1,131,2,126,1,135,2,132))
    values=list(range(-64,64))
    before=hashlib.sha256(frame).digest()
    if b:
        m,k=compiled_affine(frame)
        # One addition per ADD, two multiplications per MUL at compilation.
        work["compute"]+=6
        result=[m*x+k for x in values]
        work["compute"]+=2*len(values)
    else:
        result=[independent_affine(frame,x) for x in values]
        work["compute"]+=4*len(values)
    checks=result==[independent_affine(frame,x) for x in values] and hashlib.sha256(frame).digest()==before
    for bad in [b"\x02"+frame[1:],frame[:-1],b"\x01\xff\x80"]:
        try:
            compiled_affine(bad) if b else independent_affine(bad,0)
            checks=False
        except ValueError:
            pass
    cost["Bs"]=len(frame)
    return [frame.hex(),values],result,checks


def er01(b,work,cost):
    cases=[(a,s) for a in [0,37,255] for s in [0,1,42,127,128,255]]
    result=[]
    for a,s in cases:
        if b:
            observed=[a%256,(a+s)%256]
            found=[observed[0],(observed[1]-observed[0])%256]
            work["touched"]+=2
        else:
            # Read all samples and recover coefficient independently by membership.
            observed=[(a+s*i)%256 for i in range(256)]
            work["touched"]+=len(observed)
            matches=[k for k in range(256) if all((observed[0]+k*i)%256==v for i,v in enumerate(observed))]
            found=[observed[0],matches[0]] if len(matches)==1 else None
        result.append(found)
    even=lambda slope: [(37+slope*i)%256 for i in range(0,256,2)]
    checks=result==[list(x) for x in cases] and even(7)==even(135) and (37+7)%256!=(37+135)%256
    return cases,result,checks


def er02(b,work,cost):
    data=tile()
    rs=[sum(row) for row in data]
    cs=[sum(col) for col in zip(*data)]
    parity=[0]*16
    if not b:
        for row in data:
            for i,v in enumerate(row): parity[i]^=v
    # Both retain 32 exact 16-bit query sums; A additionally stores parity.
    cost["Bs"]=16*16+2*(len(rs)+len(cs))+(0 if b else 16)
    result=[]
    for i in range(len(data)):
        remaining=data[:i]+data[i+1:]
        if b:
            recovered=[total-sum(col) for total,col in zip(cs,zip(*remaining))]
        else:
            recovered=parity[:]
            for row in remaining:
                for k,v in enumerate(row): recovered[k]^=v
        result.append([rs,cs,recovered])
    # Distinct 2x2 tiles share all row and column sums.
    controls=[[1,0],[0,1]],[[0,1],[1,0]]
    ambiguity=(controls[0]!=controls[1] and [sum(x) for x in controls[0]]==[sum(x) for x in controls[1]]
               and [sum(x) for x in zip(*controls[0])]==[sum(x) for x in zip(*controls[1])])
    checks=result==[[rs,cs,row] for row in data] and ambiguity
    cost["R"]=sum(rec[2]==row for rec,row in zip(result,data))/len(data)
    return data,result,checks


def er03(b,work,cost):
    # Same denotation a*x+2 for both expression orders. One order bit is secondary protected information.
    tagged=[(a,order) for a in range(128) for order in (0,1)]
    expected=bytes(v for pair in tagged for v in pair)
    witness=hashlib.sha256(expected).digest()
    if b:
        stored=bytes(a|(order<<7) for a,order in tagged)
        decoded=[(v&127,v>>7) for v in stored]
        normalised=bytes(v&127 for v in stored)
        lost=[(v&127,v>>7) for v in normalised]
    else:
        stored=expected
        decoded=list(zip(stored[::2],stored[1::2]))
        lost=[(a,0) for a,_ in decoded]
    cost["Bs"]=len(stored)+len(witness)
    def interpret(a,order,x):
        return 2+a*x if order else a*x+2
    result=[[a,order,[interpret(a,order,x) for x in (-3,0,8)]] for a,order in decoded]
    checks=(decoded==tagged and hashlib.sha256(bytes(v for pair in decoded for v in pair)).digest()==witness
            and hashlib.sha256(bytes(v for pair in lost for v in pair)).digest()!=witness
            and all(interpret(a,o,3)==interpret(a,0,3) for a,o in lost))
    return tagged,result,checks


def er04(b,work,cost):
    data=[i%17-8 for i in range(64)]
    result=[]
    current=0
    for i in range(len(data)+1):
        if b:
            if i:
                current+=data[i-1]
                work["compute"]+=1
        else:
            current=sum(data[:i])
            work["compute"]+=max(0,i-1)
        count=len(data)-i
        result.append([current-8*count,current+8*count])
    true=sum(data)
    checks=all(lo<=true<=hi for lo,hi in result) and result[-1]==[true,true]
    checks &= all(a<=c<=d<=z for (a,z),(c,d) in zip(result,result[1:]))
    # If the declared range is violated, the guarantee can fail immediately.
    checks &= sum([9]*8)>8*8
    return data,result,checks


def er05(b,work,cost):
    data=tile()
    sums=[sum(row) for row in data]
    # A retains full backup; B retains exact uint16 per-row summary. Both answer
    # contiguous row-sum queries after one known missing row.
    cost["Bs"]=16*16+(2*len(sums) if b else 16*16)
    backup=[row[:] for row in data] if not b else None
    result=[]
    for missing in range(len(data)):
        surviving={i:row for i,row in enumerate(data) if i!=missing}
        answers=[]
        for lo,hi in [(0,16),(missing,missing+1),(0,missing),(missing,16)]:
            if b:
                answers.append(sum(sums[lo:hi]))
            else:
                answers.append(sum(sum(surviving[i] if i in surviving else backup[i]) for i in range(lo,hi)))
        result.append(answers)
    oracle=[[sum(sums),sums[i],sum(sums[:i]),sum(sums[i:])] for i in range(len(sums))]
    checks=result==oracle and [1,2]!=[2,1] and sum([1,2])==sum([2,1])
    return data,result,checks


def xor(left,right):
    if len(left)!=len(right): raise ValueError("Mismatched shard")
    return bytes(a^b for a,b in zip(left,right))


def er06(b,work,cost):
    shards=[hashlib.shake_256(bytes([i])).digest(64) for i in (5,9)]
    left,right=shards
    combined=left+right
    witness=hashlib.sha256(combined).digest()
    # Device/routes are simulated without OS or hardware access.
    packets=([left,right,xor(left,right)] if b else [combined,combined,b""])
    cost["Bs"]=sum(map(len,packets))+len(witness)
    def recover(alive):
        lost=set(range(3))-set(alive)
        if len(lost)!=1 or not set(alive)<=set(range(3)):
            raise ValueError("Unsupported loss model")
        if b:
            if lost=={0}:
                recovered=xor(alive[1],alive[2])+alive[1]
            elif lost=={1}:
                recovered=alive[0]+xor(alive[0],alive[2])
            else:
                recovered=alive[0]+alive[1]
        else:
            recovered=next(value for value in alive.values() if value)
        if hashlib.sha256(recovered).digest()!=witness:
            raise ValueError("Independent integrity mismatch")
        return recovered
    result=[]
    for lost in range(3):
        alive={i:x for i,x in enumerate(packets) if i!=lost}
        result.append(recover(alive).hex())
    checks=all(hashlib.sha256(bytes.fromhex(v)).digest()==witness for v in result)
    # Two correlated route losses fall outside this model; an intact witness
    # detects damage even with only one erased route.
    damaged={1:packets[1],2:packets[2]}
    damaged[1]=bytes([damaged[1][0]^1])+damaged[1][1:]
    for bad in ({0:packets[0]},damaged):
        try:
            recover(bad)
            checks=False
        except ValueError:
            pass
    cost["R"]=sum(x==combined.hex() for x in result)/3
    return [x.hex() for x in shards],result,checks


def candidates(a,b,optimized,work):
    if a is not None and (type(a)!=int or not 0<=a<16): raise ValueError("Invalid witness a")
    if b is not None and (type(b)!=int or not 0<=b<17): raise ValueError("Invalid witness b")
    domain=range(a,256,16) if optimized and a is not None else (range(b,256,17) if optimized and b is not None else range(256))
    result=[]
    for x in domain:
        work["compute"]+=1
        if (a is None or x%16==a) and (b is None or x%17==b):
            result.append(x)
    return result


def er07(b,work,cost):
    queries=[(v%16,v%17) for v in range(256)]+[(None,3),(4,None),(None,None),(15,16),(0,16)]
    result=[candidates(a,c,b,work) for a,c in queries]
    oracle=[candidates(a,c,False,{"compute":0}) for a,c in queries]
    checks=result==oracle and result[:256]==[[i] for i in range(256)]
    checks &= len(result[-5])>1 and len(result[-4])>1 and not result[-2]
    try:
        candidates(16,None,b,{"compute":0})
        checks=False
    except ValueError:
        pass
    return queries,result,checks


def er08(b,work,cost):
    # Archival record: immutable versioned exact affine stream, intact independent digest.
    frames=[bytes((1,1,128+k,2,130,1,126)) for k in range(8)]
    tests=list(range(-16,16))
    witness=[hashlib.sha256(frame).hexdigest() for frame in frames]
    cost["Bs"]=sum(map(len,frames))+32*len(witness)
    result=[]
    for frame,expected in zip(frames,witness):
        if b:
            if hashlib.sha256(frame).hexdigest()!=expected:
                raise ValueError("Damaged record")
            m,k=compiled_affine(frame)
            work["compute"]+=5+len(tests)*2
            result.append([m*x+k for x in tests])
        else:
            values=[]
            for x in tests:
                if hashlib.sha256(frame).hexdigest()!=expected:
                    raise ValueError("Damaged record")
                values.append(independent_affine(frame,x))
                work["compute"]+=1+3 # integrity evaluation plus three decoded instructions
            result.append(values)
    checks=result==[[independent_affine(f,x) for x in tests] for f in frames]
    for corrupt in (b"\x02"+frames[0][1:],frames[0][:-1],frames[0][:-1]+b"\x81"):
        checks &= hashlib.sha256(corrupt).hexdigest()!=witness[0]
    for invalid in (b"\x02"+frames[0][1:],frames[0][:-1]):
        try:
            compiled_affine(invalid) if b else independent_affine(invalid,0)
            checks=False
        except ValueError:
            pass
    return [[f.hex() for f in frames],witness,tests],result,checks


STUDIES = dict(zip(TOPICS,(ce01,ce02,ce03,ce04,ce05,ce06,ce07,ce08,
                          er01,er02,er03,er04,er05,er06,er07,er08)))


def probe(topic,arm):
    if topic not in STUDIES or arm not in ("A","B"):
        raise ValueError("Unknown comparison")
    start=time.perf_counter(); cpu=time.process_time()
    cost=dict.fromkeys(COSTS)
    work=dict(compute=0,touched=0)
    fixture,result,checks=STUDIES[topic](arm=="B",work,cost)
    cost.update(Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    domain,limitations=CONTRACTS[topic]
    return dict(protocol=PROTOCOL,arm=arm,source=digest(fixture),output=digest(result),
                checks=bool(checks),cost=cost,work=work,
                contract=dict(domain=domain,limits=limitations,work_units="Declared operations or items; no physical I/O estimate",
                              stored_bytes="Logical encoded payload and named metadata; not filesystem allocation"))
