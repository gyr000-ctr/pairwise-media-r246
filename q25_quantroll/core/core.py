
"""带权窗口汇总（现象：样本落在窗口边界那一格时时此时彼，长序列跑下来窗口合计
与总合计缓慢对不上）。

一条样本是 16 字节：[tick u32 LE][种类 u8][保留 u8][权重 u16 LE][取值 f64 LE]；
窗口宽 4096 个 tick，窗口编号为 tick 右移 12 位。
返回 {"windows", "samples", "weight", "total", "max_window", "digest"}：触达窗口数、
计入样本数、权重合计、取值合计、单窗取值合计的最大值（没有窗口时取 0.0）、
各窗口计数摘要的异或（窗口号、样本数、权重合计三字段）。
错误码：40001 种类码大于 1、40002 保留字节非零、40003 取值含 NaN 或无穷、
40004 tick 小于上一条计入样本的 tick，以上为致命型；40005 tick 不小于 2^31、
40006 权重为零、40007 种类码为 1 的标记样本为跳过型，不抛错也不推进时间线。
同一批样本命中多条时按编号从小到大取第一条；尾部残字节直接丢弃。

实现要点：
- 不拼接全部片段：每个 chunk 直接按偏移解析，跨 chunk 的至多 15 字节残帧
  只在边界处拼成一条 16 字节记录，因此新增内存与规模无关（O(1) 状态）。
- 样本 tick 对“计入样本”单调不降（40004 保证），故窗口号单调不降，
  同一时刻只需持有当前窗口的状态；窗口关闭时即结算摘要/最大值/异或。
- 取值合计用 Shewchuk 误差无关部分和增量累加（与 math.fsum 同一精确展开），
  结算时 math.fsum(部分和) 得到与只读参照逐位相同的正确舍入结果。
"""

import math
import struct
import threading
import zlib

__all__ = ("rollup", "reset_stats", "stats")

_WINDOW_SHIFT = 12
_WINDOW_SIZE = 1 << _WINDOW_SHIFT
_TICK_LIMIT = 1 << 31
_RECORD_SIZE = 16
_RECORD_FMT = struct.Struct("<IBBHd")  # tick u32, kind u8, reserved u8, weight u16, value f64
_PACK = struct.Struct("<IIQ").pack      # 窗口号 u32、窗口计数 u32、窗口权重合计 u64
_CRC32 = zlib.crc32
_FSUM = math.fsum
_INF = float("inf")
_NINF = -_INF

_STATS = {"calls": 0, "skip": {}}
_STATS_LOCK = threading.Lock()


def reset_stats():
    with _STATS_LOCK:
        _STATS["calls"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    with _STATS_LOCK:
        d = dict(_STATS)
        d["skip"] = dict(_STATS["skip"])
    return d


def _shew_add(partials, x):
    """把 x 以误差无关方式并入 Shewchuk 部分和展开（CPython math.fsum 同款）。

    调用后 sum(partials)（实数意义）恒等于已加入全部数值之和；
    最终用 math.fsum(partials) 即得与 math.fsum(原始序列) 逐位一致的结果。
    """
    i = 0
    n = len(partials)
    for j in range(n):
        y = partials[j]
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        lo = y - (hi - x)
        if lo != 0.0:
            partials[i] = lo
            i += 1
        x = hi
    if i < n:
        del partials[i:]
    partials.append(x)


def rollup(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    with _STATS_LOCK:
        _STATS["calls"] += 1
    skip_counts = _STATS["skip"]

    unpack = _RECORD_FMT.unpack_from
    pack = _PACK
    crc32 = _CRC32
    shew_add = _shew_add
    inf = _INF
    ninf = _NINF

    tail = b""                # 上一片尾部不足 16 字节的残帧（长度 0..15）
    last_tick = -1            # 上一条“计入”样本的 tick
    samples = 0               # 计入样本数
    weight_total = 0          # 权重合计（整数）
    windows = 0                # 触达窗口数
    digest = 0                 # 窗口摘要异或
    best = None               # 单窗取值合计最大值（float 或 None）

    cur_w = -1                 # 当前窗口号
    cur_cnt = 0                # 当前窗口计入样本数
    cur_wt = 0                 # 当前窗口权重合计
    win_p = []                 # 当前窗口取值的 Shewchuk 部分和
    total_p = []               # 全部计入取值的 Shewchuk 部分和

    for chunk in chunks:
        if not isinstance(chunk, bytes):
            chunk = bytes(chunk)
        clen = len(chunk)
        pos = 0

        if tail:
            need = _RECORD_SIZE - len(tail)
            if clen < need:
                # 本片仍不足以凑齐一条记录：继续携带残字节
                tail = tail + chunk
                continue
            # 用残帧 + 本片前 need 字节拼成恰好一条完整记录
            boundary = tail + chunk[:need]
            tail = b""
            pos = need
            body = (boundary, 0, 1)
            rest = (chunk, pos, (clen - pos) >> 4)
            segments = (body, rest)
            tail = chunk[pos + (rest[2] << 4):]
        else:
            nrec = clen >> 4
            segments = ((chunk, 0, nrec),)
            tail = chunk[nrec << 4:]

        for buf, base, count in segments:
            for k in range(count):
                o = base + (k << 4)
                tick, kind, _reserved, wt, val = unpack(buf, o)

                # 七类畸形按编号 40001..40007 升序判定；致命型立即终止。
                if kind >= 2:                      # 40001 种类码大于 1
                    raise ValueError(40001)
                if buf[o + 5] != 0:               # 40002 保留字节非零
                    raise ValueError(40002)
                if val != val or val == inf or val == ninf:  # 40003 NaN/无穷
                    raise ValueError(40003)
                if tick < last_tick:              # 40004 tick 回退（对上一条计入样本）
                    raise ValueError(40004)
                if tick >= _TICK_LIMIT:           # 40005 tick >= 2^31：整条丢弃
                    with _STATS_LOCK:
                        skip_counts[40005] = skip_counts.get(40005, 0) + 1
                    continue
                if wt == 0:                       # 40006 权重为零：整条丢弃
                    with _STATS_LOCK:
                        skip_counts[40006] = skip_counts.get(40006, 0) + 1
                    continue
                if kind == 1:                     # 40007 标记样本：整条丢弃
                    with _STATS_LOCK:
                        skip_counts[40007] = skip_counts.get(40007, 0) + 1
                    continue

                # —— 计入样本：推进时间线并归集到当前窗口 ——
                last_tick = tick
                samples += 1
                weight_total += wt
                shew_add(total_p, val)

                w = tick >> _WINDOW_SHIFT
                if w != cur_w:
                    if cur_cnt:
                        # 结算上一个窗口（窗口号单调不降，切换即关闭）
                        win_sum = _FSUM(win_p)
                        windows += 1
                        digest ^= crc32(pack(cur_w, cur_cnt, cur_wt))
                        if best is None or win_sum > best:
                            best = win_sum
                        win_p = []
                        cur_cnt = 0
                        cur_wt = 0
                    cur_w = w
                cur_cnt += 1
                cur_wt += wt
                shew_add(win_p, val)

    # 结算最后一个窗口
    if cur_cnt:
        win_sum = _FSUM(win_p)
        windows += 1
        digest ^= crc32(pack(cur_w, cur_cnt, cur_wt))
        if best is None or win_sum > best:
            best = win_sum

    total = _FSUM(total_p)
    return {
        "windows": windows,
        "samples": samples,
        "weight": weight_total,
        "total": total,
        "max_window": 0.0 if best is None else best,
        "digest": digest & 0xFFFFFFFF,
    }
