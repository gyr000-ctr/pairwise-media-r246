
import time

import cases
import core


def main():
    for case in ("single", "dense", "sparse", "uniform", "marker", "numeric"):
        raw = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.merge([raw])
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s records=%d mask=%#x cover=%d skip=%r ms=%.3f total=%.17g max=%.17g"
              % (case, len(raw) // 16, got["mask"], got["records"], st["skip"], dt,
                 got["total"], got["max_abs"]))
    raw = cases.stream("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.merge([raw])
        dt = time.perf_counter() - t0
        rate = (len(raw) // 16) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk records=%d records_per_s=%.0f" % (len(raw) // 16, best))
    print("done")


if __name__ == "__main__":
    main()
