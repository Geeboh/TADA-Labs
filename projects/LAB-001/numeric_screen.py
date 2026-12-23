"""Deterministic Float32 characterization and framed lossless screening."""

import importlib.metadata
import json
import math
import struct
import time
import zlib
from collections import Counter
_HEADER = struct.Struct("<4sBIIIII")
_MAGIC = b"LNS2"
_CANDIDATE_IDS = {
    "zlib": 0, "byte-shuffle+zlib": 1, "xor-previous+zlib": 2,
    "zstd": 3, "byte-shuffle+zstd": 4, "xor-previous+zstd": 5,
    "xor-horizontal+zstd": 6, "xor-vertical+zstd": 7,
    "blosc2-zstd": 8, "blosc2-shuffle+zstd": 9, "blosc2-bitshuffle+zstd": 10,
    "numeric-exact": 11,
    "pco": 12,
}
_PCO_PAYLOAD_HEADER = struct.Struct("<4sIII")
_PCO_PAYLOAD_MAGIC = b"PCO1"
_CONTAINER_HEADER = struct.Struct("<4sHIIIIQQQQQ")
_CONTAINER_MAGIC = b"LNC1"
_INDEX_ENTRY = struct.Struct("<IIIIQI")


def _entropy(counts, count):
    return -sum((n / count) * math.log2(n / count) for n in counts if n) if count else 0.0


def _symbol_summary(values):
    counts = Counter(values)
    return {"count": sum(counts.values()), "unique": len(counts),
            "entropy_bits_per_symbol": _entropy(counts.values(), sum(counts.values()))}


def _numeric_summary(values):
    counts = Counter(values)
    count = sum(counts.values())
    if not count:
        return {"count": 0, "unique": 0, "entropy_bits_per_symbol": 0.0}
    total = sum(value * frequency for value, frequency in counts.items())
    squares = sum(value * value * frequency for value, frequency in counts.items())
    mean_absolute = sum(abs(value) * frequency for value, frequency in counts.items()) / count
    return {"count": count, "minimum": min(counts), "maximum": max(counts),
            "mean": total / count, "mean_absolute": mean_absolute,
            "rms": math.sqrt(squares / count), "unique": len(counts),
            "entropy_bits_per_symbol": _entropy(counts.values(), count)}


def _scaled_integer_summary(values):
    scale_power = max((value.as_integer_ratio()[1].bit_length() - 1 for value in values), default=0)
    minimum = maximum = None
    for value in values:
        numerator, denominator = value.as_integer_ratio()
        scaled = numerator << (scale_power - denominator.bit_length() + 1)
        minimum = scaled if minimum is None else min(minimum, scaled)
        maximum = scaled if maximum is None else max(maximum, scaled)
    minimum = minimum or 0
    maximum = maximum or 0
    bits = 1
    while minimum < -(1 << (bits - 1)) or maximum > (1 << (bits - 1)) - 1:
        bits += 1
    return {"exact_scale": f"2^{scale_power}", "minimum_integer": minimum,
            "maximum_integer": maximum, "signed_bit_width": bits}


def characterize(raw, mask=None, width=None, height=None):
    """Describe valid samples and exact bit/residual behavior for Float32 bytes."""
    if len(raw) % 4:
        raise ValueError("Float32 byte length must be divisible by four")
    count = len(raw) // 4
    if mask is None:
        mask = bytes([255]) * count
    if len(mask) != count:
        raise ValueError("mask length must match Float32 sample count")
    if width is None:
        width = count
    if height is None:
        if width <= 0 or count % width:
            raise ValueError("width must divide Float32 sample count")
        height = count // width
    if width * height != count:
        raise ValueError("width and height must match Float32 sample count")
    bits = struct.unpack("<" + "I" * count, raw)
    numbers = struct.unpack("<" + "f" * count, raw)
    valid = [mask[index] != 0 for index in range(count)]
    valid_bits = [bits[index] for index in range(count) if valid[index]]
    valid_values = [numbers[index] for index in range(count) if valid[index]]
    finite = [value for value in valid_values if math.isfinite(value)]
    exponent_counts = [0] * 256
    mantissa_popcount_counts = [0] * 24
    mantissa_trailing_zero_counts = [0] * 24
    for word in valid_bits:
        exponent_counts[(word >> 23) & 0xFF] += 1
        mantissa = word & 0x7FFFFF
        mantissa_popcount_counts[mantissa.bit_count()] += 1
        mantissa_trailing_zero_counts[23 if mantissa == 0 else (mantissa & -mantissa).bit_length() - 1] += 1

    def pairs(dx, dy):
        for y in range(height):
            for x in range(width):
                x2, y2 = x + dx, y + dy
                if x2 < width and y2 < height:
                    a, b = y * width + x, y2 * width + x2
                    if valid[a] and valid[b] and math.isfinite(numbers[a]) and math.isfinite(numbers[b]):
                        yield a, b

    def second_differences(dx, dy):
        for y in range(height):
            for x in range(width):
                x2, y2 = x + 2 * dx, y + 2 * dy
                if x2 < width and y2 < height:
                    a, b, c = y * width + x, (y + dy) * width + x + dx, y2 * width + x2
                    if all(valid[i] and math.isfinite(numbers[i]) for i in (a, b, c)):
                        yield numbers[a] - 2 * numbers[b] + numbers[c]

    def differences(dx, dy):
        for a, b in pairs(dx, dy):
            yield numbers[b] - numbers[a]

    def xor_residuals(dx, dy):
        for a, b in pairs(dx, dy):
            yield bits[b] ^ bits[a]

    H = (1, 0)
    V = (0, 1)
    return {
        "count": count, "valid_count": sum(valid), "nodata_count": count - sum(valid),
        "finite_valid_count": len(finite),
        "nan_valid_count": sum(math.isnan(value) for value in valid_values),
        "positive_infinity_valid_count": sum(value == math.inf for value in valid_values),
        "negative_infinity_valid_count": sum(value == -math.inf for value in valid_values),
        "positive_zero_valid_count": sum(word == 0 for word in valid_bits),
        "negative_zero_valid_count": sum(word == 0x80000000 for word in valid_bits),
        "unique_valid_bit_patterns": len(set(valid_bits)),
        "valid_minimum": min(finite) if finite else None,
        "valid_maximum": max(finite) if finite else None,
        "exponent_counts_valid": exponent_counts,
        "mantissa_popcount_counts_valid": mantissa_popcount_counts,
        "mantissa_trailing_zero_counts_valid": mantissa_trailing_zero_counts,
        "exact_integer_scaling_valid_finite": _scaled_integer_summary(finite),
        "differences": {
            "horizontal": _numeric_summary(differences(*H)),
            "vertical": _numeric_summary(differences(*V)),
            "horizontal_second_order": _numeric_summary(second_differences(*H)),
            "vertical_second_order": _numeric_summary(second_differences(*V)),
        },
        "xor_residuals": {
            "horizontal": _symbol_summary(xor_residuals(*H)),
            "vertical": _symbol_summary(xor_residuals(*V)),
        },
    }


def _xor_previous(raw):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    previous = 0
    for index, word in enumerate(words):
        struct.pack_into("<I", out, index * 4, word ^ previous)
        previous = word
    return bytes(out)


def _unxor_previous(raw):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    previous = 0
    for index, delta in enumerate(words):
        previous ^= delta
        struct.pack_into("<I", out, index * 4, previous)
    return bytes(out)


def _shuffle(raw):
    count = len(raw) // 4
    return bytes(raw[index * 4 + lane] for lane in range(4) for index in range(count))


def _unshuffle(raw):
    count = len(raw) // 4
    out = bytearray(len(raw))
    for lane in range(4):
        out[lane::4] = raw[lane * count:(lane + 1) * count]
    return bytes(out)


def _xor_horizontal(raw, width, height):
    words = struct.unpack("<" + "I" * (width * height), raw)
    out = bytearray(len(raw))
    for y in range(height):
        for x in range(width):
            index = y * width + x
            struct.pack_into("<I", out, index * 4, words[index] ^ (words[index - 1] if x else 0))
    return bytes(out)


def _unxor_horizontal(raw, width, height):
    del height
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    for index, delta in enumerate(words):
        previous = struct.unpack_from("<I", out, (index - 1) * 4)[0] if index % width else 0
        struct.pack_into("<I", out, index * 4, delta ^ previous)
    return bytes(out)


def _xor_vertical(raw, width, height):
    words = struct.unpack("<" + "I" * (width * height), raw)
    out = bytearray(len(raw))
    for index, word in enumerate(words):
        struct.pack_into("<I", out, index * 4, word ^ (words[index - width] if index >= width else 0))
    return bytes(out)


def _unxor_vertical(raw, width, height):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    for index, delta in enumerate(words):
        previous = struct.unpack_from("<I", out, (index - width) * 4)[0] if index >= width else 0
        struct.pack_into("<I", out, index * 4, delta ^ previous)
    return bytes(out)

def candidate_configs():
    import blosc2
    import zstandard
    import pcodec
    return {
        "zlib": {"wrapper": "python-zlib", "level": 6, "filter": "none"},
        "byte-shuffle+zlib": {"wrapper": "python-zlib", "level": 6, "filter": "byte-shuffle"},
        "xor-previous+zlib": {"wrapper": "python-zlib", "level": 6, "filter": "xor-previous-word"},
        "zstd": {"wrapper": "zstandard", "version": zstandard.__version__,
                 "library_version": zstandard.ZSTD_VERSION, "level": 3, "filter": "none",
                 "write_checksum": False, "write_content_size": True},
        "byte-shuffle+zstd": {"wrapper": "zstandard", "version": zstandard.__version__,
                              "library_version": zstandard.ZSTD_VERSION, "level": 3,
                              "filter": "byte-shuffle", "write_checksum": False,
                              "write_content_size": True},
        "xor-previous+zstd": {"wrapper": "zstandard", "version": zstandard.__version__,
                              "library_version": zstandard.ZSTD_VERSION, "level": 3,
                              "filter": "xor-previous-word", "write_checksum": False,
                              "write_content_size": True},
        "xor-horizontal+zstd": {"wrapper": "zstandard", "version": zstandard.__version__,
                                "library_version": zstandard.ZSTD_VERSION, "level": 3,
                                "filter": "xor-left-word", "write_checksum": False,
                                "write_content_size": True},
        "xor-vertical+zstd": {"wrapper": "zstandard", "version": zstandard.__version__,
                              "library_version": zstandard.ZSTD_VERSION, "level": 3,
                              "filter": "xor-above-word", "write_checksum": False,
                              "write_content_size": True},
        "blosc2-zstd": {"wrapper": "blosc2", "version": blosc2.__version__,
                        "library_version": blosc2.blosclib_version, "codec": "ZSTD",
                        "clevel": 5, "typesize": 4, "filter": "NOFILTER", "nthreads": 1},
        "blosc2-shuffle+zstd": {"wrapper": "blosc2", "version": blosc2.__version__,
                                "library_version": blosc2.blosclib_version, "codec": "ZSTD",
                                "clevel": 5, "typesize": 4, "filter": "SHUFFLE", "nthreads": 1},
        "blosc2-bitshuffle+zstd": {"wrapper": "blosc2", "version": blosc2.__version__,
                                   "library_version": blosc2.blosclib_version, "codec": "ZSTD",
                                   "clevel": 5, "typesize": 4, "filter": "BITSHUFFLE", "nthreads": 1},
        "numeric-exact": {"wrapper": "LAB-001 numeric_exact", "predictor": "lorenzo",
                          "max_bits": 64, "fallback": "smallest accepted bit-preserving frame"},
        "pco": {
            "wrapper": "pcodec.wrapped", "version": importlib.metadata.version("pcodec"),
            "dtype": "f32", "compression_level": 8, "mode_spec": "auto",
            "delta_spec": "auto", "paging_spec": "exact_page_sizes([block_sample_count])",
            "pages_per_block": 1, "bitwise_roundtrip_required": True,
            "fallback": "byte-shuffle+zstd",
        },
    }

def _pco_encode_payload(raw):
    import numpy as np
    import pcodec

    samples = np.frombuffer(raw, dtype=np.dtype("<f4"))
    if not samples.flags.c_contiguous:
        raise ValueError("Pco input must be contiguous Float32")
    file_compressor = pcodec.wrapped.FileCompressor()
    config = pcodec.ChunkConfig(
        compression_level=8, mode_spec=pcodec.ModeSpec.auto(),
        delta_spec=pcodec.DeltaSpec.auto(),
        paging_spec=pcodec.PagingSpec.exact_page_sizes([samples.size]),
    )
    compressor_started = time.perf_counter()
    chunk = file_compressor.chunk_compressor(samples, config)
    compressor_seconds = time.perf_counter() - compressor_started
    assembly_started = time.perf_counter()
    header = file_compressor.write_header()
    meta = chunk.write_meta()
    counts = chunk.n_per_page()
    if counts != [samples.size]:
        raise ValueError("Pco must encode exactly one page per block")
    page = chunk.write_page(0)
    prefix = _PCO_PAYLOAD_HEADER.pack(
        _PCO_PAYLOAD_MAGIC, len(header), len(meta), len(page)
    )
    payload = prefix + header + meta + page
    assembly_seconds = time.perf_counter() - assembly_started
    return payload, compressor_seconds, assembly_seconds, {
        "pco_header_bytes": len(header), "pco_meta_bytes": len(meta),
        "pco_page_bytes": len(page), "pco_payload_prefix_bytes": len(prefix),
    }


def _pco_decode_payload(payload, sample_count):
    import numpy as np
    import pcodec

    if len(payload) < _PCO_PAYLOAD_HEADER.size:
        raise ValueError("truncated Pco payload header")
    magic, header_size, meta_size, page_size = _PCO_PAYLOAD_HEADER.unpack_from(payload)
    expected = _PCO_PAYLOAD_HEADER.size + header_size + meta_size + page_size
    if magic != _PCO_PAYLOAD_MAGIC or len(payload) != expected:
        raise ValueError("invalid Pco payload lengths")
    offset = _PCO_PAYLOAD_HEADER.size
    header = payload[offset:offset + header_size]
    offset += header_size
    meta = payload[offset:offset + meta_size]
    offset += meta_size
    page = payload[offset:]
    try:
        decompressor, header_read = pcodec.wrapped.FileDecompressor.new(header)
        chunk, meta_read = decompressor.chunk_decompressor(meta, dtype="f32")
        samples = np.empty(sample_count, dtype=np.float32)
        progress, page_read = chunk.read_page_into(page, sample_count, samples)
    except (TypeError, ValueError, RuntimeError, OverflowError) as error:
        raise ValueError("invalid Pco page") from error
    if (header_read != len(header) or meta_read != len(meta) or page_read != len(page)
            or progress.n_processed != sample_count or not progress.finished):
        raise ValueError("incomplete Pco page decode")
    return samples.view(np.uint8).tobytes()


def _frame(candidate_id, width, height, payload, mask):
    count = width * height
    header = _HEADER.pack(_MAGIC, candidate_id, width, height, count * 4, len(mask), len(payload))
    body = header + payload + mask
    return body + struct.pack("<I", zlib.crc32(body))


def screen_candidate_timed(raw, name, width=None, height=None, mask=None, level=6, encoded_payload=None):
    if len(raw) % 4:
        raise ValueError("Float32 byte length must be divisible by four")
    count = len(raw) // 4
    width = count if width is None else width
    height = 1 if height is None else height
    if width <= 0 or height <= 0 or width * height != count:
        raise ValueError("block dimensions must match Float32 samples")
    if mask is None:
        mask = bytes([255]) * count
    if len(mask) != count:
        raise ValueError("mask length must match block dimensions")
    if name not in _CANDIDATE_IDS:
        raise ValueError("unknown screening candidate")
    if name == "numeric-exact":
        if encoded_payload is None:
            raise ValueError("numeric-exact requires an accepted exact frame")
        payload = encoded_payload
        prefilter_seconds = compressor_seconds = None
        filter_scope = "numeric_exact predictor/pack performed by caller"
    elif name == "pco":
        payload, compressor_seconds, pco_assembly_seconds, pco_sizes = _pco_encode_payload(raw)
        prefilter_seconds = None
        filter_scope = "inside Pco FileCompressor; no separate prefilter API"
        frame_started = time.perf_counter()
        frame = _frame(_CANDIDATE_IDS[name], width, height, payload, mask)
        frame_seconds = time.perf_counter() - frame_started
        return frame, {
            "prefilter_wall_seconds": None,
            "compressor_wall_seconds": compressor_seconds,
            "frame_assembly_wall_seconds": pco_assembly_seconds + frame_seconds,
            "filter_scope": filter_scope,
            **pco_sizes,
        }
    else:
        internal_filter = name.startswith("blosc2-")
        prefilter_started = time.perf_counter()
        if name in ("byte-shuffle+zlib", "byte-shuffle+zstd"):
            transformed = _shuffle(raw)
        elif name in ("xor-previous+zlib", "xor-previous+zstd"):
            transformed = _xor_previous(raw)
        elif name == "xor-horizontal+zstd":
            transformed = _xor_horizontal(raw, width, height)
        elif name == "xor-vertical+zstd":
            transformed = _xor_vertical(raw, width, height)
        else:
            transformed = raw
        prefilter_seconds = None if internal_filter else time.perf_counter() - prefilter_started
        compressor_started = time.perf_counter()
        if name in ("zlib", "byte-shuffle+zlib", "xor-previous+zlib"):
            payload = zlib.compress(transformed, level)
        elif name in ("zstd", "byte-shuffle+zstd", "xor-previous+zstd",
                      "xor-horizontal+zstd", "xor-vertical+zstd"):
            import zstandard
            payload = zstandard.ZstdCompressor(
                level=3, write_checksum=False, write_content_size=True
            ).compress(transformed)
        else:
            import blosc2
            blosc2.set_nthreads(1)
            filters = {
                "blosc2-zstd": blosc2.Filter.NOFILTER,
                "blosc2-shuffle+zstd": blosc2.Filter.SHUFFLE,
                "blosc2-bitshuffle+zstd": blosc2.Filter.BITSHUFFLE,
            }
            payload = blosc2.compress(transformed, typesize=4, clevel=5,
                                      filter=filters[name], codec=blosc2.Codec.ZSTD)
        compressor_seconds = time.perf_counter() - compressor_started
        filter_scope = "inside Blosc2 compressor" if internal_filter else "Python prefilter separate"
    frame_started = time.perf_counter()
    frame = _frame(_CANDIDATE_IDS[name], width, height, payload, mask)
    frame_seconds = time.perf_counter() - frame_started
    return frame, {
        "prefilter_wall_seconds": prefilter_seconds,
        "compressor_wall_seconds": compressor_seconds,
        "frame_assembly_wall_seconds": frame_seconds,
        "filter_scope": filter_scope,
    }


def screen_candidate(raw, name, width=None, height=None, mask=None, level=6, encoded_payload=None):
    return screen_candidate_timed(raw, name, width, height, mask, level, encoded_payload)[0]
def screen(raw, width=None, height=None, mask=None, candidates=None):
    selected = tuple(name for name in _CANDIDATE_IDS if name != "numeric-exact") if candidates is None else candidates
    return {name: screen_candidate(raw, name, width, height, mask) for name in selected}



def decode(frame):
    if len(frame) < _HEADER.size + 4:
        raise ValueError("truncated frame")
    header = frame[:_HEADER.size]
    magic, candidate_id, width, height, raw_size, mask_size, payload_size = _HEADER.unpack(header)
    if (magic != _MAGIC or candidate_id not in _CANDIDATE_IDS.values()
            or width <= 0 or height <= 0 or raw_size != width * height * 4
            or mask_size != width * height):
        raise ValueError("invalid frame metadata")
    expected = _HEADER.size + payload_size + mask_size + 4
    if len(frame) != expected:
        raise ValueError("invalid frame length")
    payload_end = _HEADER.size + payload_size
    payload = frame[_HEADER.size:payload_end]
    mask = frame[payload_end:-4]
    if struct.unpack("<I", frame[-4:])[0] != zlib.crc32(header + payload + mask):
        raise ValueError("frame checksum mismatch")
    name = next(name for name, value in _CANDIDATE_IDS.items() if value == candidate_id)
    if candidate_id <= 2:
        try:
            inflater = zlib.decompressobj()
            data = inflater.decompress(payload, raw_size + 1)
            if (len(data) > raw_size or not inflater.eof or inflater.unused_data
                    or inflater.unconsumed_tail):
                raise ValueError("decoded size mismatch")
        except zlib.error as error:
            raise ValueError("invalid compressed payload") from error
        if name == "byte-shuffle+zlib":
            data = _unshuffle(data)
        elif name == "xor-previous+zlib":
            data = _unxor_previous(data)
    elif candidate_id <= 7:
        import zstandard
        try:
            data = zstandard.ZstdDecompressor().decompress(
                payload, max_output_size=raw_size, allow_extra_data=False
            )
        except zstandard.ZstdError as error:
            raise ValueError("invalid compressed payload") from error
        if name == "byte-shuffle+zstd":
            data = _unshuffle(data)
        elif name == "xor-previous+zstd":
            data = _unxor_previous(data)
        elif name == "xor-horizontal+zstd":
            data = _unxor_horizontal(data, width, height)
        elif name == "xor-vertical+zstd":
            data = _unxor_vertical(data, width, height)
    elif candidate_id <= 10:
        import blosc2
        data_buffer = bytearray(raw_size)
        try:
            result = blosc2.decompress(payload, dst=data_buffer)
        except (ValueError, BufferError) as error:
            raise ValueError("invalid compressed payload") from error
        if result is not None:
            raise ValueError("unexpected decompressor output")
        data = bytes(data_buffer)
    elif candidate_id == _CANDIDATE_IDS["pco"]:
        data = _pco_decode_payload(payload, width * height)
    else:
        import numeric_exact
        decoded = numeric_exact.decode(payload)
        if (decoded["width"], decoded["height"]) != (width, height):
            raise ValueError("exact frame dimensions disagree")
        data = decoded["sample"]
    if len(data) != raw_size:
        raise ValueError("decoded size mismatch")
    return {"candidate": name, "candidate_id": candidate_id, "width": width,
            "height": height, "sample": data, "mask": mask}


def build_container(width, height, block_size, metadata, blocks):
    if width <= 0 or height <= 0 or block_size <= 0:
        raise ValueError("dataset dimensions and block size must be positive")
    blocks_per_row = (width + block_size - 1) // block_size
    blocks_per_column = (height + block_size - 1) // block_size
    if len(blocks) != blocks_per_row * blocks_per_column:
        raise ValueError("container blocks do not cover dataset dimensions")
    if not isinstance(metadata.get("candidate_configs"), dict):
        raise ValueError("container metadata must include candidate configurations")
    metadata_bytes = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode()
    metadata_offset = _CONTAINER_HEADER.size
    index_offset = metadata_offset + len(metadata_bytes)
    index_length = len(blocks) * _INDEX_ENTRY.size
    data_offset = index_offset + index_length
    frame_offset = data_offset
    index = bytearray()
    frames = bytearray()
    coordinates = set()
    for block_index, (x, y, frame) in enumerate(blocks):
        decoded = decode(frame)
        block_width, block_height = decoded["width"], decoded["height"]
        expected_x = (block_index % blocks_per_row) * block_size
        expected_y = (block_index // blocks_per_row) * block_size
        expected_width = min(block_size, width - expected_x)
        expected_height = min(block_size, height - expected_y)
        if (x, y, block_width, block_height) != (
                expected_x, expected_y, expected_width, expected_height):
            raise ValueError("block dimensions do not match container grid")
        if decoded["candidate"] not in metadata["candidate_configs"]:
            raise ValueError("block codec config missing from container metadata")
        if (x, y) in coordinates:
            raise ValueError("duplicate block index coordinates")
        coordinates.add((x, y))
        index.extend(_INDEX_ENTRY.pack(x, y, block_width, block_height, frame_offset, len(frame)))
        frames.extend(frame)
        frame_offset += len(frame)
    header = _CONTAINER_HEADER.pack(
        _CONTAINER_MAGIC, 1, width, height, block_size, len(blocks),
        metadata_offset, len(metadata_bytes), index_offset, index_length, data_offset
    )
    body = header + metadata_bytes + index + frames
    return body + struct.pack("<I", zlib.crc32(body))


def _container_index(container):
    if len(container) < _CONTAINER_HEADER.size + 4:
        raise ValueError("truncated container")
    if struct.unpack("<I", container[-4:])[0] != zlib.crc32(container[:-4]):
        raise ValueError("container checksum mismatch")
    (magic, version, width, height, block_size, count, metadata_offset, metadata_size,
     index_offset, index_size, data_offset) = _CONTAINER_HEADER.unpack_from(container)
    if (magic != _CONTAINER_MAGIC or version != 1 or min(width, height, block_size) <= 0
            or metadata_offset != _CONTAINER_HEADER.size
            or index_offset != metadata_offset + metadata_size
            or index_size != count * _INDEX_ENTRY.size
            or data_offset != index_offset + index_size or data_offset > len(container) - 4):
        raise ValueError("invalid container metadata")
    try:
        metadata = json.loads(container[metadata_offset:index_offset])
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid dataset metadata") from error
    if not isinstance(metadata, dict) or not isinstance(metadata.get("candidate_configs"), dict):
        raise ValueError("container metadata must include candidate configurations")
    blocks_per_row = (width + block_size - 1) // block_size
    blocks_per_column = (height + block_size - 1) // block_size
    if count != blocks_per_row * blocks_per_column:
        raise ValueError("container index does not cover dataset dimensions")
    blocks = []
    cursor = data_offset
    for index in range(count):
        entry_offset = index_offset + index * _INDEX_ENTRY.size
        x, y, block_width, block_height, frame_offset, frame_length = _INDEX_ENTRY.unpack_from(container, entry_offset)
        expected_x = (index % blocks_per_row) * block_size
        expected_y = (index // blocks_per_row) * block_size
        expected_width = min(block_size, width - expected_x)
        expected_height = min(block_size, height - expected_y)
        if ((x, y, block_width, block_height) !=
                (expected_x, expected_y, expected_width, expected_height)
                or frame_offset != cursor or frame_length < _HEADER.size + 4
                or frame_offset + frame_length > len(container) - 4):
            raise ValueError("invalid block index")
        cursor += frame_length
        blocks.append((x, y, block_width, block_height, frame_offset, frame_length))
    if cursor != len(container) - 4:
        raise ValueError("container has trailing or unindexed bytes")
    return {"width": width, "height": height, "block_size": block_size,
            "metadata": metadata, "blocks": blocks,
            "header_bytes": _CONTAINER_HEADER.size,
            "metadata_offset": metadata_offset, "metadata_length": metadata_size,
            "index_offset": index_offset, "index_length": index_size,
            "data_offset": data_offset, "global_checksum_bytes": 4}


def _decode_container_block(container, layout, index):
    if index < 0 or index >= len(layout["blocks"]):
        raise IndexError("block index out of range")
    x, y, width, height, offset, length = layout["blocks"][index]
    block = decode(container[offset:offset + length])
    if (block["width"], block["height"]) != (width, height):
        raise ValueError("block dimensions disagree with container index")
    if block["candidate"] not in layout["metadata"]["candidate_configs"]:
        raise ValueError("block codec config missing from container metadata")
    return {"x": x, "y": y, **block}


def decode_container_block(container, index):
    return _decode_container_block(container, _container_index(container), index)
