"""时空联合指派（STOA）。在重叠局部窗口中用线性指派求解多像素置换。

先逐帧匹配，再交替优化单帧和整段轨迹。段内每条轨迹的几何形状保持
不变，重分配源像素只影响两端运动代价，颜色项可精确压缩成沿路径的
目标颜色均值。按四次距离限制突跳，线性距离抑制小幅抖动。错位扫描
允许像素跨窗口流动。以低通残差修正局部色偏。每步保留可行排列，局部最优不保证全局最优。
"""
import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist


def _windows(grid, side, offset):
    height, width = grid.shape
    if grid.size <= 256:
        return [grid.ravel()]
    return [grid[max(0, y):y+side, max(0, x):x+side].ravel()
            for y in range(-offset[0], height, side)
            for x in range(-offset[1], width, side)]


def solve(source, targets, config):
    options = config if isinstance(config, dict) else vars(config)
    weight = float(options.get("motion_weight", 0.1))
    sweeps = int(options.get("sweeps", 8))
    loop = options.get("close_loop", False)
    if not np.isfinite(weight) or weight < 0 or sweeps < 0:
        raise ValueError("移动权重和优化轮数须为非负数")
    frames, height, width = targets.shape[:3]
    count = height * width
    home = np.arange(count)
    grid = home.reshape(height, width)
    xy = np.column_stack(np.divmod(home, width)).astype(float)
    colors = source.reshape(count, 3).astype(float)
    goals = targets.reshape(frames, count, 3).astype(float)
    paths = np.tile(home, (frames, 1))
    quartic = options.get("proximity", 13)**2 / 255
    linear = 220
    structure = 0.75
    scale = weight / 0.1

    def optimize(start, end, windows, forward=False):
        # Columns represent source identities. Rows are the paths they may take.
        left = home if start == 0 else paths[start-1]
        right = None if forward or end == frames else paths[end]
        if loop and start > 0 and end == frames:
            right = paths[0]
        anchor = np.argsort(paths[start])
        length = end - start
        mean_color = sum(goals[t, paths[t]] for t in range(start, end)) / length
        if structure and not forward:
            # Remove slowly varying color bias to preserve local contrast.
            residual = np.empty((height, width, 3))
            for t in range(start, end):
                residual.reshape(-1, 3)[paths[t]] = colors - goals[t, paths[t]]
                smooth = gaussian_filter(residual, (2, 2, 0))
                mean_color += (structure / length) * smooth.reshape(count, 3)[paths[t]]
        boundaries = [(start, left)]
        if right is not None:
            boundaries.append((end-1, right))
        if loop and not forward and start == 0 and end < frames:
            boundaries.append((start, paths[-1]))
        for window in windows:
            ids = anchor[window]
            cost = cdist(mean_color[ids], colors[ids], "sqeuclidean") * length
            for t, neighbor in boundaries:
                dist = cdist(xy[paths[t, ids]], xy[neighbor[ids]])
                factor = 0.04 if forward and frames > 1 else 1
                if t == 0 and neighbor is home and forward and frames > 1:
                    factor = 0.001
                distance_penalty = linear * (0.3 if forward and t == 0 else 1)
                cost += scale * (quartic * factor * np.square(np.square(dist)) + distance_penalty * dist)
            rows, cols = linear_sum_assignment(cost)
            if cost[rows, cols].sum() + 1e-7 < cost.trace():
                paths[start:end, ids[cols]] = paths[start:end, ids]

    first = _windows(grid, 14, (0, 0))
    second = _windows(grid, 14, (7, 7))
    for t in range(frames):
        if t:
            paths[t] = paths[t-1]
        if t == 0 and frames > 1 and count > 256:
            stride = max(2, int(np.ceil(np.sqrt(count / 256))))
            dispersed = [grid[i::stride, j::stride].ravel()
                         for i in range(min(height, stride)) for j in range(min(width, stride))]
            optimize(t, t+1, dispersed, True)
        optimize(t, t+1, first, True)
        if count > 256:
            optimize(t, t+1, second, True)

    for step in range(sweeps):
        side = 10 if step % 2 == 0 else 12
        windows = _windows(grid, side, ((step*3+2) % side, (step*5+6) % side))
        span = min(frames, (1, 3, 1, 6, 1, 2, 4, 1)[step % 8])
        starts = list(range(0, frames, span))
        if step % 2 == 0:
            starts.reverse()
        for start in starts:
            optimize(start, min(frames, start+span), windows)
    return np.argsort(paths, axis=1)

