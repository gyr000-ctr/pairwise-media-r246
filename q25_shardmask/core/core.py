
"""分片掩码对齐（现象：各卡上报的分片位图收齐才能定，先算后算就得出不同的
覆盖集与合计，跨片残记录还会把覆盖集合算成两半）。

一条记录是 16 字节：[掩码 u64 LE][取值 f64 LE]。掩码 bit63 必须为 1（哨兵位），
bit60 与 bit61 为保留位，bit62 为标记位，低 60 位是活跃分片位。
全局掩码取全部计入记录活跃位的并集；只有活跃位恰好等于全局掩码的记录才计入合计。
返回 {"mask", "records", "total", "max_abs"}：全局掩码（只含活跃位）、覆盖记录数、
覆盖记录的取值合计、覆盖记录取值的绝对值上界。
错误码：40001 记录数超过 262144、40002 哨兵位为 0、40003 保留位非零、
40004 取值含 NaN 或无穷、40005 活跃位全零为致命型；40006 标记位非零、40007 尾部
残字节为跳过型，整条丢弃不抛错。同一条记录命中多条时按编号从小到大取第一条。

实现采用常量内存的流式两趟扫描：chunks 可重复迭代，全程不拼接输入、不缓存记录，
因此新增内存峰值与输入规模无关。第一趟边重组跨片残记录边校验并求活跃位并集；
第二趟只对活跃位恰好等于并集的记录做 fsum 聚合（生成器喂入，不落地）。
"""

import math
import struct
import threading

_ACTIVE = (1 << 60) - 1
_SENT = 1 << 63
_RESV = 3 << 60
_MARK = 1 << 62
_MAX_RECORDS = 262144
_RECORD_SIZE = 16

_STRUCT = struct.Struct("<Qd")
_unpack_from = _STRUCT.unpack_from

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


def _records(chunks):
    """跨片重组 16 字节记录。

    纯流式：只在片段边界保留至多 15 字节残块（bytearray），不拼接整块输入；
    片段内部用偏移直接 unpack，不产生记录级副本。产出 (mask, val) 序列。
    """
    carry = bytearray()
    for chunk in chunks:
        total = len(chunk)
        pos = 0
        if carry:
            need = _RECORD_SIZE - len(carry)
            if total < need:
                carry.extend(chunk)
                continue
            carry.extend(chunk[:need])
            yield _unpack_from(carry, 0)
            pos = need
            carry = bytearray()
        limit = total - (total - pos) % _RECORD_SIZE
        while pos < limit:
            yield _unpack_from(chunk, pos)
            pos += _RECORD_SIZE
        if pos < total:
            carry = bytearray(chunk[pos:])
    # 剩余不足一条记录的残字节由调用方按长度另行计数（40007）


def merge(chunks):
    """chunks: 片段序列（可重复迭代，每片可为空）。

    同一份数据无论怎么切分，结果逐位一致；新增内存为常量，不随规模增长。
    """
    with _STATS_LOCK:
        _STATS["calls"] += 1

    # 第一趟：重组 + 逐记录校验（错误码按 40002..40005、再 40001、再 40006 的
    # 优先级，与只读参照逐条一致），同时求全部计入记录活跃位的并集。
    global_mask = 0
    n_records = 0
    skip_mark = 0
    total_len = 0
    isfinite = math.isfinite
    for chunk in chunks:
        total_len += len(chunk)
    for mask, val in _records(chunks):
        if not (mask & _SENT):
            raise ValueError(40002)
        if mask & _RESV:
            raise ValueError(40003)
        if not isfinite(val):
            raise ValueError(40004)
        active = mask & _ACTIVE
        if not active:
            raise ValueError(40005)
        n_records += 1
        if n_records > _MAX_RECORDS:
            raise ValueError(40001)
        if mask & _MARK:
            skip_mark += 1
            continue
        global_mask |= active

    if skip_mark:
        with _STATS_LOCK:
            _STATS["skip"][40006] = _STATS["skip"].get(40006, 0) + skip_mark
    if total_len % _RECORD_SIZE:
        with _STATS_LOCK:
            _STATS["skip"][40007] = _STATS["skip"].get(40007, 0) + 1

    # 第二趟：并集已定，只有活跃位恰好等于全局掩码的记录才计入。
    # fsum 以生成器流式喂入，正确舍入且不落地取值列表。
    if global_mask == 0:
        return {"mask": 0, "records": 0, "total": 0.0, "max_abs": 0.0}

    cover_count = 0
    max_abs = 0.0

    def covered_values():
        nonlocal cover_count, max_abs
        for mask, val in _records(chunks):
            # 标记位记录在第一趟已整条跳过（不参与并集），此处同样不得计入。
            if mask & _MARK:
                continue
            if (mask & _ACTIVE) == global_mask:
                cover_count += 1
                av = abs(val)
                if av > max_abs:
                    max_abs = av
                yield val

    total = math.fsum(covered_values())
    return {"mask": global_mask, "records": cover_count,
            "total": total, "max_abs": max_abs}
