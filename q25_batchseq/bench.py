
import time

import cases
import core


def main():
    for case in ("single", "retry", "dup", "uniform", "numeric", "tail"):
        blocks = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.merge(blocks)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s blocks=%d shards=%d n=%d skip=%r ms=%.3f sum=%.17g sq=%.17g"
              % (case, len(blocks), got["shards"], got["n"], st["skip"], dt,
                 got["sum"], got["sumsq"]))
    blocks = cases.stream("bulk", 12)
    best = 0.0
    n = 0
    for _ in range(3):
        t0 = time.perf_counter()
        got = core.merge(blocks)
        dt = time.perf_counter() - t0
        n = got["n"]
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk blocks=%d samples=%d samples_per_s=%.0f" % (len(blocks), n, best))
    print("done")


if __name__ == "__main__":
    main()
