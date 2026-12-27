"""Bounded offline storage and ARGUS studies.

All media, cache, allocator, commit and device behaviour below are explicit
models, not measurements of OS/ZFS/SAS/controller/physical-device behaviour.
Only the Python process CPU/wall/RSS are measured. No host path, hardware,
command, network or live store is read or changed. Model I/O is counted in
work.touched; physical I/O and energy are deliberately unknown.
"""
import hashlib
import json
import resource
import struct
import time
from collections import OrderedDict

PROTOCOL = "next-phase-1"
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")
TOPICS = {
    "ASI-01": ("ASI", "ASI-01: End-to-end model I/O instrumentation", "touched", "LAB-004, TADA archives"),
    "ASI-02": ("ASI", "ASI-02: Cooperative application and backing-store cache", "touched", "LAB-004, ATHENA"),
    "ASI-03": ("ASI", "ASI-03: Read-ahead and seek-aware write coalescing", "touched", "LAB-004, TADA archives"),
    "ASI-04": ("ASI", "ASI-04: Alignment and independently addressable data", "touched", "LAB-004, LAB-001"),
    "ASI-05": ("ASI", "ASI-05: Accounted known-structure archive containers", "Bs", "LAB-004, TADA archives"),
    "ASI-06": ("ASI", "ASI-06: Bounded virtual raw extent allocator", "touched", "LAB-004, TADA archives"),
    "ASI-07": ("ASI", "ASI-07: Interrupted writes and damage propagation", "touched", "LAB-004, SISYPHUS, PHOENIX"),
    "ASI-08": ("ASI", "ASI-08: Adaptive workload-driven prefetch policies", "touched", "LAB-004, ATHENA"),
    "argus-offline": ("ARGUS", "LAB-005: Offline identity and backup recovery", "touched", "ARGUS, PHOENIX, SISYPHUS"),
}
LIMITATIONS = {
    "ASI-01": "Immutable fixed-size records; index cost charged; no real I/O, mutable index or filesystem model.",
    "ASI-02": "Immutable block reads, explicit deterministic LRU model; not a claim about OS, ARC, controller or device cache cooperation.",
    "ASI-03": "One atomic batch, no intermediate read visibility, coalescing cannot change the last write per block; no real seek timing.",
    "ASI-04": "Fixed 512-byte modeled transfer units, cold independent records; padding consumes stored capacity; not measured media geometry.",
    "ASI-05": "Static archive model with one surviving manifest copy; common schema replicated; no claim about a real filesystem or simultaneous metadata loss.",
    "ASI-06": "Private fixed-capacity bytearray with explicit extent reservation and duplicated directory; no real device, allocation lifetime, sparse storage or crash guarantee.",
    "ASI-07": "Exactly specified interruption/bit-damage cases, old snapshot retained, simulated validated commit record; no physical atomicity or fsync guarantee.",
    "ASI-08": "Deterministic disjoint sequential and random-like traces, same finite cache; prefetch predictor observes only earlier demand, not real-device latency.",
    "argus-offline": "Generated identities and firmware/EEPROM byte fixtures only; no actual hardware identification, extraction, authenticity, flashing or restoration.",
}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def checksum(data):
    return hashlib.sha256(data).digest()


def blobs(count, size, tag):
    return [hashlib.shake_256(f"{tag}:{i}".encode()).digest(size) for i in range(count)]


def round_up(value, unit):
    return (value + unit - 1) // unit * unit


def io_probe():
    records = blobs(32, 512, "asi01")
    order = [(i * 17 + 7) % len(records) for i in range(128)]
    # Search opaque 32-byte identities in a scanned collection versus an index.
    keys = [checksum(r) for r in records]
    return records, keys, [keys[i] for i in order]


def asi01(b):
    records, keys, requests = io_probe()
    source = digest([list(map(bytes.hex, records)), list(map(bytes.hex, requests))])
    count, touched = 0, 0
    table = {}
    if b:
        for i, key in enumerate(keys):
            table[key] = i
            touched += 36  # input identity plus explicit ordinal in the serialized index
        touched += 36 * len(table)  # construct the persistent index
    result = []
    for key in requests:
        if b:
            i = table[key]
            touched += 36
            count += 1
        else:
            i = 0
            for i, seen in enumerate(keys):
                touched += 32
                count += 1
                if seen == key:
                    break
        value = records[i]
        touched += len(value)
        result.append(value.hex())
    expected = [records[keys.index(k)].hex() for k in requests]
    return source, result, expected == result and len(table) == (len(records) if b else 0), touched, count, len(records)*544+(len(table)*36), None, {}


class Cache:
    """Explicit least recently used block cache and modeled media transfers."""
    def __init__(self, data, capacity):
        self.data = data
        self.items = OrderedDict()
        self.capacity = capacity
        self.touched = 0
        self.requests = 0

    def get(self, index):
        if not 0 <= index < len(self.data):
            raise IndexError("outside model media")
        if index not in self.items:
            self.items[index] = self.data[index]
            self.touched += len(self.data[index])
            self.requests += 1
            if len(self.items) > self.capacity:
                self.items.popitem(last=False)
        self.items.move_to_end(index)
        return self.items[index]


def asi02(b):
    data = blobs(48, 512, "asi02")
    order = [i for j in range(16) for i in (2*j, 2*j+1, 2*j+2, 2*j+1, 2*j)]
    # Both sides have the same backing-cache capacity. A duplicate prefetch
    # request may hit the backing cache; only misses count as model media I/O.
    cache = Cache(data, 3)
    output = []
    commands = 0
    for index in order:
        output.append(cache.get(index).hex())
        # Baseline independently prefetches in two layers; B suppresses
        # speculative requests on discontinuous/reverse demand, including
        # those that would evict useful resident data.
        distance = (index-order[len(output)-2]) if len(output)>1 else 0
        guesses = ([index+1] if distance==1 else []) if b else [index+1, index+2]
        for guess in guesses:
            if guess < len(data):
                cache.get(guess)
                commands += 1
    expected = [data[i].hex() for i in order]
    return digest([list(map(bytes.hex, data)), order]), output, output == expected, cache.touched, cache.requests, None, None, {"prefetch_requests": commands}


def writes(data, updates, batch):
    # Reads of intermediate values are prohibited by the fixture contract.
    state = list(data)
    entries = sorted(dict(updates).items()) if batch else updates
    touched, ranges, previous = 0, 0, None
    for i, value in entries:
        if i != previous:  # repeated writes still incur transfer
            if previous is None or i != previous + 1:
                ranges += 1
        touched += len(value)
        state[i] = value
        previous = i
    return state, touched, ranges


def asi03(b):
    data = blobs(24, 512, "asi03-base")
    updates = [(i % 8, value) for i, value in enumerate(blobs(64, 512, "asi03-write"))]
    state, touched, ranges = writes(data, updates, b)
    expected = list(data)
    for i, value in updates:
        expected[i] = value
    # Same read intent in both arms: explicit contiguous range, exact reads.
    read_ids = list(range(12))
    got = b"".join(state[i] for i in read_ids)
    touched += len(got)
    output = [list(map(bytes.hex, state)), got.hex()]
    # Count logical command groupings, never report modeled seek as actual.
    return digest([list(map(bytes.hex, data)), [(i, v.hex()) for i, v in updates], read_ids]), output, state == expected and got == b"".join(expected[:12]), touched, ranges+(1 if b else len(read_ids)), None, None, {"write_ranges": ranges, "read_ranges": 1 if b else len(read_ids)}


def asi04(b):
    payloads = blobs(30, 900, "asi04")
    requests = list(range(0, len(payloads), 2)) + [i for i in range(1, len(payloads), 2)]
    directory, image = [], bytearray()
    for data in payloads:
        if b:
            image.extend(bytes(round_up(len(image), 512)-len(image)))
        directory.append((len(image), len(data), checksum(data)))
        image.extend(data)
    # A fixed 40-byte directory per record (offset, length, SHA256).
    manifest_size = 40*len(directory)
    # Last physical transfer unit padded for both arms in the model.
    image.extend(bytes(round_up(len(image),512)-len(image)))
    touched, result = manifest_size, []
    for i in requests:
        pos, length, expected = directory[i]
        start, end = pos//512*512, round_up(pos+length,512)
        chunk = image[start:end]
        touched += len(chunk)
        got = bytes(chunk[pos-start:pos-start+length])
        if checksum(got) != expected:
            raise ValueError("fixture corruption")
        result.append(got.hex())
    return digest([list(map(bytes.hex,payloads)),requests]), result, result==[payloads[i].hex() for i in requests], touched, len(requests), len(image)+manifest_size, None, {"transfer_unit_bytes":512}


SCHEMA = b"model-schema:fixed-byte-records;identity:u32;hash:sha256;v1".ljust(80, b"\0")


def manifest(entries, schema):
    body = schema + b"".join(struct.pack(">II", start, size)+sha for start,size,sha in entries)
    return body + checksum(body)


def valid_manifest(blob):
    return len(blob) >= 32 and checksum(blob[:-32]) == blob[-32:]


def archive(payloads, shared):
    """Static immutable archive, with explicitly replicated manifest bytes.

    Baseline per-object schema is stored redundantly; the candidate uses the
    replicated common schema. Both store offsets, lengths, SHA256 and schema.
    """
    image = bytearray()
    entries=[]
    for payload in payloads:
        if not shared:
            image.extend(SCHEMA)
        entries.append((len(image),len(payload),checksum(payload)))
        image.extend(payload)
    info=manifest(entries,SCHEMA)
    return image, info, info


def restore_archive(image,copies):
    info=next((x for x in copies if valid_manifest(x)),None)
    if info is None or not info.startswith(SCHEMA):
        return None
    body=info[len(SCHEMA):-32]
    if len(body)%40:
        return None
    result=[]
    for i in range(0,len(body),40):
        offset,size=struct.unpack(">II",body[i:i+8])
        payload=bytes(image[offset:offset+size])
        if len(payload)!=size or checksum(payload)!=body[i+8:i+40]:
            return None
        result.append(payload.hex())
    return result


def damaged(blob):
    value=bytearray(blob)
    value[0] ^= 1
    return value


def asi05(b):
    payloads=[v[:(128+(i*43)%383)] for i,v in enumerate(blobs(24,512,"asi05"))]
    image, first, second=archive(payloads,b)
    expected=list(map(bytes.hex,payloads))
    result=restore_archive(image,(first,second))
    checks=(result==expected and restore_archive(image,(damaged(first),second))==expected
            and restore_archive(image,(damaged(first),damaged(second))) is None)
    bitflip=bytearray(image)
    # Last byte is known payload in either representation.
    bitflip[-1] ^= 1
    checks=checks and restore_archive(bitflip,(first,second)) is None
    stored=len(image)+len(first)+len(second)
    return digest(expected), result, checks, stored, len(payloads), stored, None, {"manifest_copies":2,"manifest_bytes":len(first)}


class VirtualImage:
    """Fixed-size, private bytearray, with no access to any system device."""
    def __init__(self, size=64*1024):
        self.image=bytearray(size)
        self.end=0
        self.entries=[]
        self.touched=0

    def allocate(self, payload, unit):
        start=self.end
        size=round_up(len(payload),unit)
        if start+size>len(self.image):
            raise ValueError("virtual image capacity exhausted")
        self.image[start:start+size]=payload+bytes(size-len(payload))
        self.end=start+size
        self.entries.append((start,len(payload),checksum(payload)))
        self.touched+=size

    def read(self, index, unit):
        start,length,sha=self.entries[index]
        self.touched+=round_up(length,unit)
        payload=bytes(self.image[start:start+length])
        if checksum(payload)!=sha:
            raise ValueError("virtual extent corrupted")
        return payload


def recover_extent_index(image, copies, unit, metadata_end=4096):
    """Validate serialized extent metadata, then recreate a bounded index.

    Returns None for malformed directories or overlapping/out-of-range
    allocations. A surviving manifest alone is insufficient to trust data:
    readback verifies each payload separately.
    """
    info=next((x for x in copies if valid_manifest(x)),None)
    if info is None or not info.startswith(SCHEMA):
        return None
    body=info[len(SCHEMA):-32]
    if len(body)%40:
        return None
    entries=[]
    previous=metadata_end
    for i in range(0,len(body),40):
        start,length=struct.unpack(">II",body[i:i+8])
        end=start+round_up(length,unit)
        if start<previous or start%unit or length==0 or end>len(image):
            return None
        entries.append((start,length,body[i+8:i+40]))
        previous=end
    return entries


def asi06(b):
    unit=512 if b else 4096
    payloads=[v[:(512+i*53)] for i,v in enumerate(blobs(12,2048,"asi06"))]
    order=[5,0,11,3,7,2,1,6,4,10,8,9]
    # Reserve independent metadata capacity in both arms. This is an explicitly
    # virtual device; its entire capacity is counted, not just occupied bytes.
    image=VirtualImage()
    image.end=4096
    for payload in payloads:
        image.allocate(payload,unit)
    directory=manifest(image.entries,SCHEMA)
    assert 2*len(directory)<=4096
    image.image[:2*len(directory)]=directory+directory
    image.touched+=4096  # identical reserved metadata writes
    copies=(bytes(image.image[:len(directory)]),bytes(image.image[len(directory):2*len(directory)]))
    expected_index=list(image.entries)
    # Replay directory from serialized bytes, not the allocator's transient
    # internal state. Corrupting a single manifest must not lose the index.
    rebuilt=recover_extent_index(image.image,(damaged(copies[0]),copies[1]),unit)
    if rebuilt is None:
        raise ValueError("fixture extent directory did not recover")
    image.entries=rebuilt
    image.touched+=len(copies[0])+len(copies[1])
    result=[image.read(i,unit).hex() for i in order]
    expected=[payloads[i].hex() for i in order]
    # Allocation failure leaves the prior extents and directory unchanged.
    before=(image.end,len(image.entries),checksum(image.image))
    try:
        image.allocate(bytes(len(image.image)),unit)
    except ValueError:
        rejected=True
    else:
        rejected=False
    checks=result==expected and rejected and before==(image.end,len(image.entries),checksum(image.image))
    checks=checks and rebuilt==expected_index and recover_extent_index(
        image.image,(damaged(copies[0]),damaged(copies[1])),unit) is None
    bad=manifest([(0,512,checksum(bytes(512)))],SCHEMA)
    checks=checks and recover_extent_index(image.image,(bad,bad),unit) is None
    return digest([list(map(bytes.hex,payloads)),order]),result,checks,image.touched,len(order)+len(payloads),len(image.image),None,{"allocation_unit":unit,"occupied_bytes":image.end,"capacity_bytes":len(image.image)}


def recovery_state(old, change, staged, marker, delta):
    """Commit validity is an explicit model; old version remains available."""
    if not valid_manifest(marker) or marker[:-32]!=checksum(staged):
        return old
    if delta:
        if len(staged)<4 or not 0<=change<len(old):
            return old
        index, value=struct.unpack(">I",staged[:4])[0],staged[4:]
        if index!=change or len(value)!=len(old[index]):
            return old
        state=list(old)
        state[index]=value
        return state
    block_size=len(old[0])
    if len(staged)!=len(old)*block_size:
        return old
    return [staged[i:i+block_size] for i in range(0,len(staged),block_size)]


def asi07(b):
    old=blobs(16,512,"asi07-old")
    change=7
    value=blobs(1,512,"asi07-new")[0]
    expected=list(old)
    expected[change]=value
    staged=struct.pack(">I",change)+value if b else b"".join(expected)
    marker=checksum(staged)
    marker+=checksum(marker)
    cases=[(b"",b""),(staged[:len(staged)//2],b""),(staged,b""),
           (staged,marker[:16]),(staged,marker),(damaged(staged),marker),(staged,damaged(marker))]
    answer=[]
    touched=0
    for body,record in cases:
        # Logical write bytes plus recovered block read bytes. Full baseline
        # checks old/new intact result; delta uses the same explicit readback.
        got=recovery_state(old,change,body,record,b)
        answer.append(list(map(bytes.hex,got)))
        touched+=len(body)+len(record)+sum(map(len,got))
    oracle=[list(map(bytes.hex,expected if i==4 else old)) for i in range(len(cases))]
    checks=answer==oracle
    stored=sum(map(len,old))+len(staged)+len(marker)
    return digest([list(map(bytes.hex,old)),change,value.hex(),list(range(7))]),answer,checks,touched,len(cases),stored,1.0 if checks else 0.0,{"fault_cases":len(cases),"commit_record_bytes":len(marker)}


def replay_prefetch(data, trace, adaptive):
    cache=Cache(data,5)
    result=[]; prev=None; streak=0; speculative=0
    for i in trace:
        result.append(cache.get(i).hex())
        streak=(streak+1) if prev is not None and i==prev+1 else 0
        # Reactive policy: repeatable sequential demand enables prefetch,
        # else don't guess. Both fit the identical five-entry cache.
        if (not adaptive or streak>=2) and i+1<len(data):
            cache.get(i+1)
            speculative+=1
        prev=i
    return result,cache.touched,speculative,cache.requests


def asi08(b):
    data=blobs(64,512,"asi08")
    traces=[list(range(32)),[(i*19+7)%64 for i in range(64)],list(range(17,34))*2]
    output=[]; touched=0; requests=0; speculative=0
    for trace in traces:
        result,reads,guesses,count=replay_prefetch(data,trace,b)
        output.append(result)
        touched+=reads
        requests+=count
        speculative+=guesses
    expected=[[data[i].hex() for i in trace] for trace in traces]
    return digest([list(map(bytes.hex,data)),traces]),output,output==expected,touched,requests,None,None,{"prefetch_requests":speculative,"trace_count":len(traces)}


def identity(i):
    return ("synthetic-vendor",f"rev-{i%4}",f"unit-{i:04d}")


def backup_digest(name, firmware, eeprom):
    """Bind exact device identity and component boundaries to the fixture manifest."""
    return checksum(json.dumps(name, separators=(",", ":")).encode()+b"\0"+
                    struct.pack(">II",len(firmware),len(eeprom))+firmware+eeprom)


def backup(records, wanted, indexed):
    # Matching a model/serial does not authorize restoration. Reject unknown
    # or ambiguous identity and verify all selected data against the manifest.
    index={}
    touched=0
    if indexed:
        for row in records:
            index.setdefault(row[0],[]).append(row)
            touched+=len(json.dumps(row[0]).encode())+4
    matches=[]
    for expected in wanted:
        if indexed:
            options=index.get(expected,[])
            touched+=len(json.dumps(expected).encode())+4
        else:
            options=[]
            for row in records:
                touched+=len(json.dumps(row[0]).encode())+4
                if row[0]==expected:
                    options.append(row)
        if len(options)!=1:
            matches.append(None)
            continue
        name,firmware,eeprom,sha=options[0]
        touched+=len(firmware)+len(eeprom)+len(sha)
        matches.append([firmware.hex(),eeprom.hex()] if backup_digest(name,firmware,eeprom)==sha else None)
    return matches,touched


def argus(b):
    records=[]
    for i,(firmware,eeprom) in enumerate(zip(blobs(32,512,"argus-fw"),blobs(32,128,"argus-eeprom"))):
        records.append((identity(i),firmware,eeprom,backup_digest(identity(i),firmware,eeprom)))
    # Model corrupt backup data, unknown serial, identical duplicate serial,
    # mismatched device revision. All must reject, with no restore action.
    name,fw,ep,sha=records[8]
    records[8]=(name,bytes(damaged(fw)),ep,sha)
    name,fw,ep,sha=records[9]
    records[9]=(name,fw,bytes(damaged(ep)),sha)
    records.append(records[12])
    wanted=[identity(i) for i in range(32)]*4+[identity(99),("synthetic-vendor","wrong-revision","unit-0004")]
    result,touched=backup(records,wanted,b)
    oracle=[]
    for name in wanted:
        if name in (identity(8),identity(9),identity(12),identity(99),("synthetic-vendor","wrong-revision","unit-0004")):
            oracle.append(None)
        else:
            item=records[int(name[2].split("-")[1])]
            oracle.append([item[1].hex(),item[2].hex()])
    source=digest([[(name,fw.hex(),ep.hex(),sha.hex()) for name,fw,ep,sha in records],wanted])
    return source,result,result==oracle,touched,len(wanted),None,None,{"rejected":sum(x is None for x in result),"identity_count":len(records)}


PROBES={"ASI-01":asi01,"ASI-02":asi02,"ASI-03":asi03,"ASI-04":asi04,"ASI-05":asi05,
        "ASI-06":asi06,"ASI-07":asi07,"ASI-08":asi08,"argus-offline":argus}


def probe(topic,arm):
    if topic not in PROBES or arm not in ("A","B"):
        raise ValueError("Unknown storage comparison")
    start,cpu=time.perf_counter(),time.process_time()
    source,result,checks,touched,count,stored,recovery,detail=PROBES[topic](arm=="B")
    cost=dict.fromkeys(COSTS)
    cost.update(Bs=stored,R=recovery,Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol=PROTOCOL,arm=arm,source=source,output=digest(result),checks=bool(checks),
                cost=cost,work=dict(compute=count,touched=touched),
                scope="Deterministic offline model; work.touched=model logical transfer bytes; Bio and E unmeasured",
                limitations=LIMITATIONS[topic],detail=detail)
