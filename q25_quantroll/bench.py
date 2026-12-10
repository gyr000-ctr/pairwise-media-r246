
import time

import cases
import core


def main():
    for case in ("uniform", "boundary", "jitter", "burst", "gaps", "markers"):
        raw, k = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.rollup([raw])
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s samples=%d counted=%d windows=%d weight=%d skip=%r ms=%.3f total=%.17g"
              % (case, len(raw) // 16, got["samples"], got["windows"],
                 got["weight"], st["skip"], dt, got["total"]))
    raw, k = cases.stream("long", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.rollup([raw])
        dt = time.perf_counter() - t0
        rate = (len(raw) // 16) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("long samples=%d samples_per_s=%.0f" % (len(raw) // 16, best))
    print("done")


if __name__ == "__main__":
    main()
