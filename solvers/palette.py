"""Palette：按颜色多重集匹配，无法对齐时用局部结构与运动代价分块指派。

每帧输出目标位置对应的源像素编号。统一色偏只用于查找，不修改源像素。
同色组按欧氏距离分配，超过 2048 个待配对位置时按空间切分以限制内存。
有色偏且移动项占主导时，最多四轮逆向调整，在 SSIM 损失不超过 0.06、
颜色平方误差增幅不超过 5% 的候选中选择参考代价更低的结果。
一般情况先做结构感知分配，再交替使用随机分组和局部块调整整条轨迹。
只接受 SSIM 提高、颜色误差不增加且首帧位移与合计代价增幅受限的解。

工作台字典与 Benchmark Config 均读取 seed（默认 12345）及 proximity
（默认 13）。固定使用开环与内部迭代次数，不读取 motion_weight、sweeps
和 close_loop。SSIM 计算沿用本组 Nailify Benchmark 的有效窗口定义。
"""
import numpy as np
from scipy.ndimage import uniform_filter
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist


def validate_input(source, targets):
    if (source.ndim != 3 or source.shape[-1] != 3 or min(source.shape[:2]) == 0
            or targets.ndim != 4 or targets.shape[0] == 0
            or targets.shape[1:] != source.shape or source.dtype != np.uint8
            or targets.dtype != np.uint8):
        raise ValueError("expected nonempty uint8 RGB arrays of shape (H,W,3) and (T,H,W,3)")


def ssim_rgb(output, target):
    """Channel-wise SSIM using valid windows and population moments."""
    a, b = output.astype(np.float64), target.astype(np.float64)
    window = min(7, *a.shape[:2])
    if window % 2 == 0:
        window -= 1
    half = window // 2
    interior = slice(half, -half if half else None)

    def mean(values):
        return uniform_filter(values, size=(window, window, 1))[interior, interior]

    ma, mb = mean(a), mean(b)
    va, vb = mean(a * a) - ma * ma, mean(b * b) - mb * mb
    cov = mean(a * b) - ma * mb
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    return float(np.mean(((2 * ma * mb + c1) * (2 * cov + c2))
                         / ((ma * ma + mb * mb + c1) * (va + vb + c2))))


def coefficients(x, y, rgb):
    """Per-site coefficients for assigning normalized RGB z: linear*z + quad*z².

    Expand negative local SSIM to first order in the moments of x, x² and xy,
    with y fixed. Reflected box averaging spreads each window's coefficients
    back to the contributing sites. The squared RGB term is exact.
    """
    def box(z):
        return uniform_filter(z, (7, 7, 1), mode="reflect")

    mx, my = box(x), box(y)
    lv = mx*mx + my*my + 0.01**2
    lum = (2*mx*my + 0.01**2)/lv
    den = box(x*x + y*y) - mx*mx - my*my + 0.03**2
    cs = (2*(box(x*y) - mx*my) + 0.03**2)/den
    weight = lum/den
    linear = -2*(y*box(weight) + box(weight*(mx*cs-my) + cs*(my-mx*lum)/lv))
    quad = box(weight*cs)
    return (linear - 2*rgb*y).reshape(-1, 3)/3, (quad+rgb).reshape(-1, 3)/3


def partitions(h, w, side):
    """Four nonwrapping tilings. Each covers the full grid exactly once."""
    grid = np.arange(h*w).reshape(h, w)
    half = side//2
    return [[grid[max(0, i):i+side, max(0, j):j+side].ravel()
             for i in range(-dy, h, side) for j in range(-dx, w, side)]
            for dy, dx in ((0, 0), (half, half), (0, half), (half, 0))]


def penalty(sites, origins, scale, first=False, relabel=False):
    d2 = cdist(sites, origins, "sqeuclidean")
    linear = .04*.12 if first else .04
    quartic = 8e-6 if relabel else (2e-6 if first else 1e-5)
    return (linear*scale)*np.sqrt(d2) + (quartic*scale**2)*d2**2


def relabel_paths(rows, targets, colors, coords, tiles, scale):
    """Apply one common source-ID permutation without changing the paths."""
    h, w = targets.shape[1:3]
    squares = colors**2
    for blocks in tiles:
        linear = np.zeros_like(colors)
        quad = np.zeros_like(colors)
        for row, target in zip(rows, targets):
            a, b = coefficients(colors[row].reshape(h, w, 3), target, 28.)
            linear[row] += a/len(rows)
            quad[row] += b/len(rows)
        mapping = np.arange(len(colors))
        for block in blocks:
            tracks = rows[0, block]
            cost = linear[tracks] @ colors[tracks].T + quad[tracks] @ squares[tracks].T
            cost += penalty(coords[block], coords[tracks], scale, first=True, relabel=True)
            mapping[tracks] = tracks[linear_sum_assignment(cost)[1]]
        rows = mapping[rows]
    return rows


def optimize(source, targets):
    validate_input(source, targets)
    h, w = source.shape[:2]
    # Strengthen motion regularization on coarse grids, capped at the 32² setting.
    scale = np.clip(64/np.sqrt(h*w), 1., 2.)
    ids = np.arange(h*w)
    coords = np.column_stack(np.divmod(ids, w)).astype(float)
    colors = source.reshape(-1, 3).astype(float)/255
    squares = colors**2
    targets = targets.astype(float)/255
    tiles = partitions(h, w, 12)
    large = partitions(h, w, 16)
    rows = np.empty((len(targets), len(ids)), dtype=int)
    pos = np.empty_like(rows)
    anchor = -2*(10.*targets.mean(axis=0)).reshape(-1, 3)/3

    def update(t, blocks, *, start=False, reverse=False):
        row = rows[t]
        prev = pos[t-1] if t else ids
        if not start:
            x = colors[row].reshape(h, w, 3)
            linear, quad = coefficients(x, targets[t], 16.)
        for sites in blocks:
            pixels = row[sites]
            if start:
                cost = anchor[sites] @ colors[pixels].T
            else:
                cost = linear[sites] @ colors[pixels].T + quad[sites] @ squares[pixels].T
            cost += penalty(coords[sites], coords[prev[pixels]], scale, first=(t == 0))
            if reverse and t+1 < len(rows):
                cost += penalty(coords[sites], coords[pos[t+1, pixels]], scale)
            row[sites] = pixels[linear_sum_assignment(cost)[1]]
        pos[t, row] = ids

    # Match the mean target first so later frames can share the layout.
    rows[0] = ids
    for k in range(6):
        update(0, large[k % 4], start=True)
    for t in range(len(rows)):
        if t:
            rows[t] = rows[t-1]
        for j in range(3):
            update(t, tiles[(t+j) % 4])
    for sweep in range(2):
        for t in reversed(range(len(rows))):
            update(t, tiles[(t+3+sweep) % 4], reverse=True)
    return relabel_paths(rows, targets, colors, coords, large, scale)


# Limit each dense assignment cost matrix to 32 MiB.
MAX_GROUP = 2048


def color_keys(image):
    """Pack the three uint8 channels injectively, including repeated colors."""
    rgb = image.reshape(-1, 3).astype(np.uint32)
    return (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]


def assign_group(coords, origins, destinations, links):
    """Map destination cells to previous cells. Large splits preserve RGB only."""
    if len(origins) > MAX_GROUP:
        # Balanced spatial cuts bound memory even for very large flat regions.
        axis = np.ptp(coords[origins], axis=0).argmax()
        left = origins[np.argsort(coords[origins, axis], kind="stable")]
        right = destinations[np.argsort(coords[destinations, axis], kind="stable")]
        mid = len(origins)//2
        assign_group(coords, left[:mid], right[:mid], links)
        assign_group(coords, left[mid:], right[mid:], links)
        return
    costs = cdist(coords[destinations], coords[origins], "euclidean")
    _, cols = linear_sum_assignment(costs)
    links[destinations] = origins[cols]


def exact_links(before, after, coords):
    """Return local links for two frames known to have equal color multisets."""
    links = np.arange(len(before))
    # The triangle inequality permits fixing all equal-color overlaps at zero.
    changed = np.flatnonzero(before != after)
    if not len(changed):
        return links
    origins = changed[np.argsort(before[changed], kind="stable")]
    dest = changed[np.argsort(after[changed], kind="stable")]
    links[dest] = origins  # singleton groups have forced matches
    keys = before[origins]
    cuts = np.r_[0, np.flatnonzero(keys[1:] != keys[:-1])+1, len(keys)]
    for k in np.flatnonzero(np.diff(cuts) > 1):
        section = slice(cuts[k], cuts[k+1])
        assign_group(coords, origins[section], dest[section], links)
    return links


def exact_assignment(source, targets):
    """Compose links between frames already verified to have the same palette."""
    before = color_keys(source)
    previous = np.arange(len(before))
    coords = np.column_stack(np.divmod(previous, source.shape[1])).astype(float)
    rows = []
    for frame in targets:
        after = color_keys(frame)
        previous = previous[exact_links(before, after, coords)]
        rows.append(previous)
        before = after
    return np.stack(rows)


def align(source, targets):
    """Return matching colors for lookup only, or None if any multiset differs."""
    keys = np.sort(color_keys(source))
    low = source.min(axis=(0, 1)).astype(np.int16)
    aligned = np.empty_like(targets)
    for i, frame in enumerate(targets):
        shift = frame.min(axis=(0, 1)) - low
        adjusted = frame.astype(np.int16) - shift
        if adjusted.max() > 255 or adjusted.min() < 0:
            return None
        aligned[i] = adjusted
        if not np.array_equal(np.sort(color_keys(aligned[i])), keys):
            return None
    return aligned


def groups(rng, size):
    return np.array_split(rng.permutation(size), (size + 255) // 256)


def quality(source, targets, rows):
    output = source.reshape(-1, 3)[rows].reshape(targets.shape)
    error = np.sum((output.astype(float) - targets)**2)
    score = np.mean([ssim_rgb(x, y) for x, y in zip(output, targets)])
    return error, score


def travel(coords, rows):
    """Total fourth power of travel including the source-to-first step."""
    positions = np.argsort(rows, axis=1)
    delta = np.diff(coords[positions], axis=0, prepend=coords[None])
    return np.sum(np.sum(delta**2, axis=2)**2)


def shorten(source, targets, initial, coords, proximity, rng):
    """Relax a translated match only if long jumps dominate the RGB term."""
    error, score = quality(source, targets, initial)
    motion = proximity**2 * travel(coords, initial)
    if motion <= 255 * error:
        return initial

    colors = source.reshape(-1, 3) / 255
    rows = initial.copy()
    pos = np.argsort(rows, axis=1)
    ids = np.arange(len(coords))
    best, limit = initial, motion + 255 * error
    for _ in range(4):
        for t in reversed(range(len(rows))):
            x = colors[rows[t]].reshape(source.shape)
            linear, quad = coefficients(x, targets[t]/255, 16.)
            for sites in groups(rng, len(ids)):
                pixels = rows[t, sites]
                cost = linear[sites] @ colors[pixels].T + quad[sites] @ (colors[pixels]**2).T
                neighbors = [pos[t-1, pixels] if t else pixels]
                if t+1 < len(rows):
                    neighbors.append(pos[t+1, pixels])
                for neighbor in neighbors:
                    d = cdist(coords[sites], coords[neighbor])
                    cost += .015*d + 4e-6*d**4
                rows[t, sites] = pixels[linear_sum_assignment(cost)[1]]
            pos[t, rows[t]] = ids
        new_error, new_score = quality(source, targets, rows)
        cost = 255 * new_error + proximity**2 * travel(coords, rows)
        if cost < limit and new_score >= score - .06 and new_error <= 1.05 * error:
            best, limit = rows.copy(), cost
    return best


def refine(source, targets, initial, coords, proximity, rng):
    """Alternate global samples and spatial tiles, keeping every path intact."""
    h, w = source.shape[:2]
    colors = source.reshape(-1, 3) / 255
    squares = colors**2
    goals = targets / 255
    tiles = partitions(h, w, 16)
    # The interframe travel term cancels under a common ID permutation.
    def metrics(rows):
        error, score = quality(source, targets, rows)
        d2 = np.sum((coords - coords[rows[0]])**2, axis=1)
        return error, score, np.sqrt(d2).sum(), 255*error + proximity**2 * (d2**2).sum()

    best = rows = initial
    error, score, entry, cost = metrics(initial)
    for i in range(4):
        linear = np.zeros_like(colors)
        quad = np.zeros_like(colors)
        for row, goal in zip(rows, goals):
            a, b = coefficients(colors[row].reshape(source.shape), goal, 16.)
            linear[row] += a / len(rows)
            quad[row] += b / len(rows)
        blocks = tiles[i//2] if i % 2 else groups(rng, len(colors))
        mapping = np.arange(len(colors))
        for block in blocks:
            ids = rows[0, block]
            matrix = linear[ids] @ colors[ids].T + quad[ids] @ squares[ids].T
            d2 = cdist(coords[block], coords[ids], "sqeuclidean")
            matrix += .5*d2/(h*h+w*w) + (16e-6/len(rows))*d2**2
            mapping[ids] = ids[linear_sum_assignment(matrix)[1]]
        rows = mapping[rows]
        mse, ssim, move, subtotal = metrics(rows)
        if ssim > score and mse <= error and move <= 1.25*entry and subtotal <= 1.03*cost:
            best, score = rows, ssim
    return best


def solve(source, targets, config):
    validate_input(source, targets)
    aligned = align(source, targets)
    ids = np.arange(source.shape[0] * source.shape[1])
    coords = np.column_stack(np.divmod(ids, source.shape[1])).astype(float)
    if isinstance(config, dict):
        seed = config.get("seed", 12345)
        proximity = config.get("proximity", 13)
    else:
        seed = getattr(config, "seed", 12345)
        proximity = getattr(config, "proximity", 13)
    rng = np.random.default_rng(seed)
    if aligned is not None:
        rows = exact_assignment(source, aligned)
        if np.array_equal(aligned, targets):
            return rows
        return shorten(source, targets, rows, coords, proximity, rng)
    rows = optimize(source, targets)
    return refine(source, targets, rows, coords, proximity, rng)
