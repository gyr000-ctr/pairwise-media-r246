
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import random
import struct
import threading
from fractions import Fraction

import cases
import core
import witness

"""公开检查公共部分：指标阈值、交错计时与峰值观测。"""
import gc
import sys
import time
import tracemalloc

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个单位的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def no_drop(measure, unit="每单位", tries=4):
    best = None
    for _ in range(tries):
        t_small, t_big = measure()
        if best is None or t_big / t_small < best[1] / best[0]:
            best = (t_small, t_big)
        if t_big <= (1.0 + DROP) * t_small:
            return
    t_small, t_big = best
    fail("规模放大 10 倍后%s耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
         % (unit, t_small * 1e9, t_big * 1e9, DROP * 100))


_INF = float("inf")
SHARDS = 16


def parse_blocks(chunks):
    """第二条参照：整块摊平后逐块归集（与只读参照的两两回看算法不同）。"""
    raw = b"".join(chunks)
    entries = []
    i = 0
    L = len(raw)
    while i < L:
        if L - i < 4:
            break
        pay = int.from_bytes(raw[i:i + 4], "little")
        if pay > 640:
            raise ValueError(40001)
        if pay % 40:
            raise ValueError(40002)
        if i + 4 + pay > L:
            break
        off = i + 4
        end = off + pay
        while off < end:
            sh, att, c, res, s, sq, mx = struct.unpack_from("<IIIIddd", raw, off)
            if res:
                raise ValueError(40003)
            if sh >= SHARDS:
                raise ValueError(40004)
            for x in (s, sq, mx):
                if x != x or x == _INF or x == -_INF:
                    raise ValueError(40005)
            entries.append((sh, att, c, s, sq, mx))
            off += 40
        i = end
    return entries


def exact(chunks):
    entries = parse_blocks(chunks)
    skip = {}
    seen = {}
    for sh, att, c, s, sq, mx in entries:
        key = (sh, att)
        prev = seen.get(key)
        if prev is None:
            seen[key] = (c, s, sq, mx)
        elif prev != (c, s, sq, mx):
            raise ValueError(40006)
        else:
            skip[40007] = skip.get(40007, 0) + 1
    chosen = {}
    for sh, att, c, s, sq, mx in entries:
        cur = chosen.get(sh)
        if cur is None or att > cur[0]:
            chosen[sh] = (att, c, s, sq, mx)
    n = 0
    total = Fraction(0)
    sq_t = Fraction(0)
    mx = 0.0
    for sh in chosen:
        _att, c, s, sq, m = chosen[sh]
        n += c
        total += Fraction(s)
        sq_t += Fraction(sq)
        if m > mx:
            mx = m
    return {"shards": len(chosen), "n": n, "sum": float(total),
            "mean": float(total / n) if n else 0.0, "sumsq": float(sq_t),
            "max_abs": mx, "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("shards", "n"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("sum", "mean", "sumsq", "max_abs"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def run(parts):
    pulled = {"n": 0}

    def feed():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.merge(feed())
    if parts and pulled["n"] != len(parts):
        fail("片段消费次数不对")
    return got


def both(blocks, parts, tag):
    exp = exact([b"".join(blocks)])
    core.reset_stats()
    got = run(parts)
    verify(got, exp, tag + "/整块重算")
    verify(got, witness.merge(parts), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def rentry(sh, att, cnt, res, s, sq, mx):
    return struct.pack("<IIIIddd", sh, att, cnt, res, s, sq, mx)


def rblock(pay):
    return struct.pack("<I", len(pay)) + pay


def main():
    # 一、功能：六类块形态 × 任意切分（整块 / 逐字节 / 条目对齐 / 随机千组）
    for case in ("single", "retry", "dup", "numeric", "uniform", "tail"):
        blocks = cases.stream(case, 7)
        exp = exact([b"".join(blocks)])
        for mode, k in (("whole", 0), ("byte", 0), ("entry", 0), ("random", 2),
                        ("random", 9), ("random", 300)):
            parts = cases.split(blocks, mode, seed=k, k=k)
            got = run(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
        verify(witness.merge(cases.split(blocks, "whole")), exp, case + "/只读参照")

    # 二、空输入与空块
    for blocks in ([b""], [b"", b""], [rblock(b"")]):
        verify(run(blocks), {"shards": 0, "n": 0, "sum": 0.0, "mean": 0.0,
                             "sumsq": 0.0, "max_abs": 0.0}, "空输入")

    # 三、轮次：每个分片只采用轮次最高的一条，旧轮次不影响合计
    for case in ("retry", "dup"):
        blocks = cases.stream(case, 13)
        exp = exact([b"".join(blocks)])
        for _ in range(2):
            verify(run(cases.split(blocks, "whole")), exp, case + "/连续")
        verify(run(cases.split(blocks, "entry")), exp, case + "/条目切分")

    # 四、精度：1e150 尺度混排、1e16 近抵消、次正规
    for case in ("numeric",):
        blocks = cases.stream(case, 9)
        for mode in ("whole", "byte", "random"):
            both(blocks, cases.split(blocks, mode, seed=3, k=4), case + "/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏块之后仍可继续
    good = cases.stream("uniform", 5)
    bad = [
        (40001, [struct.pack("<I", 641)]),
        (40002, [struct.pack("<I", 41) + b"\x00" * 41]),
        (40003, [rblock(rentry(1, 1, 2, 1, 1.0, 2.0, 1.0))]),
        (40004, [rblock(rentry(16, 1, 2, 0, 1.0, 2.0, 1.0))]),
        (40005, [rblock(rentry(1, 1, 2, 0, float("nan"), 2.0, 1.0))]),
        (40005, [rblock(rentry(1, 1, 2, 0, 1.0, float("inf"), 1.0))]),
        (40005, [rblock(rentry(1, 1, 2, 0, 1.0, 2.0, float("-inf")))]),
        (40006, [rblock(rentry(1, 1, 2, 0, 1.0, 2.0, 1.0)
                        + rentry(1, 1, 2, 0, 3.0, 2.0, 1.0))]),
        (40006, [rblock(rentry(1, 2, 4, 0, 1.0, 2.0, 1.0)),
                 rblock(rentry(1, 2, 4, 0, 1.0, 2.0, 9.0))]),
    ]
    for code, blocks in bad:
        for parts in (blocks, [b"".join(blocks)],
                      [x[i:i + 1] for x in blocks for i in range(len(x))]):
            try:
                core.merge(parts)
                fail("畸形块 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形块错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形块抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run(cases.split(good, "byte")), exact([b"".join(good)]), "坏块之后复算")

    # 六、跳过型：同轮次同内容只算一次，跳过计数可查
    e = rentry(4, 7, 5, 0, 2.0, 4.0, 2.0)
    core.reset_stats()
    got = run([rblock(e + e + e)])
    st = core.stats()
    if got["shards"] != 1 or got["n"] != 5 or abs(got["sum"] - 2.0) > 1e-12:
        fail("重复条目对齐结果不对：%r" % (got,))
    if st.get("skip") != {40007: 2}:
        fail("重复条目跳过计数 %r 期望 2" % (st.get("skip"),))

    # 七、尾部截断：任意前缀只丢尾部残块，不报错
    blocks = cases.stream("uniform", 21)
    raw = b"".join(blocks)
    exp0 = exact([raw])
    for cut in (0, 1, 3, 4, 5, 43, 44, 45, len(raw) - 1, len(raw)):
        verify(run([raw[:cut]]), exact([raw[:cut]]), "截断%d" % cut)
    verify(run([raw]), exp0, "截断后整块")

    # 八、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与分片数无关
    small = cases.stream("bulk", 3)[0][:4096]
    huge = cases.stream("huge", 4)[0]
    mid = huge[:1 << 20]
    bulk = huge[:4 << 20]
    for name, blob in (("4KB", small), ("1MB", mid), ("4MB", bulk)):
        got, peak = peak_of(lambda: core.merge([blob]))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        verify(got, exact([blob]), "资源/" + name)

    # 九、性能：与只读参照比吞吐，且规模放大 10 倍后每块耗时涨幅 ≤10%
    blocks = [rblock(b"".join(rentry(i, b + 1, 2, 0, 1.5 + i, 2.0, 1.5)
                               for i in range(16)))
              for b in range(128)]
    exp = exact([b"".join(blocks)])
    tb, tn = best_pair(lambda: witness.merge(blocks), lambda: core.merge(blocks))
    verify(core.merge(blocks), exp, "性能档")
    verify(core.merge(blocks), witness.merge(blocks), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    base = [rblock(b"".join(rentry(i % 16, 1, 2, 0, 1.5, 2.0, 1.5)
                            for i in range(8)))]
    big = base * 10
    core.merge(base)
    core.merge(big)

    def again():
        return per_unit_pair(lambda: core.merge(base),
                             lambda: core.merge(big), 8, 80, reps=25)

    no_drop(again, "每条目")

    # 十、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("uniform", "retry", "dup", "numeric"):
        blocks = cases.stream(case, 41)
        docs.append((blocks, exact([b"".join(blocks)])))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                blocks, exp = docs[(k + r) % len(docs)]
                verify(run(cases.split(blocks, "random", seed=k + 1, k=5)), exp,
                       "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for blocks, exp in docs:
        verify(run(cases.split(blocks, "entry")), exp, "并发后复算")

    # 十一、工具链
    import bench
    bench.main()
    print("OK batchseq")
    sys.exit(0)


if __name__ == "__main__":
    main()
