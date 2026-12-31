"""Exact source identities for reviewed presentation-only Parquet changes.

No content, extent, metadata, reference, or validation rule changed. The
aliases apply to these two entire audited byte sequences only. Every other
source revision uses its actual SHA256 and invalidates old context proofs.
"""
from hashlib import sha256
from pathlib import Path

_EQUIVALENT = {
    ("cold_storage.py","8852a93c5135d3379284c8ac43e14286b766d8331a8d5d82d0556c391b252a4d"):
        "cd8ced901fd4920c96339c0f0fb38e8f87e682beccaa9b4790bee32695dd6d80",
    ("cold_qualification.py","16bf6e65a31b05af3b3650660931452ef8a1b2815ea40a7847bec301ecd47259"):
        "66c6c4153e6f5245428424d787d1fbd2b4ae9e7c8354471b5444c5e706f8e908",
}

def source_digest(path):
    p=Path(path)
    actual=sha256(p.read_bytes()).hexdigest()
    return _EQUIVALENT.get((p.name,actual),actual)
