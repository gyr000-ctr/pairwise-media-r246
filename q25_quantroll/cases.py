
"""带权 tick 样本构造（按种子生成；验收侧另有未公开的畸形构造）。

一条样本是 16 字节：[tick u32 LE][种类 u8][保留 u8][权重 u16 LE][取值 f64 LE]。
窗口宽 4096 个 tick，窗口编号为 tick 右移 12 位；样本按 tick 不降序到达。
"""
import random
import struct

WINDOW = 1 << 12
PUBLIC = ("uniform", "boundary", "jitter", "burst", "gaps", "markers",
          "padded", "numeric", "tiny", "long", "bulk", "huge", "empty")


def sample(tick, val=1.0, kind=0, flags=0, weight=1):
    return struct.pack("<IBBHd", tick, kind, flags, weight, val)


def stream(case="uniform", seed=7):
    """返回 (字节串, 计入样本数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    if case == "tiny":
        parts = [sample(0, 1.0), sample(4096, -2.5, weight=3),
                 sample(4096, 0.5, weight=2)]
        return b"".join(parts), 3
    if case == "boundary":
        parts = []
        counted = 0
        for k in range(300):
            parts.append(sample(k * WINDOW, float(k % 7) - 3.0, weight=1 + k % 4))
            counted += 1
            if k % 9 == 0:
                parts.append(sample(k * WINDOW, 0.5, weight=7))
                counted += 1
        return b"".join(parts), counted
    if case == "jitter":
        parts = []
        for k in range(1, 161):
            base = k * WINDOW
            for off, wt in ((-1, 1), (0, 2), (1, 1), (300, 1), (700, 3)):
                parts.append(sample(base + off, rnd.gauss(0.0, 1.0), weight=wt))
        return b"".join(parts), 160 * 5
    if case == "burst":
        parts = []
        tick = 0
        for i in range(400):
            if i % 40 == 0:
                tick += 5000
            parts.append(sample(tick, rnd.gauss(0.0, 2.0), weight=1 + i % 3))
            tick += 1
        return b"".join(parts), 400
    if case == "gaps":
        parts = []
        tick = 0
        for i in range(96):
            tick += (1 + i % 5) * WINDOW + i
            parts.append(sample(tick, rnd.uniform(-1.0, 1.0), weight=1))
        return b"".join(parts), 96
    if case == "markers":
        parts = []
        tick = 0
        counted = 0
        for i in range(240):
            tick += 37
            parts.append(sample(tick, rnd.uniform(-1.0, 1.0), weight=1))
            counted += 1
            if i % 3 == 0:
                parts.append(sample(tick, 99.0, kind=1))
        return b"".join(parts), counted
    if case == "padded":
        parts = []
        tick = 0
        counted = 0
        for i in range(240):
            tick += 41
            if i % 4 == 0:
                parts.append(sample(tick, 5.0, kind=1))
            elif i % 7 == 0:
                parts.append(sample(tick, 5.0, weight=0))
            elif i % 11 == 0:
                parts.append(sample((1 << 31) + i, 6.0))
            else:
                parts.append(sample(tick, rnd.uniform(-1.0, 1.0), weight=2))
                counted += 1
        return b"".join(parts), counted
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324)
        parts = []
        tick = 0
        for i, v in enumerate(vals):
            tick += 512
            parts.append(sample(tick, v, weight=1 + i % 3))
        return b"".join(parts), len(vals)
    if case == "long":
        parts = []
        tick = 0
        for i in range(8192):
            tick += 256
            parts.append(sample(tick, rnd.gauss(0.0, 1.0), weight=1 + i % 5))
        return b"".join(parts), 8192
    if case == "bulk":
        parts = []
        tick = 0
        for i in range(1024):
            tick += 32
            parts.append(sample(tick, rnd.uniform(-2.0, 2.0), weight=1 + i % 4))
        return b"".join(parts), 1024
    if case == "huge":
        parts = []
        tick = 0
        for i in range(262144):
            tick += 1
            parts.append(sample(tick, 0.5, weight=1))
        return b"".join(parts), 262144
    if case == "uniform":
        parts = []
        tick = 0
        for i in range(2048):
            tick += 500
            parts.append(sample(tick, rnd.gauss(0.0, 1.0), weight=1 + i % 3))
        return b"".join(parts), 2048
    raise ValueError(case)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / record / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "record":
        return [data[i:i + 16] for i in range(0, n, 16)] or [b""]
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
