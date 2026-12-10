
"""分片日志帧构造（按种子生成；验收侧另有未公开的畸形构造与截断构造）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，表示长度
字段的字节宽度。载荷是 [键 u32 LE][标志 u16 LE][采样数 u16 LE][采样数 个 f64 LE]，
长度等于 8 + 8×采样数，取值落在 8..2048 且必须能用 w 字节表示。
"""
import random
import struct

MAXLEN = 2048
PUBLIC = ("w1", "w2", "w4", "mixed", "sparse", "long", "numeric", "tiny",
          "skip", "bulk", "huge", "empty")


def cap(w):
    """宽度 w 下单帧最多能装的采样数。"""
    return min((MAXLEN - 8) // 8, ((1 << (8 * w)) - 1 - 8) // 8)


def frame(w, key, flags, vals):
    body = struct.pack("<IHH", key, flags, len(vals)) + struct.pack(
        "%dd" % len(vals), *vals)
    assert 8 <= len(body) <= MAXLEN and len(body) < (1 << (8 * w)), (w, len(body))
    return bytes([w]) + b"\x00" * (w - 1) + len(body).to_bytes(w, "little") + body


def _vals(rnd, n, wide=True):
    if not wide:
        return [rnd.uniform(-3.0, 3.0) for _ in range(n)]
    return [rnd.gauss(0.0, 1.0) * 10.0 ** rnd.choice((0, 40, 80, 140, -40))
            for _ in range(n)]


def stream(case="mixed", seed=7):
    """返回 (字节串, 计入帧数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    parts = []
    if case == "w1":
        for i in range(24):
            parts.append(frame(1, i * 7, 0, _vals(rnd, 1 + i % cap(1))))
        return b"".join(parts), len(parts)
    if case == "w2":
        for i in range(24):
            parts.append(frame(2, i * 11, 0, _vals(rnd, 2 + i * 7 % 180)))
        return b"".join(parts), len(parts)
    if case == "w4":
        for i in range(12):
            parts.append(frame(4, i * 13, 0, _vals(rnd, 200 + i * 5)))
        return b"".join(parts), len(parts)
    if case == "mixed":
        for i in range(36):
            w = (1, 2, 4, 2)[i % 4]
            parts.append(frame(w, i * 3, 0, _vals(rnd, 1 + i % cap(w))))
        return b"".join(parts), len(parts)
    if case == "sparse":
        for i in range(12):
            w = (1, 4, 2)[i % 3]
            parts.append(frame(w, i, 0, _vals(rnd, cap(w) - i % 3)))
        return b"".join(parts), len(parts)
    if case == "long":
        for i in range(6):
            w = (2, 4, 2)[i % 3]
            parts.append(frame(w, i, 0, _vals(rnd, cap(w))))
        return b"".join(parts), len(parts)
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324,
                1e300, -1e300)
        for i in range(0, len(vals), 2):
            w = (1, 2, 4)[(i // 2) % 3]
            parts.append(frame(w, i, 0, list(vals[i:i + 2])))
        return b"".join(parts), len(parts)
    if case == "tiny":
        parts = [frame(1, 3, 0, [1.5]), frame(2, 5, 0, [-2.25, 0.5]),
                 frame(4, 7, 0, [1e-3])]
        return b"".join(parts), 3
    if case == "skip":
        parts = [frame(1, 5, 0, [1.0]), frame(1, 1048576, 0, [9.0]),
                 frame(2, 7, 1, [2.0]), frame(4, 9, 0, [3.0, 4.0]),
                 frame(1, 2000000, 0, [8.0]), frame(2, 11, 0, [5.0])]
        return b"".join(parts), 4
    if case == "bulk":
        for i in range(1024):
            parts.append(frame(2, i, 0, _vals(rnd, 24, wide=False)))
        return b"".join(parts), len(parts)
    if case == "huge":
        for i in range(2048):
            parts.append(frame(4, i, 0, _vals(rnd, 255, wide=False)))
        return b"".join(parts), len(parts)
    raise ValueError(case)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / pairs / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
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
