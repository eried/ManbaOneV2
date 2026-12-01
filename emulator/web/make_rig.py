"""Make rig.json for a controller model (.glb): where the screen, the buttons and the LEDs are on it.

    python emulator/web/make_rig.py model.glb > emulator/web/rig.json

The model in mind is one mesh (as image-to-3D tools make): face up (+y), grips toward the player
(+z), shoulder buttons at the far edge (-z). Points are found by shooting rays at the surface from
rough positions read off renders, so they sit on it; the 3D view has an edit mode to move them.
Needs numpy (development only).
"""

import json
import struct
import sys

import numpy as np


def load(path):
    b = open(path, "rb").read()
    off, chunks = 12, []
    while off < len(b):
        n, _ = struct.unpack_from("<I4s", b, off)
        chunks.append(b[off + 8:off + 8 + n])
        off += 8 + n
    gj, binc = json.loads(chunks[0]), chunks[1]

    def acc(i):
        a = gj["accessors"][i]
        bv = gj["bufferViews"][a["bufferView"]]
        dt = {5126: np.float32, 5125: np.uint32, 5123: np.uint16}[a["componentType"]]
        k = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[a["type"]]
        return np.frombuffer(binc, dt, a["count"] * k, bv.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, k)
    pr = gj["meshes"][0]["primitives"][0]
    return acc(pr["attributes"]["POSITION"]).astype(float), acc(pr["indices"]).reshape(-1, 3)


def hit(tri, origin, d):
    """Nearest hit of the ray origin + t d (Moller-Trumbore over all triangles), or None."""
    v0, v1, v2 = tri[:, 0], tri[:, 1], tri[:, 2]
    e1, e2 = v1 - v0, v2 - v0
    p = np.cross(d, e2)
    det = (e1 * p).sum(1)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
    s = origin - v0
    u = (s * p).sum(1) * inv
    q = np.cross(s, e1)
    v = (q * d).sum(1) * inv
    t = (e2 * q).sum(1) * inv
    good = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
    if not good.any():
        return None
    return origin + d * t[good].min()


def triangle_colors(path, I):
    """The base color texture at each triangle's UV center (0..255)."""
    import io
    from PIL import Image
    b = open(path, "rb").read()
    off, chunks = 12, []
    while off < len(b):
        n, _ = struct.unpack_from("<I4s", b, off)
        chunks.append(b[off + 8:off + 8 + n])
        off += 8 + n
    gj, binc = json.loads(chunks[0]), chunks[1]
    pr = gj["meshes"][0]["primitives"][0]
    a = gj["accessors"][pr["attributes"]["TEXCOORD_0"]]
    bv = gj["bufferViews"][a["bufferView"]]
    uv = np.frombuffer(binc, np.float32, a["count"] * 2, bv.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, 2)
    tex_i = gj["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    img = gj["images"][gj["textures"][tex_i]["source"]]
    iv = gj["bufferViews"][img["bufferView"]]
    T = np.asarray(Image.open(io.BytesIO(binc[iv.get("byteOffset", 0):iv.get("byteOffset", 0) + iv["byteLength"]]))
                   .convert("RGB")).astype(float)
    c = uv[I].mean(1)
    x = np.clip((c[:, 0] * T.shape[1]).astype(int), 0, T.shape[1] - 1)
    y = np.clip((c[:, 1] * T.shape[0]).astype(int), 0, T.shape[0] - 1)
    return T[y, x]


def r4(p):
    return [round(float(x), 4) for x in p]


def main(path):
    P, I = load(path)
    tri = P[I]
    up, down, far = np.array([0, -1.0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
    anchors = {}

    def face(name, x, z):                    # face buttons: from above (closer in if it misses)
        for k in range(8):
            h = hit(tri, np.array([x, 1.0, z - 0.01 * k]), up)
            if h is not None:
                anchors[name] = {"p": r4(h), "n": [0, 1, 0]}
                return
    for name, (x, z) in {"ls": (-0.32, 0.06), "rs": (0.10, 0.11), "dpad": (-0.20, 0.11), "y": (0.31, 0.025),
                         "a": (0.31, 0.095), "x": (0.275, 0.06), "b": (0.345, 0.06), "back": (-0.15, 0.17),
                         "capture": (-0.05, 0.17), "home": (0.05, 0.17), "start": (0.15, 0.17)}.items():
        face(name, x, z)
    for name, (x, y) in {"lb": (-0.35, 0.18), "rb": (0.35, 0.18), "lt": (-0.36, 0.10), "rt": (0.36, 0.10)}.items():
        h = hit(tri, np.array([x, y, -1.0]), far)          # shoulders: from the far edge
        if h is not None:
            anchors[name] = {"p": r4(h), "n": [0, 0, -1]}
    for name, (x, z) in {"m1": (-0.33, 0.14), "m2": (0.33, 0.14), "m3": (-0.37, 0.22), "m4": (0.37, 0.22)}.items():
        h = hit(tri, np.array([x, -1.0, z]), down)         # back buttons: from below
        if h is not None:
            anchors[name] = {"p": r4(h), "n": [0, -1, 0]}

    # LEDs: the light bars on the grips' outer edges, 5 each: LEDs 6-10 left grip from the shoulder
    # toward the player, LEDs 1-5 right grip from the player toward the shoulder (as the firmware counts)
    def edge(side, z):                     # the upper outer rim at this depth (seen from above)
        near = P[np.abs(P[:, 2] - z) < 0.01]
        x_out = near[:, 0].min() if side < 0 else near[:, 0].max()
        rim = near[np.abs(near[:, 0] - x_out) < 0.02]
        return rim[rim[:, 1].argmax()]
    zs = np.linspace(0.0, 0.24, 5)
    right = [r4(edge(1, z)) for z in zs[::-1]]
    left = [r4(edge(-1, z)) for z in zs]
    leds = right + left

    # the screen: the dark blue patch in the recess on top (texture color per triangle, from the
    # base color texture at each triangle's UV center), and a 4:3 rectangle in its best-fit plane
    col = triangle_colors(path, I)
    cen = tri.mean(1)
    lum = col.mean(1)
    sel = (col[:, 2] > col[:, 0] + 6) & (lum < 90) & (np.abs(cen[:, 0]) < 0.22) & (cen[:, 1] > 0.05)
    pts = tri[sel].reshape(-1, 3)
    c0 = pts.mean(0)
    _, _, vt = np.linalg.svd(pts - c0)
    n = vt[2] if vt[2][1] > 0 else -vt[2]
    ax = np.array([1.0, 0, 0]) - n * n[0]
    ax /= np.linalg.norm(ax)
    ay = np.cross(n, ax)                                # in the plane, toward the far edge
    u, v = (pts - c0) @ ax, (pts - c0) @ ay
    lo_u, hi_u = np.percentile(u, [1, 99])
    lo_v, hi_v = np.percentile(v, [1, 99])
    h = (hi_v - lo_v) * 0.88                            # inside the patch: the right stick sits close below it
    w = h * 4 / 3                                       # 4:3 like the 320 x 240 panel
    center = c0 + ax * (lo_u + hi_u) / 2 + ay * ((lo_v + hi_v) / 2 + h * 0.06) + n * 0.006
    corners = [center - ax * w / 2 + ay * h / 2, center + ax * w / 2 + ay * h / 2,
               center + ax * w / 2 - ay * h / 2, center - ax * w / 2 - ay * h / 2]
    rig = {"about": "Points on the controller model, model units (see make_rig.py); the screen corners are "
                    "top left, top right, bottom right, bottom left as the player sees it",
           "screen": {"corners": [r4(c) for c in corners], "normal": r4(n)},
           "leds": leds, "anchors": anchors}
    json.dump(rig, sys.stdout, indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
