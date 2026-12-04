"""Make logo/montran-logo-color.svg, a vector Montran logo, from the PNG on montran.com.

    python3 logo/trace_montran.py

Montran publishes its logo only as PNG. The largest copy on montran.com is the
white footer logo, 475 x 66 px, kept here as montran-logo-footer.png; its alpha
is the ink. The SVG this writes is what blender/montran_sigla.py extrudes and
what client/logos/4-montran.svg is made from.

- The mark is nothing but straight bars, so it is not traced: it is redrawn from
  the rectangles below, read off the PNG to a tenth of a pixel, and the union of
  each line's rectangles becomes one outline.
- The lettering is traced: the alpha is upsampled 8x, blurred by a third of a
  pixel to take out the pixel steps, outlined where it crosses one half, and
  thinned out to the points that matter.

Colours are the ones in the colour logo on montran.com (main-logo@2x-1.png).
Needs numpy, Pillow and contourpy (all three come with matplotlib).
"""
import math
from pathlib import Path

import numpy as np
from contourpy import contour_generator
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
PNG = HERE / "montran-logo-footer.png"
SVG = HERE / "montran-logo-color.svg"

GREY = "#6D6D6C"    # the mark
TEAL = "#009681"    # MONTRAN
TEXT_LEFT = 135     # PNG x from which everything is lettering

# The mark: two lines that step up and down like traces on a circuit board,
# each with two small ticks standing on its lower runs. PNG pixels, y down.
MARK = {
    "line_1": [   # left run, up, across the top, all the way down, back left
        (0.0, 29.95, 66.0, 34.3), (0.0, 26.0, 1.55, 30.0), (31.7, 26.1, 33.0, 30.0),
        (64.0, 2.5, 66.0, 34.3), (64.0, 2.5, 97.9, 6.9), (96.0, 2.5, 97.9, 65.9),
        (32.5, 61.5, 97.9, 65.9), (32.5, 57.7, 34.0, 61.6), (64.0, 57.9, 66.0, 61.6),
    ],
    "line_2": [   # middle run, up, across, down, and a short foot to the right
        (16.5, 45.5, 81.55, 49.9), (16.5, 41.8, 18.0, 45.6), (49.7, 41.5, 51.3, 45.6),
        (79.7, 18.1, 81.55, 49.9), (79.7, 18.1, 113.9, 22.5), (112.0, 18.1, 113.9, 50.3),
        (112.0, 45.9, 121.3, 50.3),
    ],
}


def douglas_peucker(pts, tol):
    """Fewest points that stay within tol of the polyline (endpoints kept)."""
    if len(pts) < 3:
        return pts
    a, b = pts[0], pts[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    norm = math.hypot(dx, dy) or 1e-12
    far, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * (pts[i][0] - a[0]) - dx * (pts[i][1] - a[1])) / norm
        if d > far:
            far, idx = d, i
    if far <= tol:
        return [a, b]
    return douglas_peucker(pts[:idx + 1], tol)[:-1] + douglas_peucker(pts[idx:], tol)


def simplify_ring(ring, tol):
    """Douglas-Peucker on a closed ring, split at its two most distant points."""
    ring = [tuple(p) for p in ring]
    if ring[0] == ring[-1]:
        ring = ring[:-1]
    i = 0
    j = max(range(len(ring)), key=lambda k: math.dist(ring[0], ring[k]))
    a = douglas_peucker(ring[i:j + 1], tol)
    b = douglas_peucker(ring[j:] + ring[:1], tol)
    return a[:-1] + b[:-1]


def outlines(alpha, scale, offset_x, tol):
    """Closed outlines where `alpha` crosses 0.5, in PNG pixels."""
    rings = contour_generator(z=alpha).lines(0.5)
    out = []
    for r in rings:
        if len(r) < 4:
            continue
        # array index i is the centre of upsampled pixel i: (i + 0.5) / scale in PNG pixels
        pts = [((x + 0.5) / scale + offset_x, (y + 0.5) / scale) for x, y in r]
        ring = simplify_ring(smooth_ring(pts[:-1] if pts[0] == pts[-1] else pts), tol)
        if len(ring) >= 3 and abs(area(ring)) > 0.5:
            out.append(ring)
    return out


def smooth_ring(pts, iterations=60, reach=6, corner=55):
    """Even out the pixel steps along a dense outline, leaving its corners where they are.

    Taubin smoothing (a shrink step, then a grow step) so the letters keep their
    weight. A point is a corner, and stays put, where the outline turns more than
    `corner` degrees between the points `reach` before and after it.
    """
    p = np.array(pts, dtype=float)
    n = len(p)
    if n < 2 * reach + 3:
        return pts
    a, b = p - np.roll(p, reach, 0), np.roll(p, -reach, 0) - p
    cos = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-12)
    pinned = np.degrees(np.arccos(np.clip(cos, -1, 1))) > corner
    # keep a corner's neighbours too, so the corner is not pulled round by them
    for k in range(1, reach):
        pinned |= np.roll(pinned, k) | np.roll(pinned, -k)
    for _ in range(iterations):
        for f in (0.5, -0.53):
            lap = (np.roll(p, 1, 0) + np.roll(p, -1, 0)) / 2 - p
            p[~pinned] += f * lap[~pinned]
    return [tuple(q) for q in p]


def area(ring):
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))


def mark_outlines(rects, scale=20):
    """The union of a line's rectangles as outline(s): drawn into a fine grid and outlined."""
    x1 = max(r[2] for r in rects)
    y1 = max(r[3] for r in rects)
    w, h = int(math.ceil(x1 * scale)) + 4, int(math.ceil(y1 * scale)) + 4
    grid = np.zeros((h, w))
    for rx0, ry0, rx1, ry1 in rects:
        grid[round(ry0 * scale) + 2:round(ry1 * scale) + 2, round(rx0 * scale) + 2:round(rx1 * scale) + 2] = 1.0
    rings = contour_generator(z=grid).lines(0.5)
    out = []
    for r in rings:
        # marching squares cuts each corner by half a grid step; snap back to the grid lines
        pts = [((x - 2 + 0.5) / scale, (y - 2 + 0.5) / scale) for x, y in r]
        ring = simplify_ring(pts, 0.6 / scale)
        ring = [(round(x * 10) / 10, round(y * 10) / 10) for x, y in ring]
        clean = []
        for p in ring:          # rounding can leave repeats and points on a straight run
            if clean and p == clean[-1]:
                continue
            clean.append(p)
        clean = [p for k, p in enumerate(clean)
                 if not (clean[k - 1][0] == p[0] == clean[(k + 1) % len(clean)][0]
                         or clean[k - 1][1] == p[1] == clean[(k + 1) % len(clean)][1])]
        clean = square_corners(clean)
        out.append(clean)
    return out


def square_corners(ring):
    """Replace each tiny 45-degree corner cut by the right-angled corner it stands for."""
    out = []
    n = len(ring)
    for k in range(n):
        a, b = ring[k], ring[(k + 1) % n]
        if a[0] != b[0] and a[1] != b[1]:          # a diagonal: insert the corner
            prev = ring[k - 1]
            corner = (a[0], b[1]) if prev[0] != a[0] else (b[0], a[1])
            out.extend([a, corner])
        else:
            out.append(a)
    # drop the cut ends themselves, now that the corners are in
    final = []
    for k, p in enumerate(out):
        q, r = out[k - 1], out[(k + 1) % len(out)]
        if (q[0] == p[0] == r[0]) or (q[1] == p[1] == r[1]):
            continue
        final.append(p)
    return final


def path_d(rings):
    return " ".join("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in ring) + " Z" for ring in rings)


def main():
    rgba = np.asarray(Image.open(PNG).convert("RGBA"))
    alpha_img = Image.fromarray(rgba[:, :, 3])
    h = rgba.shape[0]

    scale = 8
    text = alpha_img.crop((TEXT_LEFT, 0, alpha_img.width, h))
    # a blur of about a third of a pixel takes out the pixel steps, not the shapes
    big = text.resize((text.width * scale, text.height * scale), Image.BICUBIC).filter(ImageFilter.GaussianBlur(3))
    a = np.asarray(big, dtype=float) / 255.0
    a = np.pad(a, 1)                                  # closes outlines that touch the edge
    letters = outlines(a, scale, TEXT_LEFT - 1 / scale, tol=0.04)

    mark = [ring for rects in MARK.values() for ring in mark_outlines(rects)]

    boxes = [(min(x for x, _ in r), min(y for _, y in r), max(x for x, _ in r), max(y for _, y in r))
             for r in letters + mark]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    pad = 1.0
    shift = lambda rings: [[(x - x0 + pad, y - y0 + pad) for x, y in r] for r in rings]
    w, hh = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad

    SVG.write_text(
        f'<svg width="{w:.0f}" height="{hh:.0f}" viewBox="0 0 {w:.2f} {hh:.2f}" fill="none" '
        f'xmlns="http://www.w3.org/2000/svg">\n'
        f'<!-- Montran logo, vector. Made by logo/trace_montran.py from montran-logo-footer.png:\n'
        f'     the mark redrawn from its rectangles, the lettering traced. -->\n'
        f'<path fill-rule="evenodd" d="{path_d(shift(mark))}" fill="{GREY}"/>\n'
        f'<path fill-rule="evenodd" d="{path_d(shift(letters))}" fill="{TEAL}"/>\n'
        f'</svg>\n', encoding="utf-8")
    print(f"{SVG.name}: {w:.1f} x {hh:.1f}, mark {len(mark)} outlines "
          f"({sum(map(len, mark))} points), letters {len(letters)} outlines ({sum(map(len, letters))} points)")


if __name__ == "__main__":
    main()
