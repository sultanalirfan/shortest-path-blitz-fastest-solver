# SalsaPath v3 - exact SSSP, fastest branch per graph shape.
# Reads /input/<id>.in (or $MAKEFUN_INPUT_DIR), writes /output/<id>.out.
# Stdlib only, no network, writes only to the output directory.
#
# Method, shaped by the dev leaders (cpu_us board, 12 Dec 2026) and the
# published hidden-test shapes:
# - Parse with the C scanner behind json (_json.make_scanner) after one
#   bytes.translate turning space/LF into commas: ~1.6x faster than
#   map(int, split()) on the practice case, exact big ints, and importing
#   _json costs ~0.3 ms where importing json costs ~7 ms.
# - One Dijkstra per distinct source (never per query), early stop when
#   that source's last target settles; repeated pairs are free because
#   queries are grouped by source first.
# - Heap keys are single packed ints (dist << 15 | node; N <= 25000 <
#   2**15): no tuple allocation, int compares in the C heap.
# - Sink-skip: a settled-out-degree-0 node that is not a target is never
#   pushed. Hub heapify: a node with >256 out-edges bulk-extends the
#   heap and heapifies in C instead of hundreds of heappush calls.
# - Dial buckets when every weight is small (<= 64: the many-ties test
#   uses 0..2 plus shortcuts to 64), where bucket appends beat heap ops.
# - Many-source stamp arrays when there are >32 sources (the 291-source
#   and 458-source tests): no fresh [INF]*N list per source.
# - Reverse direction when distinct targets are fewer than distinct
#   sources: run the same Dijkstra on reversed edges grouped by target.
# - os.write + os._exit(0): no interpreter teardown over big structures.
import os
from heapq import heappush, heappop, heapify

_INF = 1 << 62
_TAB = bytes.maketrans(b" \n", b",,")


class _Ctx:
    object_hook = None
    object_pairs_hook = None
    parse_float = float
    parse_int = int
    parse_constant = float
    strict = True
    memo = {}


def _parse(data):
    # Input format is fixed: decimal ints, one space or LF between them,
    # LF after the last. Translate separators to commas, wrap in [ ],
    # let the C JSON scanner build the int list.
    from _json import make_scanner

    # strip() only trims the ends: the trailing separator comma when
    # the final LF is present, nothing when it is absent (the brief
    # promises a final LF, but deleting the last byte unconditionally
    # would silently truncate the last number without one).
    text = data.translate(_TAB).strip(b",\t\r").decode()
    try:
        return make_scanner(_Ctx())("[" + text + "]", 0)[0]
    except (ValueError, StopIteration):
        return list(map(int, data.split()))


def _dijkstra(adj, src, targets, dist, stamp, mark):
    # targets: set of nodes to settle. dist/stamp: shared arrays; a node
    # is reached in this run iff stamp[v] == mark, with value dist[v].
    # Returns nothing; caller reads dist[t] for stamp[t] == mark.
    rem = len(targets)
    dist[src] = 0
    stamp[src] = mark
    heap = [src]
    push = heappush
    pop = heappop
    while heap:
        key = pop(heap)
        u = key & 32767
        d = key >> 15
        if d != dist[u]:
            continue
        if u in targets:
            rem -= 1
            if not rem:
                return
        au = adj[u]
        if len(au) > 256:
            keys = []
            add = keys.append
            for v, w in au:
                nd = d + w
                if stamp[v] != mark or nd < dist[v]:
                    dist[v] = nd
                    stamp[v] = mark
                    if adj[v] or v in targets:
                        add((nd << 15) | v)
            # Heapify only when the new keys are a large share of the
            # heap; a hub with few improvements must not rebuild a
            # large frontier.
            if len(heap) < 4 * len(keys):
                heap += keys
                heapify(heap)
            else:
                for k in keys:
                    push(heap, k)
        else:
            for v, w in au:
                nd = d + w
                if stamp[v] != mark or nd < dist[v]:
                    dist[v] = nd
                    stamp[v] = mark
                    if adj[v] or v in targets:
                        push(heap, (nd << 15) | v)


def _dijkstra_fresh(adj, src, targets, n):
    # Few-source variant: a fresh [INF]*n dist list (C-speed alloc) beats
    # stamp checks on every relaxation when sources are few.
    rem = len(targets)
    dist = [_INF] * n
    dist[src] = 0
    heap = [src]
    push = heappush
    pop = heappop
    while heap:
        key = pop(heap)
        u = key & 32767
        d = key >> 15
        if d != dist[u]:
            continue
        if u in targets:
            rem -= 1
            if not rem:
                break
        au = adj[u]
        if len(au) > 256:
            keys = []
            add = keys.append
            for v, w in au:
                nd = d + w
                if nd < dist[v]:
                    dist[v] = nd
                    if adj[v] or v in targets:
                        add((nd << 15) | v)
            # Heapify only when the new keys are a large share of the
            # heap; a hub with few improvements must not rebuild a
            # large frontier.
            if len(heap) < 4 * len(keys):
                heap += keys
                heapify(heap)
            else:
                for k in keys:
                    push(heap, k)
        else:
            for v, w in au:
                nd = d + w
                if nd < dist[v]:
                    dist[v] = nd
                    if adj[v] or v in targets:
                        push(heap, (nd << 15) | v)
    return dist


def _dial(adj, src, targets, n):
    # Dial's algorithm for small integer weights: buckets keyed by exact
    # distance in a dict, a small heap holding only the bucket distances
    # present. Pushes are list appends; the heap sees one entry per
    # distinct distance, not per node. Zero-weight edges land in the
    # current bucket and drain in the same round (appended directly
    # to the active bucket list); stale copies (a node
    # re-improved to a smaller distance) are skipped by the dist check.
    # The bucket-distance heap also avoids scanning empty distances,
    # which a circular array would do on sparse distance sets.
    rem = len(targets)
    dist = [_INF] * n
    dist[src] = 0
    buckets = {0: [src]}
    bheap = [0]
    push = heappush
    pop = heappop
    while bheap:
        cur = pop(bheap)
        bucket = buckets.pop(cur, None)
        if bucket is None:
            continue
        i = 0
        while i < len(bucket):
            u = bucket[i]
            i += 1
            if dist[u] != cur:
                continue
            if u in targets:
                rem -= 1
                if not rem:
                    return dist
            for v, w in adj[u]:
                nd = cur + w
                if nd < dist[v]:
                    dist[v] = nd
                    if adj[v] or v in targets:
                        if nd == cur:
                            bucket.append(v)
                        else:
                            b = buckets.get(nd)
                            if b is None:
                                buckets[nd] = [v]
                                push(bheap, nd)
                            else:
                                b.append(v)
    return dist

def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    name = os.listdir(in_dir)[0]
    with open(os.path.join(in_dir, name), "rb") as f:
        data = f.read()
    if len(data) < 4096:
        nums = list(map(int, data.split()))
    else:
        nums = _parse(data)
    del data
    n, m, q = nums[0], nums[1], nums[2]
    edges = nums[3:3 + 3 * m]
    queries = nums[3 + 3 * m:3 + 3 * m + 2 * q]
    del nums

    # Group query indices by source: one search per distinct source.
    groups = {}
    for i, (s, t) in enumerate(zip(queries[0::2], queries[1::2])):
        g = groups.get(s)
        if g is None:
            groups[s] = [(t, i)]
        else:
            g.append((t, i))

    # Direction: search from the smaller side, but only on a 16x
    # asymmetry - a mild target/source imbalance does not prove the
    # reverse searches reach less of the graph. Only worth counting
    # distinct targets when sources are already many.
    reverse = False
    if len(groups) > 64:
        if 16 * len(set(queries[1::2])) < len(groups):
            reverse = True
            groups = {}
            for i, (s, t) in enumerate(zip(queries[0::2], queries[1::2])):
                g = groups.get(t)
                if g is None:
                    groups[t] = [(s, i)]
                else:
                    g.append((s, i))
    del queries

    adj = [[] for _ in range(n)]
    weights = edges[2::3]
    if reverse:
        for u, v, w in zip(edges[0::3], edges[1::3], weights):
            adj[v].append((u, w))
    else:
        for u, v, w in zip(edges[0::3], edges[1::3], weights):
            adj[u].append((v, w))
    # Max weight decides the Dial branch; a C max() over the strided
    # slice beats tracking it inside the Python build loop.
    cmax = max(weights) if m > 4096 else 65
    del edges, weights

    ans = [-1] * q
    # Dial allocates a fresh dist list per source, so it is only
    # for few-source cases; many-source small-weight graphs take the
    # stamp branch below.
    use_dial = cmax <= 64 and len(groups) <= 32
    many = len(groups) > 32 and not use_dial
    dist = [_INF] * n
    stamp = [0] * n
    mark = 0
    for src, qs in groups.items():
        targets = set()
        for t, _i in qs:
            targets.add(t)
        if use_dial:
            dist = _dial(adj, src, targets, n)
        elif many:
            mark += 1
            _dijkstra(adj, src, targets, dist, stamp, mark)
        else:
            dist = _dijkstra_fresh(adj, src, targets, n)
        if len(qs) >= 4 * len(targets):
            # Repeated pairs: format each distinct answer once and
            # share the string (str() of a str is the str itself).
            if many:
                values = {t: str(dist[t]) if stamp[t] == mark else "-1"
                          for t in targets}
            else:
                values = {t: str(dist[t]) if dist[t] < _INF else "-1"
                          for t in targets}
            for t, i in qs:
                ans[i] = values[t]
        elif many:
            for t, i in qs:
                if stamp[t] == mark:
                    ans[i] = dist[t]
        else:
            for t, i in qs:
                d = dist[t]
                if d < _INF:
                    ans[i] = d
    stem = name[:-3] if name.endswith(".in") else name
    out = ("\n".join(map(str, ans)) + ("\n" if q else "")).encode()
    fd = os.open(os.path.join(out_dir, stem + ".out"),
                 os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    view = memoryview(out)
    while view:
        view = view[os.write(fd, view):]
    os.close(fd)
    os._exit(0)


if __name__ == "__main__":
    main()
