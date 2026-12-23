"""Offline synthetic Float32 polygon queries with a checksummed quadtree index."""

import hashlib
import json
import math
import struct
import time
import zlib

_INDEX_HEADER = struct.Struct("<4sHI")
_INDEX_MAGIC = b"TQIX"
_INDEX_VERSION = 1
_MASK_BYTES = (0, 255)


def _digest(raw, mask):
    hasher = hashlib.sha256()
    hasher.update(raw)
    hasher.update(mask)
    return hasher.hexdigest()


def _rss_bytes():
    try:
        import resource
        import sys
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value * 1024) if sys.platform.startswith("linux") else int(value)
    except (ImportError, AttributeError):
        return None


def _validate_source(raw, width, height, mask, source_version):
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError("grid dimensions must be positive integers")
    count = width * height
    if len(raw) != count * 4 or len(mask) != count:
        raise ValueError("Float32 source/mask lengths do not match grid")
    if any(value not in _MASK_BYTES for value in mask):
        raise ValueError("mask bytes must be 0 or 255")
    if not isinstance(source_version, str) or not source_version:
        raise ValueError("source version is required")


def _validate_threshold(threshold):
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        raise ValueError("threshold must be finite")
    return float(threshold)


def _ring(value):
    if not isinstance(value, (tuple, list)):
        raise ValueError("polygon ring must be a coordinate sequence")
    points = []
    for point in value:
        if (not isinstance(point, (tuple, list)) or len(point) != 2
                or not all(isinstance(item, (int, float)) and math.isfinite(item) for item in point)):
            raise ValueError("polygon coordinates must be finite x/y pairs")
        points.append((float(point[0]), float(point[1])))
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        raise ValueError("polygon ring needs at least three distinct vertices")
    return tuple(points)


def normalize_geometry(geometry):
    """Accept one {outer, holes} component or a sequence of such components."""
    if isinstance(geometry, dict):
        components = (geometry,)
    elif isinstance(geometry, (tuple, list)):
        if not geometry:
            return ()
        first = geometry[0]
        if isinstance(first, dict):
            components = tuple(geometry)
        elif isinstance(first, (tuple, list)) and len(first) == 2 and all(
                isinstance(item, (int, float)) for item in first):
            components = ({"outer": geometry, "holes": ()},)
        else:
            raise ValueError("geometry must contain polygon components")
    else:
        raise ValueError("geometry must be a polygon component or component sequence")
    result = []
    for component in components:
        if not isinstance(component, dict) or "outer" not in component:
            raise ValueError("polygon component requires outer ring")
        holes = component.get("holes", ())
        if not isinstance(holes, (tuple, list)):
            raise ValueError("polygon holes must be a ring sequence")
        result.append((_ring(component["outer"]), tuple(_ring(hole) for hole in holes)))
    return tuple(result)


def _on_segment(px, py, ax, ay, bx, by):
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    return (cross == 0 and min(ax, bx) <= px <= max(ax, bx)
            and min(ay, by) <= py <= max(ay, by))


def _point_location(point, ring):
    px, py = point
    inside = False
    for index, (ax, ay) in enumerate(ring):
        bx, by = ring[(index + 1) % len(ring)]
        if _on_segment(px, py, ax, ay, bx, by):
            return 0
        if (ay > py) != (by > py):
            crossing_x = ax + (py - ay) * (bx - ax) / (by - ay)
            if px < crossing_x:
                inside = not inside
    return 1 if inside else -1


def _point_in_components(x, y, components):
    point = (x, y)
    for outer, holes in components:
        if _point_location(point, outer) < 0:
            continue
        if any(_point_location(point, hole) >= 0 for hole in holes):
            continue
        return True
    return False


def point_in_geometry(x, y, geometry):
    """Use cell centers; include outer boundaries and exclude hole boundaries."""
    if (isinstance(geometry, tuple) and
            (not geometry or isinstance(geometry[0], tuple) and len(geometry[0]) == 2
             and isinstance(geometry[0][0], tuple))):
        components = geometry
    else:
        components = normalize_geometry(geometry)
    return _point_in_components(x, y, components)


def _segments_intersect(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on(p, q, r):
        return (orient(p, q, r) == 0 and min(p[0], q[0]) <= r[0] <= max(p[0], q[0])
                and min(p[1], q[1]) <= r[1] <= max(p[1], q[1]))

    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 == 0 and on(a, b, c):
        return True
    if o2 == 0 and on(a, b, d):
        return True
    if o3 == 0 and on(c, d, a):
        return True
    if o4 == 0 and on(c, d, b):
        return True
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def _ring_touches_rect(ring, rect):
    xmin, ymin, xmax, ymax = rect
    corners = ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax))
    for index, point in enumerate(ring):
        next_point = ring[(index + 1) % len(ring)]
        if xmin <= point[0] <= xmax and ymin <= point[1] <= ymax:
            return True
        if any(_segments_intersect(point, next_point, corners[i], corners[(i + 1) % 4])
               for i in range(4)):
            return True
    return False


def _component_rect_relation(component, rect):
    outer, holes = component
    xmin, ymin, xmax, ymax = rect
    corners = ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax))
    contained_corners = [
        _point_location(point, outer) >= 0
        and not any(_point_location(point, hole) >= 0 for hole in holes)
        for point in corners
    ]
    boundary_contact = _ring_touches_rect(outer, rect) or any(
        _ring_touches_rect(hole, rect) for hole in holes
    )
    if all(contained_corners) and not boundary_contact:
        return "contained"
    if not any(contained_corners) and not boundary_contact:
        return "disjoint"
    return "uncertain"


def _rect_relation(components, x0, y0, x1, y1):
    rect = (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5)
    if not components:
        return "disjoint"
    relations = [_component_rect_relation(component, rect) for component in components]
    if "contained" in relations:
        return "contained"
    if all(relation == "disjoint" for relation in relations):
        return "disjoint"
    return "uncertain"


def _float_from_bits(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _cell_value(raw, index):
    bits = struct.unpack_from("<I", raw, index * 4)[0]
    return bits, _float_from_bits(bits)


def _stats_for_rect(raw, mask, width, rect, nodata_bits):
    x0, y0, x1, y1 = rect
    valid_count = comparable_count = 0
    minimum = maximum = None
    for y in range(y0, y1):
        for x in range(x0, x1):
            index = y * width + x
            if mask[index] == 0:
                continue
            bits, value = _cell_value(raw, index)
            if bits == nodata_bits:
                continue
            valid_count += 1
            if math.isnan(value):
                continue
            comparable_count += 1
            minimum = value if minimum is None else min(minimum, value)
            maximum = value if maximum is None else max(maximum, value)
    return {
        "valid_count": valid_count,
        "comparable_count": comparable_count,
        "minimum_bits": None if minimum is None else struct.unpack("<I", struct.pack("<f", minimum))[0],
        "maximum_bits": None if maximum is None else struct.unpack("<I", struct.pack("<f", maximum))[0],
    }


def flat_stats(raw, width, height, mask, nodata_bits):
    _validate_source(raw, width, height, mask, "stats")
    stats = _stats_for_rect(raw, mask, width, (0, 0, width, height), nodata_bits)
    return {**stats,
            "minimum": None if stats["minimum_bits"] is None else _float_from_bits(stats["minimum_bits"]),
            "maximum": None if stats["maximum_bits"] is None else _float_from_bits(stats["maximum_bits"])}


def _aggregate_stats(children):
    valid_count = sum(child["valid_count"] for child in children)
    comparable_count = sum(child["comparable_count"] for child in children)
    minima = [_float_from_bits(child["minimum_bits"]) for child in children
              if child["minimum_bits"] is not None]
    maxima = [_float_from_bits(child["maximum_bits"]) for child in children
              if child["maximum_bits"] is not None]
    minimum = min(minima) if minima else None
    maximum = max(maxima) if maxima else None
    return {
        "valid_count": valid_count,
        "comparable_count": comparable_count,
        "minimum_bits": None if minimum is None else struct.unpack("<I", struct.pack("<f", minimum))[0],
        "maximum_bits": None if maximum is None else struct.unpack("<I", struct.pack("<f", maximum))[0],
    }


def _encode_index(index):
    payload = json.dumps(index, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    header = _INDEX_HEADER.pack(_INDEX_MAGIC, _INDEX_VERSION, len(payload))
    body = header + payload
    return body + struct.pack("<I", zlib.crc32(body))


def _decode_index(blob):
    if not isinstance(blob, (bytes, bytearray)) or len(blob) < _INDEX_HEADER.size + 4:
        raise ValueError("missing or truncated index")
    if struct.unpack("<I", blob[-4:])[0] != zlib.crc32(blob[:-4]):
        raise ValueError("index checksum mismatch")
    magic, version, size = _INDEX_HEADER.unpack_from(blob)
    if magic != _INDEX_MAGIC or version != _INDEX_VERSION:
        raise ValueError("unsupported index header")
    if len(blob) != _INDEX_HEADER.size + size + 4:
        raise ValueError("index length mismatch")
    try:
        index = json.loads(blob[_INDEX_HEADER.size:-4])
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid index metadata") from error
    if (not isinstance(index, dict) or index.get("version") != _INDEX_VERSION
            or not isinstance(index.get("source_version"), str)
            or not isinstance(index.get("source_sha256"), str)
            or not isinstance(index.get("nodes"), list)
            or type(index.get("root")) is not int or not 0 <= index["root"] < len(index["nodes"])):
        raise ValueError("invalid index structure")
    return index


def _process_metrics():
    try:
        import resource
        import sys
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(rss * 1024) if sys.platform.startswith("linux") else int(rss)
    except (ImportError, AttributeError):
        return None


def build_index(raw, width, height, mask, *, source_version, leaf_size=64, nodata_bits=None):
    _validate_source(raw, width, height, mask, source_version)
    if leaf_size not in (64, 128, 256, 512):
        raise ValueError("leaf size must be one of 64/128/256/512")
    if nodata_bits is not None and (type(nodata_bits) is not int or not 0 <= nodata_bits <= 0xFFFFFFFF):
        raise ValueError("nodata_bits must be a Float32 word or None")
    started, cpu_started = time.perf_counter(), time.process_time()
    nodes = []
    grid = []
    for y0 in range(0, height, leaf_size):
        row = []
        y1 = min(height, y0 + leaf_size)
        for x0 in range(0, width, leaf_size):
            x1 = min(width, x0 + leaf_size)
            node_id = len(nodes)
            nodes.append({"bounds": [x0, y0, x1, y1], "children": [], "parent": None,
                          **_stats_for_rect(raw, mask, width, (x0, y0, x1, y1), nodata_bits)})
            row.append(node_id)
        grid.append(row)
    while len(grid) > 1 or len(grid[0]) > 1:
        next_grid = []
        for row_start in range(0, len(grid), 2):
            next_row = []
            for col_start in range(0, len(grid[0]), 2):
                children = [grid[y][x] for y in range(row_start, min(row_start + 2, len(grid)))
                            for x in range(col_start, min(col_start + 2, len(grid[0])))]
                child_nodes = [nodes[child] for child in children]
                bounds = [min(node["bounds"][0] for node in child_nodes),
                          min(node["bounds"][1] for node in child_nodes),
                          max(node["bounds"][2] for node in child_nodes),
                          max(node["bounds"][3] for node in child_nodes)]
                parent_id = len(nodes)
                for child in children:
                    nodes[child]["parent"] = parent_id
                nodes.append({"bounds": bounds, "children": children, "parent": None,
                              **_aggregate_stats(child_nodes)})
                next_row.append(parent_id)
            next_grid.append(next_row)
        grid = next_grid
    source_hash = _digest(raw, mask)
    index = {"version": _INDEX_VERSION, "source_version": source_version,
             "source_sha256": source_hash, "width": width, "height": height,
             "leaf_size": leaf_size, "nodata_bits": nodata_bits,
             "root": grid[0][0], "nodes": nodes}
    blob = _encode_index(index)
    root_node = nodes[grid[0][0]]
    root_stats = {
        "valid_count": root_node["valid_count"],
        "comparable_count": root_node["comparable_count"],
        "minimum": (None if root_node["minimum_bits"] is None
                    else _float_from_bits(root_node["minimum_bits"])),
        "maximum": (None if root_node["maximum_bits"] is None
                    else _float_from_bits(root_node["maximum_bits"])),
    }
    return blob, {
        "build_wall_seconds": time.perf_counter() - started,
        "build_cpu_seconds": time.process_time() - cpu_started,
        "index_size_bytes": len(blob), "node_count": len(nodes),
        "leaf_count": sum(not node["children"] for node in nodes),
        "source_sha256": source_hash, "root_stats": root_stats,
        "process_lifetime_peak_rss_bytes": _process_metrics(),
    }


def _scan_scalar(raw, width, height, mask, components, threshold, nodata_bits):
    result = 0
    for y in range(height):
        py = y + 0.5
        for x in range(width):
            index = y * width + x
            if mask[index] == 0 or not _point_in_components(x + 0.5, py, components):
                continue
            bits, value = _cell_value(raw, index)
            if bits != nodata_bits and not math.isnan(value) and value > threshold:
                result += 1
    return result


def scalar_query(raw, width, height, mask, geometry, threshold, *, nodata_bits=None, source_version="scalar"):
    _validate_source(raw, width, height, mask, source_version)
    threshold = _validate_threshold(threshold)
    components = normalize_geometry(geometry)
    started, cpu_started = time.perf_counter(), time.process_time()
    count = _scan_scalar(raw, width, height, mask, components, threshold, nodata_bits)
    cells = width * height
    return {"status": "scalar", "count": count,
            "metrics": {"query_count": 1, "nodes_touched": 0, "cells_tested": cells,
                        "cells_pruned": 0, "cells_aggregated": 0,
                        "decoded_sample_bytes": cells * 4, "decoded_mask_bytes": cells,
                        "source_validation_bytes": 0, "index_bytes_read": 0,
                        "query_wall_seconds": time.perf_counter() - started,
                        "query_cpu_seconds": time.process_time() - cpu_started,
                        "process_lifetime_peak_rss_bytes": _process_metrics()}}


def _indexed_query(index_blob, raw, width, height, mask, geometry, threshold, *,
                   source_version, expected_source_sha256, nodata_bits=None,
                   allow_scalar_fallback=True, traversal="hierarchy"):
    _validate_source(raw, width, height, mask, source_version)
    threshold = _validate_threshold(threshold)
    components = normalize_geometry(geometry)
    started, cpu_started = time.perf_counter(), time.process_time()
    actual_digest = _digest(raw, mask)
    metrics = {"query_count": 1, "nodes_touched": 0, "disjoint_nodes_pruned": 0,
               "elevation_nodes_pruned": 0, "contained_nodes_aggregated": 0,
               "leaf_nodes_scanned": 0, "blocks_touched": 0, "blocks_pruned": 0,
               "blocks_aggregated": 0, "blocks_scanned": 0,
               "cells_tested": 0, "cells_pruned": 0, "cells_aggregated": 0,
               "decoded_sample_bytes": 0, "decoded_mask_bytes": 0,
               "source_validation_bytes": len(raw) + len(mask), "index_bytes_read": 0}
    reason = None
    try:
        index = _decode_index(index_blob)
        metrics["index_bytes_read"] = len(index_blob)
        if index["source_version"] != source_version:
            reason = "stale source version"
        elif index["source_sha256"] != expected_source_sha256 or actual_digest != expected_source_sha256:
            reason = "source digest mismatch"
        elif (index["width"], index["height"], index["nodata_bits"]) != (width, height, nodata_bits):
            reason = "index grid/nodata mismatch"
    except (ValueError, TypeError) as error:
        reason = str(error)
        metrics["index_bytes_read"] = len(index_blob) if isinstance(index_blob, (bytes, bytearray)) else 0
    if reason is not None:
        if not allow_scalar_fallback or actual_digest != expected_source_sha256:
            return {"status": "unavailable", "count": None, "fallback_reason": reason,
                    "metrics": {**metrics, "query_wall_seconds": time.perf_counter() - started,
                                "query_cpu_seconds": time.process_time() - cpu_started,
                                "process_lifetime_peak_rss_bytes": _process_metrics()}}
        count = _scan_scalar(raw, width, height, mask, components, threshold, nodata_bits)
        cells = width * height
        return {"status": "scalar_fallback", "count": count, "fallback_reason": reason,
                "metrics": {**metrics, "cells_tested": cells, "blocks_scanned": 0,
                            "decoded_sample_bytes": cells * 4, "decoded_mask_bytes": cells,
                            "query_wall_seconds": time.perf_counter() - started,
                            "query_cpu_seconds": time.process_time() - cpu_started,
                            "process_lifetime_peak_rss_bytes": _process_metrics()}}

    nodes = index["nodes"]
    pending = ([index["root"]] if traversal == "hierarchy"
               else [node_id for node_id, node in enumerate(nodes) if not node["children"]])
    count = 0
    while pending:
        node = nodes[pending.pop()]
        metrics["nodes_touched"] += 1
        leaf = not node["children"]
        if leaf:
            metrics["blocks_touched"] += 1
        x0, y0, x1, y1 = node["bounds"]
        area = (x1 - x0) * (y1 - y0)
        relation = _rect_relation(components, x0, y0, x1, y1)
        if relation == "disjoint":
            metrics["disjoint_nodes_pruned"] += 1
            metrics["cells_pruned"] += area
            metrics["blocks_pruned"] += int(leaf)
            continue
        if node["comparable_count"] == 0:
            metrics["elevation_nodes_pruned"] += 1
            metrics["cells_pruned"] += area
            metrics["blocks_pruned"] += int(leaf)
            continue
        maximum = _float_from_bits(node["maximum_bits"])
        if maximum <= threshold:
            metrics["elevation_nodes_pruned"] += 1
            metrics["cells_pruned"] += area
            metrics["blocks_pruned"] += int(leaf)
            continue
        if relation == "contained":
            minimum = _float_from_bits(node["minimum_bits"])
            if minimum > threshold:
                count += node["comparable_count"]
                metrics["contained_nodes_aggregated"] += 1
                metrics["cells_aggregated"] += node["comparable_count"]
                metrics["blocks_aggregated"] += int(leaf)
                continue
        if node["children"]:
            if traversal == "hierarchy":
                pending.extend(node["children"])
                continue
            raise RuntimeError("flat block traversal encountered an interior node")
        metrics["leaf_nodes_scanned"] += 1
        metrics["blocks_scanned"] += 1
        metrics["cells_tested"] += area
        metrics["decoded_sample_bytes"] += area * 4
        metrics["decoded_mask_bytes"] += area
        for y in range(y0, y1):
            py = y + 0.5
            for x in range(x0, x1):
                sample_index = y * width + x
                if mask[sample_index] == 0 or not _point_in_components(x + 0.5, py, components):
                    continue
                bits, value = _cell_value(raw, sample_index)
                if bits != nodata_bits and not math.isnan(value) and value > threshold:
                    count += 1
    return {"status": "indexed" if traversal == "hierarchy" else "flat-block",
            "count": count, "metrics": {
                **metrics, "query_wall_seconds": time.perf_counter() - started,
                "query_cpu_seconds": time.process_time() - cpu_started,
                "process_lifetime_peak_rss_bytes": _process_metrics()}}


def indexed_query(index_blob, raw, width, height, mask, geometry, threshold, *,
                  source_version, expected_source_sha256, nodata_bits=None,
                  allow_scalar_fallback=True):
    return _indexed_query(index_blob, raw, width, height, mask, geometry, threshold,
                          source_version=source_version,
                          expected_source_sha256=expected_source_sha256,
                          nodata_bits=nodata_bits,
                          allow_scalar_fallback=allow_scalar_fallback,
                          traversal="hierarchy")


def flat_block_query(index_blob, raw, width, height, mask, geometry, threshold, *,
                     source_version, expected_source_sha256, nodata_bits=None,
                     allow_scalar_fallback=True):
    """Query all leaf summaries; prune exact blocks and scan uncertain leaves."""
    return _indexed_query(index_blob, raw, width, height, mask, geometry, threshold,
                          source_version=source_version,
                          expected_source_sha256=expected_source_sha256,
                          nodata_bits=nodata_bits,
                          allow_scalar_fallback=allow_scalar_fallback,
                          traversal="flat-block")


def update_cell(index_blob, raw, width, height, mask, x, y, new_sample, new_mask, *,
                source_version, new_source_version, expected_source_sha256, nodata_bits=None):
    index = _decode_index(index_blob)
    if (index["source_version"] != source_version or index["source_sha256"] != expected_source_sha256
            or _digest(raw, mask) != expected_source_sha256):
        raise ValueError("update source does not match indexed version")
    if (index["width"], index["height"], index["nodata_bits"]) != (width, height, nodata_bits):
        raise ValueError("update grid/nodata does not match index")
    if not (0 <= x < width and 0 <= y < height) or len(new_sample) != 4 or new_mask not in _MASK_BYTES:
        raise ValueError("invalid single-cell update")
    if not isinstance(new_source_version, str) or not new_source_version or new_source_version == source_version:
        raise ValueError("updated source requires a new version")
    raw_updated, mask_updated = bytearray(raw), bytearray(mask)
    sample_index = y * width + x
    raw_updated[sample_index * 4:(sample_index + 1) * 4] = new_sample
    mask_updated[sample_index] = new_mask
    raw_updated, mask_updated = bytes(raw_updated), bytes(mask_updated)
    leaf_id = next((node_id for node_id, node in enumerate(index["nodes"])
                    if not node["children"] and node["bounds"][0] <= x < node["bounds"][2]
                    and node["bounds"][1] <= y < node["bounds"][3]), None)
    if leaf_id is None:
        raise ValueError("indexed leaf for cell is missing")
    recomputed_cells = 0
    recomputed_nodes = []
    node_id = leaf_id
    while node_id is not None:
        node = index["nodes"][node_id]
        if node_id == leaf_id:
            node.update(_stats_for_rect(raw_updated, mask_updated, width, node["bounds"], nodata_bits))
            b = node["bounds"]
            recomputed_cells = (b[2] - b[0]) * (b[3] - b[1])
        else:
            node.update(_aggregate_stats([index["nodes"][child] for child in node["children"]]))
        recomputed_nodes.append(node_id)
        node_id = node["parent"]
    index["source_version"] = new_source_version
    index["source_sha256"] = _digest(raw_updated, mask_updated)
    result_blob = _encode_index(index)
    return {"index": result_blob, "raw": raw_updated, "mask": mask_updated,
            "source_sha256": index["source_sha256"],
            "metrics": {"single_cells_changed": 1, "recomputed_nodes": len(recomputed_nodes),
                        "recomputed_cells": recomputed_cells,
                        "cell_work_amplification": recomputed_cells,
                        "index_bytes_before": len(index_blob), "index_bytes_written": len(result_blob),
                        "index_write_amplification": len(result_blob) / 5,
                        "source_validation_bytes": len(raw) + len(mask)}}

def synthetic_experiment_report(raw, width, height, mask, geometry, thresholds, *,
                                source_version, nodata_bits=None, single_cell_update):
    """Compare scalar, flat-block, and hierarchy strategies on synthetic input."""
    if not isinstance(thresholds, dict) or not thresholds:
        raise ValueError("named selectivity thresholds are required")
    scalar_results = {
        name: scalar_query(raw, width, height, mask, geometry, threshold,
                           nodata_bits=nodata_bits, source_version=source_version)
        for name, threshold in thresholds.items()
    }
    source_digest = _digest(raw, mask)
    methods = {}
    for leaf_size in (64, 128, 256, 512):
        blob, build = build_index(raw, width, height, mask, source_version=source_version,
                                  leaf_size=leaf_size, nodata_bits=nodata_bits)
        queries = {}
        for name, threshold in thresholds.items():
            scalar = scalar_results[name]
            flat = flat_block_query(blob, raw, width, height, mask, geometry, threshold,
                                    source_version=source_version,
                                    expected_source_sha256=source_digest, nodata_bits=nodata_bits)
            hierarchy = indexed_query(blob, raw, width, height, mask, geometry, threshold,
                                      source_version=source_version,
                                      expected_source_sha256=source_digest, nodata_bits=nodata_bits)
            equal = scalar["count"] == flat["count"] == hierarchy["count"]
            if not equal:
                raise RuntimeError("flat/hierarchy query differs from scalar oracle")
            queries[name] = {
                "threshold": threshold, "result_count": scalar["count"],
                "denominator_cells": width * height,
                "matched_cell_fraction": scalar["count"] / (width * height),
                "exact_equality": equal,
                "scalar_metrics": scalar["metrics"],
                "flat_block_metrics": flat["metrics"],
                "hierarchy_metrics": hierarchy["metrics"],
            }
        updated = update_cell(
            blob, raw, width, height, mask,
            single_cell_update["x"], single_cell_update["y"],
            single_cell_update["sample"], single_cell_update["mask"],
            source_version=source_version,
            new_source_version=single_cell_update["source_version"],
            expected_source_sha256=source_digest, nodata_bits=nodata_bits,
        )
        methods[str(leaf_size)] = {
            "index_size_bytes": len(blob), "index_build": build,
            "queries": queries, "single_cell_update": updated["metrics"],
        }
    same_scanned_cells = all(
        query["flat_block_metrics"]["cells_tested"] == query["hierarchy_metrics"]["cells_tested"]
        for method in methods.values() for query in method["queries"].values()
    )
    decision = ("2x2 hierarchy did not reduce sample/mask cells decoded versus flat-block scans "
                "on this synthetic fixture" if same_scanned_cells else
                "hierarchy reduced sample/mask cells decoded for at least one synthetic query")
    return {
        "scope": "offline synthetic Float32 grid in local pixel coordinates",
        "source_version": source_version, "source_sha256": source_digest,
        "width": width, "height": height, "thresholds": thresholds,
        "queries": {name: {"threshold": thresholds[name], "result_count": result["count"],
                           "denominator_cells": width * height,
                           "matched_cell_fraction": result["count"] / (width * height),
                           "metrics": result["metrics"]}
                    for name, result in scalar_results.items()},
        "methods_by_leaf_size": methods,
        "rss_scope": "process lifetime high-water RSS, not operation-local",
        "physical_io": "not measured",
        "decision": decision,
    }
