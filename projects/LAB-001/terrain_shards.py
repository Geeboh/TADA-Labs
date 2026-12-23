"""Synthetic raw Float32/mask storage layouts; experimental and uncompressed."""
import hashlib


import math
import struct
import time
import zlib

from terrain_query import _cell_value, _rect_relation, normalize_geometry, point_in_geometry

_INDEP_HEADER = struct.Struct("<4sHIIII")
_RECORD_HEADER = struct.Struct("<IIIIII")
_PACKED_HEADER = struct.Struct("<4sHIIIII")
_INDEX_HEADER = struct.Struct("<4sI")
_INDEX_PREFIX = struct.Struct("<IIIIII")
_INDEX_ENTRY = struct.Struct("<IIIIIII")
_INDEP_MAGIC = b"TSI1"
_PACKED_MAGIC = b"TSP1"
_INDEX_MAGIC = b"TSIX"
_SOURCE_HEADER = struct.Struct("<4sHII32s32s")
_SOURCE_MAGIC = b"TSS1"
_CATALOG_ENTRY = struct.Struct("<IIII32s")
_VERSION = 1


def _block_grid(width, height, block_size):
    if type(width) is not int or type(height) is not int or type(block_size) is not int:
        raise ValueError("grid and block sizes must be integers")
    if width <= 0 or height <= 0 or block_size <= 0:
        raise ValueError("grid and block sizes must be positive")
    for y in range(0, height, block_size):
        bh = min(block_size, height - y)
        for x in range(0, width, block_size):
            bw = min(block_size, width - x)
            yield x, y, bw, bh


def _tile(raw, mask, width, x, y, bw, bh):
    samples = b"".join(raw[row * width * 4 + x * 4:row * width * 4 + (x + bw) * 4]
                       for row in range(y, y + bh))
    validity = b"".join(mask[row * width + x:row * width + x + bw]
                        for row in range(y, y + bh))
    return samples, validity


def build_representations(raw, width, height, mask, block_size, *, source_version="synthetic-v1"):
    """Build complete independent-record and packed-index raw containers."""
    if len(raw) != width * height * 4 or len(mask) != width * height:
        raise ValueError("sample/mask byte lengths do not match grid")
    if any(value not in (0, 255) for value in mask):
        raise ValueError("mask bytes must be 0 or 255")
    blocks = [(x, y, bw, bh, *_tile(raw, mask, width, x, y, bw, bh))
              for x, y, bw, bh in _block_grid(width, height, block_size)]
    block_count = len(blocks)

    independent_header = _INDEP_HEADER.pack(_INDEP_MAGIC, _VERSION, width, height,
                                             block_size, block_count)
    independent = bytearray(independent_header + struct.pack("<I", zlib.crc32(independent_header)))
    for x, y, bw, bh, samples, validity in blocks:
        header = _RECORD_HEADER.pack(x, y, bw, bh, len(samples), len(validity))
        body = header + samples + validity
        independent.extend(body)
        independent.extend(struct.pack("<I", zlib.crc32(body)))

    packed_header_size = _PACKED_HEADER.size + 4
    index_offset = packed_header_size
    index_length = _INDEX_HEADER.size + block_count * _INDEX_ENTRY.size + 4
    payload_offset = index_offset + index_length
    index_body = bytearray(_INDEX_HEADER.pack(_INDEX_MAGIC, block_count))
    payloads = bytearray()
    current_offset = 0
    for x, y, bw, bh, samples, validity in blocks:
        payload = samples + validity
        prefix = _INDEX_PREFIX.pack(x, y, bw, bh, current_offset, len(payload))
        checksum = zlib.crc32(prefix + payload)
        index_body.extend(_INDEX_ENTRY.pack(x, y, bw, bh, current_offset, len(payload), checksum))
        payloads.extend(payload)
        current_offset += len(payload)
    index_blob = bytes(index_body) + struct.pack("<I", zlib.crc32(index_body))
    packed_header = _PACKED_HEADER.pack(_PACKED_MAGIC, _VERSION, width, height,
                                         block_size, block_count, index_length)
    packed = (packed_header + struct.pack("<I", zlib.crc32(packed_header))
              + index_blob + payloads)
    version = source_version.encode("utf-8")
    digest = hashlib.sha256()
    digest.update(raw)
    digest.update(mask)
    source_hash = digest.digest()
    catalog = bytearray()
    for x, y, bw, bh, samples, validity in blocks:
        block_digest = hashlib.sha256()
        block_digest.update(samples)
        block_digest.update(validity)
        catalog.extend(_CATALOG_ENTRY.pack(x, y, bw, bh, block_digest.digest()))
    manifest_digest = hashlib.sha256()
    manifest_digest.update(version)
    manifest_digest.update(source_hash)
    manifest_digest.update(catalog)
    manifest_hash = manifest_digest.digest()
    metadata = _SOURCE_HEADER.pack(
        _SOURCE_MAGIC, _VERSION, len(version), len(catalog), source_hash, manifest_hash
    ) + version + catalog
    metadata += struct.pack("<I", zlib.crc32(metadata))
    independent = metadata + independent
    packed = metadata + packed
    return {
        "independent": bytes(independent), "packed": packed,
        "source_version": source_version, "source_sha256": source_hash.hex(),
        "manifest_sha256": manifest_hash.hex(),
        "layout": {
            "width": width, "height": height, "block_size": block_size,
            "block_count": block_count,
            "independent_header_bytes": len(independent_header) + 4 + len(metadata),
            "independent_record_bytes": len(independent) - len(independent_header) - 4 - len(metadata),
            "packed_header_bytes": packed_header_size + len(metadata),
            "packed_index_offset": index_offset + len(metadata),
            "packed_index_bytes": index_length,
            "packed_payload_offset": payload_offset + len(metadata),
            "raw_sample_mask_payload_bytes": len(raw) + len(mask),
        },
    }


def _parse_container(data, representation):
    if len(data) < _SOURCE_HEADER.size + 4:
        raise ValueError("truncated source metadata")
    source_header = data[:_SOURCE_HEADER.size]
    magic, version, version_length, catalog_length, source_hash, manifest_hash = _SOURCE_HEADER.unpack(source_header)
    metadata_end = _SOURCE_HEADER.size + version_length + catalog_length
    if magic != _SOURCE_MAGIC or version != _VERSION or metadata_end + 4 > len(data):
        raise ValueError("unsupported source metadata")
    metadata = data[:metadata_end]
    if struct.unpack("<I", data[metadata_end:metadata_end + 4])[0] != zlib.crc32(metadata):
        raise ValueError("source metadata checksum mismatch")
    if catalog_length % _CATALOG_ENTRY.size:
        raise ValueError("source catalog length mismatch")
    version_start = _SOURCE_HEADER.size
    catalog_start = version_start + version_length
    version_bytes = data[version_start:catalog_start]
    try:
        source_version = version_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("invalid source version") from error
    catalog = data[catalog_start:metadata_end]
    manifest_digest = hashlib.sha256()
    manifest_digest.update(version_bytes)
    manifest_digest.update(source_hash)
    manifest_digest.update(catalog)
    if manifest_digest.digest() != manifest_hash:
        raise ValueError("source manifest checksum mismatch")
    base_offset = metadata_end + 4
    layout = _parse_payload(data[base_offset:], representation)
    if catalog_length != len(layout["blocks"]) * _CATALOG_ENTRY.size:
        raise ValueError("source catalog block count mismatch")
    for block_index, block in enumerate(layout["blocks"]):
        x, y, width, height, block_hash = _CATALOG_ENTRY.unpack_from(
            catalog, block_index * _CATALOG_ENTRY.size
        )
        if (x, y, width, height) != (block["x"], block["y"], block["width"], block["height"]):
            raise ValueError("source catalog extent mismatch")
        block["sha256"] = block_hash
        if representation == "independent":
            block["offset"] += base_offset
        block["payload_offset"] += base_offset
    layout["source_version"] = source_version
    layout["source_sha256"] = source_hash.hex()
    layout["manifest_sha256"] = manifest_hash.hex()
    layout["source_metadata_bytes"] = base_offset
    return layout
def _parse_payload(data, representation):
    if representation == "independent":
        if len(data) < _INDEP_HEADER.size + 4:
            raise ValueError("truncated independent container")
        header = data[:_INDEP_HEADER.size]
        if struct.unpack("<I", data[_INDEP_HEADER.size:_INDEP_HEADER.size + 4])[0] != zlib.crc32(header):
            raise ValueError("independent header checksum mismatch")
        magic, version, width, height, block_size, count = _INDEP_HEADER.unpack(header)
        if magic != _INDEP_MAGIC or version != _VERSION:
            raise ValueError("unsupported independent header")
        blocks = []
        offset = _INDEP_HEADER.size + 4
        for x, y, bw, bh in _block_grid(width, height, block_size):
            sample_size, mask_size = bw * bh * 4, bw * bh
            record_size = _RECORD_HEADER.size + sample_size + mask_size + 4
            blocks.append({"x": x, "y": y, "width": bw, "height": bh,
                           "offset": offset, "length": record_size, "payload_offset": offset + _RECORD_HEADER.size})
            offset += record_size
        if count != len(blocks) or offset != len(data):
            raise ValueError("independent record layout mismatch")
        return {"width": width, "height": height, "block_size": block_size,
                "header_bytes_read": _INDEP_HEADER.size + 4,
                "index_bytes_read": 0, "blocks": blocks}
    if representation != "packed":
        raise ValueError("unknown shard representation")
    if len(data) < _PACKED_HEADER.size + 4:
        raise ValueError("truncated packed container")
    header = data[:_PACKED_HEADER.size]
    if struct.unpack("<I", data[_PACKED_HEADER.size:_PACKED_HEADER.size + 4])[0] != zlib.crc32(header):
        raise ValueError("packed header checksum mismatch")
    magic, version, width, height, block_size, count, index_length = _PACKED_HEADER.unpack(header)
    if magic != _PACKED_MAGIC or version != _VERSION:
        raise ValueError("unsupported packed header")
    index_offset = _PACKED_HEADER.size + 4
    index_end = index_offset + index_length
    if index_length < _INDEX_HEADER.size + 4 or index_end > len(data):
        raise ValueError("packed index length mismatch")
    index_blob = data[index_offset:index_end]
    if struct.unpack("<I", index_blob[-4:])[0] != zlib.crc32(index_blob[:-4]):
        raise ValueError("packed index checksum mismatch")
    index_magic, index_count = _INDEX_HEADER.unpack_from(index_blob)
    if index_magic != _INDEX_MAGIC or index_count != count:
        raise ValueError("packed index header mismatch")
    if index_length != _INDEX_HEADER.size + count * _INDEX_ENTRY.size + 4:
        raise ValueError("packed index entry length mismatch")
    blocks = []
    cursor = 0
    for number, (expected_x, expected_y, expected_w, expected_h) in enumerate(
            _block_grid(width, height, block_size)):
        pos = _INDEX_HEADER.size + number * _INDEX_ENTRY.size
        x, y, bw, bh, offset, length, checksum = _INDEX_ENTRY.unpack_from(index_blob, pos)
        if ((x, y, bw, bh) != (expected_x, expected_y, expected_w, expected_h)
                or offset != cursor or length != bw * bh * 5):
            raise ValueError("packed block index mismatch")
        blocks.append({"x": x, "y": y, "width": bw, "height": bh,
                       "offset": offset, "length": length, "checksum": checksum,
                       "payload_offset": index_end + offset})
        cursor += length
    if index_end + cursor != len(data):
        raise ValueError("packed payload length mismatch")
    return {"width": width, "height": height, "block_size": block_size,
            "header_bytes_read": _PACKED_HEADER.size + 4,
            "index_bytes_read": index_length, "blocks": blocks, "index_blob": index_blob}


def decode_block(data, representation, layout, block_index):
    """Decode one selected block and verify its local checksum."""
    if block_index < 0 or block_index >= len(layout["blocks"]):
        raise IndexError("block index out of range")
    block = layout["blocks"][block_index]
    if representation == "independent":
        offset, length = block["offset"], block["length"]
        record = data[offset:offset + length]
        header = record[:_RECORD_HEADER.size]
        x, y, width, height, sample_size, mask_size = _RECORD_HEADER.unpack(header)
        payload_end = _RECORD_HEADER.size + sample_size + mask_size
        if (x, y, width, height) != (block["x"], block["y"], block["width"], block["height"]):
            raise ValueError("independent record dimensions mismatch")
        if (sample_size, mask_size) != (width * height * 4, width * height):
            raise ValueError("independent record payload lengths mismatch")
        body = record[:payload_end]
        if len(record) != payload_end + 4 or struct.unpack("<I", record[-4:])[0] != zlib.crc32(body):
            raise ValueError("independent block checksum mismatch")
        samples = record[_RECORD_HEADER.size:_RECORD_HEADER.size + sample_size]
        validity = record[_RECORD_HEADER.size + sample_size:payload_end]
        if any(value not in (0, 255) for value in validity):
            raise ValueError("invalid block mask")
        return {**block, "sample": samples, "mask": validity, "bytes_read": length}
    prefix = _INDEX_PREFIX.pack(block["x"], block["y"], block["width"], block["height"],
                                block["offset"], block["length"])
    payload = data[block["payload_offset"]:block["payload_offset"] + block["length"]]
    if zlib.crc32(prefix + payload) != block["checksum"]:
        raise ValueError("packed block checksum mismatch")
    sample_size = block["width"] * block["height"] * 4
    validity = payload[sample_size:]
    if any(value not in (0, 255) for value in validity):
        raise ValueError("invalid block mask")
    return {**block, "sample": payload[:sample_size], "mask": payload[sample_size:],
            "bytes_read": len(payload)}


def query_shards(data, representation, geometry, threshold, *, expected_source_version,
                 expected_source_sha256, expected_manifest_sha256, nodata_bits=None):
    """Verify trusted manifest, then hash selected blocks; I/O counts remain modeled."""
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        raise ValueError("threshold must be finite")
    started, cpu_started = time.perf_counter(), time.process_time()
    components = normalize_geometry(geometry)
    layout = _parse_container(data, representation)
    if (layout["source_version"] != expected_source_version
            or layout["source_sha256"] != expected_source_sha256
            or layout["manifest_sha256"] != expected_manifest_sha256):
        raise ValueError("stale shard source identity")
    candidates = []
    useful_cells = blocks_skipped = boundary_cells_tested = 0
    for block_index, block in enumerate(layout["blocks"]):
        x0, y0 = block["x"], block["y"]
        x1, y1 = x0 + block["width"], y0 + block["height"]
        relation = _rect_relation(components, x0, y0, x1, y1)
        if relation == "disjoint":
            blocks_skipped += 1
            continue
        if relation == "contained":
            useful_cells += block["width"] * block["height"]
            candidates.append((block_index, None))
            continue
        cells = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                boundary_cells_tested += 1
                if point_in_geometry(x + 0.5, y + 0.5, components):
                    cells.append((x, y))
        useful_cells += len(cells)
        if cells:
            candidates.append((block_index, cells))
    count = bytes_read = decoded_sample = decoded_mask = 0
    for block_index, cells in candidates:
        block = decode_block(data, representation, layout, block_index)
        block_digest = hashlib.sha256()
        block_digest.update(block["sample"])
        block_digest.update(block["mask"])
        if block_digest.digest() != block["sha256"]:
            raise ValueError("block source digest mismatch")
        bytes_read += block["bytes_read"]
        decoded_sample += len(block["sample"])
        decoded_mask += len(block["mask"])
        positions = (
            ((x, y) for y in range(block["y"], block["y"] + block["height"])
             for x in range(block["x"], block["x"] + block["width"]))
            if cells is None else iter(cells)
        )
        for x, y in positions:
            local = (y - block["y"]) * block["width"] + x - block["x"]
            bits, value = _cell_value(block["sample"], local)
            if block["mask"][local] and bits != nodata_bits and not math.isnan(value) and value > threshold:
                count += 1
    selected_block_bytes_read = bytes_read
    source_metadata_bytes = layout["source_metadata_bytes"]
    bytes_read += source_metadata_bytes + layout["header_bytes_read"] + layout["index_bytes_read"]
    useful_bytes = useful_cells * 5
    return {
        "count": count, "query_cells": useful_cells,
        "blocks_considered": len(layout["blocks"]), "blocks_read": len(candidates),
        "blocks_skipped": blocks_skipped, "boundary_cells_tested": boundary_cells_tested,
        "source_metadata_bytes": source_metadata_bytes,
        "manifest_sha256": layout["manifest_sha256"],
        "manifest_trust": "expected digest must come from a verified receipt",
        "header_bytes_read": layout["header_bytes_read"],
        "index_bytes_read": layout["index_bytes_read"],
        "selected_block_bytes_read": selected_block_bytes_read,
        "sample_bytes_decoded": decoded_sample, "mask_bytes_decoded": decoded_mask,
        "useful_sample_mask_bytes": useful_bytes, "total_bytes_read": bytes_read,
        "read_amplification": bytes_read / useful_bytes if useful_bytes else None,
        "query_wall_seconds": time.perf_counter() - started,
        "query_cpu_seconds": time.process_time() - cpu_started,
        "physical_io": "not measured",
    }
def modeled_update_cost(representations, x, y):
    """Model one-cell copy-on-write bytes; no storage update is performed."""
    layout = representations["layout"]
    width, height, block_size = layout["width"], layout["height"], layout["block_size"]
    if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
        raise ValueError("cell outside grid")
    block_x, block_y = (x // block_size) * block_size, (y // block_size) * block_size
    block_width, block_height = min(block_size, width - block_x), min(block_size, height - block_y)
    changed_bytes = 5
    independent_record_bytes = _RECORD_HEADER.size + block_width * block_height * changed_bytes + 4
    independent_metadata_bytes = layout["independent_header_bytes"]
    independent_separate_bytes = independent_record_bytes + independent_metadata_bytes
    independent_full_bytes = len(representations["independent"])
    packed_full_bytes = len(representations["packed"])
    return {
        "assumption": "modeled COW; separate independent record object plus shared metadata object; full-container values rewrite each in-memory container as one object",
        "measurement": "assumption, no update performed",
        "physical_io": "not measured",
        "cell": [x, y],
        "block": {"x": block_x, "y": block_y, "width": block_width, "height": block_height},
        "changed_sample_mask_bytes": changed_bytes,
        "independent_record_cow_bytes": independent_record_bytes,
        "independent_shared_metadata_cow_bytes": independent_metadata_bytes,
        "independent_separate_object_cow_bytes": independent_separate_bytes,
        "independent_full_container_cow_bytes": independent_full_bytes,
        "packed_full_container_cow_bytes": packed_full_bytes,
        "independent_record_amplification": independent_record_bytes / changed_bytes,
        "independent_separate_object_amplification": independent_separate_bytes / changed_bytes,
        "independent_full_container_amplification": independent_full_bytes / changed_bytes,
        "packed_full_container_amplification": packed_full_bytes / changed_bytes,
    }
