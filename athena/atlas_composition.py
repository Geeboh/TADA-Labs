"""A follow-up to RAD-14. Hold the histogram fixed and change only order."""
from random import Random
from zlib import compress, decompressobj, error

from . import atlas_radix as r

TOPICS = {
    "BIT-06": ("RA", "Does adding local alphabet options beat raw and zlib?", "Bs", "FRA-01, LAB-002, LAB-003")
}
CONTRACTS = {
    "BIT-06": dict(domain="127 periodic, 127 shuffled 256-byte blocks. Same three-value histogram per scale.",
                   semantics="Raw or zlib versus also permitting local alphabets with or without a second zlib layer.",
                   limits="Synthetic follow-up to RAD-14. Depth bounded to two. Both arms pay eight bytes per frame. No claim for natural data."),
}


def _decode(packet):
    mode, count, body = r._read(packet, 4)
    if mode > 3 or count != 256:
        raise ValueError("Unknown composite profile")
    if mode & 1:
        inflater = decompressobj()
        try:
            body = inflater.decompress(body, 514)
        except error as exc:
            raise ValueError("Broken payload") from exc
        if not inflater.eof or inflater.unused_data or len(body) > 513:
            raise ValueError("Incorrect compressed length")
    if mode >= 2:
        return r._read_alphabet(body, count)
    if len(body)!=count:
        raise ValueError("Incorrect raw length")
    return [v-256 if v>127 else v for v in body]


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown composition study")
    source, output, results = [], [], {}
    for name in ("periodic","shuffled"):
        sizes, chosen = [0]*(2 if arm=="A" else 4), [0]*4
        total = 0
        for s in range(1,128):
            data = [-s,0,s,0]*64
            if name == "shuffled":
                Random(1928+s).shuffle(data)
            raw = bytes(v % 256 for v in data)
            options = [raw,compress(raw,9)]
            if arm=="B":
                local = r._alphabet(data)
                options.extend((local,compress(local,9)))
            packets = [r._frame(4,i,256,body) for i,body in enumerate(options)]
            winner = min(packets,key=len)
            for i,p in enumerate(packets):
                sizes[i] += len(p)
            total += len(winner)
            chosen[winner[1]] += 1
            source.append(data)
            output.append(_decode(winner))
        results[name] = dict(selected_bytes=total, forced_bytes=sizes, mode_counts=chosen)
    return dict(source=source,output=output,checks=output==source,
                Bs=sum(v["selected_bytes"] for v in results.values()),details=results)
