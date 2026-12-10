
"""分片掩码记录构造（按种子生成；验收侧另有未公开的畸形构造与截断构造）。

一条记录是 16 字节：[掩码 u64 LE][取值 f64 LE]。掩码 bit63 必须为 1（哨兵位），
bit60 与 bit61 为保留位且必须为 0，bit62 为标记位，低 60 位是活跃分片位。
"""
import random
import struct

ACTIVE = (1 << 60) - 1
SENT = 1 << 63
RESV = 3 << 60
MARK = 1 << 62


def rec(mask, val):
    return struct.pack("<Qd", mask, val)


def stream(case="uniform", seed=7):
    """返回一条字节串（记录首尾相接）。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b""
    if case == "single":
        return rec(SENT | 0b101, 1.5)
    if case == "dense":
        return b"".join(rec(SENT | ACTIVE, rnd.gauss(0.0, 1.0)) for _ in range(64))
    if case == "sparse":
        return b"".join(rec(SENT | (1 << (k % 60)) | (1 << ((k * 7) % 60)),
                            rnd.uniform(-1.0, 1.0)) for k in range(96))
    if case == "uniform":
        masks = (0x0F, 0x0F, 0x0F, 0x0F, 0x07, 0x03, 0x1F, 0x0E)
        return b"".join(rec(SENT | rnd.choice(masks), rnd.gauss(0.0, 1.0))
                        for _ in range(256))
    if case == "marker":
        out = []
        for k in range(64):
            out.append(rec(SENT | 0xFFFF, 1.0))
            if k % 5 == 0:
                out.append(rec(SENT | MARK | 0x1FFFF, 99.0))
        return b"".join(out)
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324)
        return b"".join(rec(SENT | 1, v) for v in vals)
    if case == "tiny":
        return b"".join([rec(SENT | 0b011, 1.0), rec(SENT | 0b111, 2.0),
                         rec(SENT | 0b111, 3.0)])
    if case == "tail":
        return b"".join(rec(SENT | 0b111, 1.0) for _ in range(4)) + b"\x01\x02"
    if case == "bulk":
        return b"".join(rec(SENT | 0x3F, rnd.uniform(-2.0, 2.0)) for _ in range(2048))
    if case == "huge":
        return b"".join(rec(SENT | 0x3F, 0.5) for _ in range(262144))
    raise ValueError(case)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / pairs / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 7] for i in range(0, n, 7)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
