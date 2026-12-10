
"""分片统计块构造（按种子生成；验收侧另有未公开的畸形构造与截断构造）。

一个块是 [载荷字节数 u32 LE][载荷]；载荷由若干 40 字节条目组成，条目布局是
[分片号 u32 LE][轮次 u32 LE][样本数 u32 LE][保留 u32 LE][合计 f64 LE]
[平方合计 f64 LE][绝对值上界 f64 LE]。载荷字节数不超过 640。
"""
import random
import struct

SHARDS = 16
ENTRY = 40
MAXPAY = 640


def entry(shard, attempt, cnt, s, sq, mx):
    return struct.pack("<IIIIddd", shard, attempt, cnt, 0, s, sq, mx)


def block(entries):
    pay = b"".join(entries)
    assert len(pay) <= MAXPAY, len(pay)
    return struct.pack("<I", len(pay)) + pay


def pack(entries, seed=7, low=1, high=3):
    """把条目切进大小不一的块。"""
    rnd = random.Random(seed)
    out = []
    i = 0
    while i < len(entries):
        k = rnd.randint(low, high)
        out.append(block(entries[i:i + k]))
        i += k
    return out or [b""]


def stream(case="uniform", seed=7):
    """返回块序列（每个元素是一段字节）。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [b""]
    if case == "single":
        return [block([entry(3, 1, 4, 1.5, 3.5, 1.0)])]
    if case == "retry":
        ents = []
        for att in range(1, 6):
            for sh in range(4):
                ents.append(entry(sh, att, 2 * att, float(att) + sh, 2.0, 1.0))
        return pack(ents, seed, 1, 4)
    if case == "dup":
        e = entry(5, 3, 6, 2.5, 4.0, 1.5)
        return pack([e, e, entry(5, 2, 1, 9.0, 99.0, 9.0), e], seed, 2, 3)
    if case == "numeric":
        vals = ((1e150, 1e300, 1e150), (-1e150, 1e300, 1e150),
                (5e149, 2.5e299, 5e149), (1e16, 1e32, 1e16), (1.0, 1.0, 1.0),
                (-1e16, 1e32, 1e16), (5e-324, 5e-324, 5e-324),
                (-5e-324, 5e-324, 5e-324))
        ents = [entry(i % 8, 1, 1, *v) for i, v in enumerate(vals)]
        return pack(ents, seed, 1, 2)
    if case == "uniform":
        ents = []
        for att in range(1, 4):
            for sh in range(10):
                c = 3 + (sh * att) % 7
                ents.append(entry(sh, att, c, rnd.gauss(0.0, 1.0),
                                  rnd.uniform(0.0, 4.0), 2.0))
        return pack(ents, seed, 1, 5)
    if case == "tail":
        base = block([entry(1, 1, 2, 1.0, 2.0, 1.0),
                      entry(2, 1, 3, 4.0, 8.0, 2.0)])
        return [base, block([entry(4, 1, 1, 0.5, 0.25, 0.5)]) + b"\x01\x02"]
    if case == "bulk":
        ents = []
        for att in range(1, 7):
            for sh in range(16):
                ents.append(entry(sh, att, 2, 0.5 * att + sh, 1.0, 4.0))
        return pack(ents, seed, 8, 16)
    if case == "huge":
        ents = []
        for b in range(4096):
            for sh in range(16):
                ents.append(entry(sh, 1 + b % 5, 4, 0.25 * (b % 5) + sh, 1.0, 2.0))
        return pack(ents, seed, 12, 16)
    raise ValueError(case)


def split(blocks, mode="whole", seed=7, k=3):
    """把块序列按字节重新切成片段（whole / byte / entry / random）。"""
    raw = b"".join(blocks)
    n = len(raw)
    if mode == "whole":
        return [raw] if n else [b""]
    if mode == "byte":
        return [raw[i:i + 1] for i in range(n)] or [b""]
    if mode == "entry":
        return [raw[i:i + 40] for i in range(0, n, 40)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(raw[prev:c])
            prev = c
        out.append(raw[prev:])
        return out
    raise ValueError(mode)
