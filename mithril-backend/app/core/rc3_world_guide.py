"""The layout guide: the world record's rooms, doors, furniture and people drawn as flat blocks from one shot's
camera (``rc3_world_model.shot_plan``), so the image model sees where everything stands and how big it is in this
exact frame. Flat greys for the place, one plain colour per person (named in the reference label), no lettering.
Pure: PIL and numpy only, no I/O; the same plan gives the same PNG bytes."""

from __future__ import annotations

import io
import math
from typing import Any

from app.core import rc3_world_model as wm

COLOURS = {"orange": (235, 140, 40), "blue": (60, 110, 220), "green": (60, 170, 90), "purple": (150, 80, 200),
           "red": (210, 60, 60)}
FLOOR = (205, 205, 205)
CEILING = (232, 232, 232)
WALL_SHADES = ((170, 170, 170), (150, 150, 150), (185, 185, 185), (160, 160, 160))
OBJECT = (110, 110, 110)
OBJECT_TOP = (135, 135, 135)
DOOR = (85, 85, 85)
BACKGROUND = (245, 245, 245)
EDGE = (55, 55, 55)
NEAR = 0.05


def _camera_space(pose: dict[str, Any], p: tuple[float, float, float]) -> tuple[float, float, float]:
    fx, fy = wm._forward(pose["yaw"])
    rx, ry = wm._right(pose["yaw"])
    dx, dy, dz = p[0] - pose["x"], p[1] - pose["y"], p[2] - pose["z"]
    depth = dx * fx + dy * fy
    side = dx * rx + dy * ry
    pitch = math.radians(pose.get("pitch") or 0.0)
    up = dz * math.cos(pitch) - depth * math.sin(pitch)
    depth = depth * math.cos(pitch) + dz * math.sin(pitch)
    return side, up, depth


def _clip(poly: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Sutherland-Hodgman against the near plane (depth > NEAR), in camera space."""
    out: list[tuple[float, float, float]] = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ina, inb = a[2] > NEAR, b[2] > NEAR
        if ina:
            out.append(a)
        if ina != inb:
            t = (NEAR - a[2]) / (b[2] - a[2])
            out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), NEAR))
    return out


_OPEN = 50.0  # how far the ground of an outdoor place goes on past its part that is planned, in metres


def _quads(record: dict[str, Any], plan: dict[str, Any]) -> list[tuple[list[tuple[float, float, float]], tuple]]:
    """Every face to draw, in world space, with its colour. Of two faces in one place the first is the one seen, so a
    wall the camera sees from behind comes after the others: where two rooms share a wall, the next room's side of it
    was drawn over this room's, as a panel round the door."""
    faces: list[tuple[list[tuple[float, float, float]], tuple]] = []
    from_behind: list[tuple[list[tuple[float, float, float]], tuple]] = []
    openings = record.get("openings") or []
    for room in record.get("rooms") or []:
        poly = room["polygon"]
        h = float(room.get("height") or 2.4)
        if room.get("kind") == "outdoor":
            # open ground to the horizon: no walls and no ceiling (only a place plan's record has such a room)
            xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
            x0, x1, y0, y1 = min(xs) - _OPEN, max(xs) + _OPEN, min(ys) - _OPEN, max(ys) + _OPEN
            faces.append(([(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)], FLOOR))
            continue
        faces.append(([(p[0], p[1], 0.0) for p in poly], FLOOR))
        faces.append(([(p[0], p[1], h) for p in reversed(poly)], CEILING))
        for i in range(len(poly)):
            a, b = tuple(poly[i]), tuple(poly[(i + 1) % len(poly)])
            shade = _wall_shade(a, b)
            to = from_behind if _seen_from_behind(poly, a, b, plan["camera"]) else faces
            for seg_a, seg_b, z0, z1 in _wall_pieces(a, b, h, openings):
                to.append(([(seg_a[0], seg_a[1], z0), (seg_b[0], seg_b[1], z0), (seg_b[0], seg_b[1], z1),
                            (seg_a[0], seg_a[1], z1)], shade))
    faces += from_behind
    for o in openings:
        leaf = wm.door_leaf(o, record, plan["doors"].get(o["openingId"], "closed"))
        if leaf:
            (hx, hy), (fx, fy) = leaf
            h = float(o.get("height") or 2.0)
            faces.append(([(hx, hy, 0.0), (fx, fy, 0.0), (fx, fy, h), (hx, hy, h)], DOOR))
    open_air = {r["roomId"] for r in record.get("rooms") or [] if r.get("kind") == "outdoor"}
    for obj in record.get("objects") or []:
        if obj.get("leftOut"):  # ``rc3_world_model.LEFT_OUT``
            continue
        if obj.get("doorOf"):
            continue  # the doorway's own leaf, drawn above in the state it is in
        x0, y0, x1, y1 = obj["box"]
        z0, z1 = obj.get("z") or [0.0, 1.0]
        # a turned thing at its turned footprint (``corners``), not at the box it would fill unturned
        corners = [(float(c[0]), float(c[1])) for c in obj.get("corners") or []] or \
            [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        # a patch of the ground outdoors (grass, mud) has no sides: a block there is painted as a slab
        flat = z0 == 0 and z1 <= 0.2 and obj.get("room") in open_air
        for i in range(0 if flat else 4):
            a, b = corners[i], corners[(i + 1) % 4]
            faces.append(([(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1)], OBJECT))
        faces.append(([(x, y, 0.02 if flat else z1) for x, y in corners], OBJECT_TOP))
    return faces


def _seen_from_behind(polygon: list[Any], a: tuple[float, float], b: tuple[float, float], camera: dict[str, Any]) -> bool:
    """Whether the camera is on the other side of this wall than its room."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    if not wm.point_in_polygon(((a[0] + b[0]) / 2 + nx * 0.01, (a[1] + b[1]) / 2 + ny * 0.01), polygon):
        nx, ny = -nx, -ny
    return (camera["x"] - a[0]) * nx + (camera["y"] - a[1]) * ny < 0


def _wall_shade(a: tuple[float, float], b: tuple[float, float]) -> tuple[int, int, int]:
    """A wall's grey from the way it faces (light from the north-west), so two walls meeting at a corner differ."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = dy / length, -dx / length
    level = int(150 + 40 * (nx * -0.6 + ny * 0.8))
    return (level, level, level)


def _wall_pieces(a: tuple[float, float], b: tuple[float, float], h: float,
                 openings: list[dict[str, Any]]) -> list[tuple[tuple[float, float], tuple[float, float], float, float]]:
    """A wall from a to b with each opening on it cut out (the lintel above the opening stays)."""
    length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    cuts = []
    for o in openings:
        pa, pb = o["span"]
        ta = (pa[0] - a[0]) * ux + (pa[1] - a[1]) * uy
        tb = (pb[0] - a[0]) * ux + (pb[1] - a[1]) * uy
        off_a = abs(-(pa[0] - a[0]) * uy + (pa[1] - a[1]) * ux)
        off_b = abs(-(pb[0] - a[0]) * uy + (pb[1] - a[1]) * ux)
        if off_a <= 0.25 and off_b <= 0.25:
            lo, hi = sorted((ta, tb))
            if hi > 0 and lo < length:
                cuts.append((max(lo, 0.0), min(hi, length), float(o.get("height") or 2.0)))
    cuts.sort()
    pieces = []
    at = 0.0
    point = lambda t: (a[0] + ux * t, a[1] + uy * t)  # noqa: E731
    for lo, hi, oh in cuts:
        if lo > at:
            pieces.append((point(at), point(lo), 0.0, h))
        pieces.append((point(lo), point(hi), min(oh, h), h))
        at = max(at, hi)
    if at < length:
        pieces.append((point(at), point(length), 0.0, h))
    return pieces


def _figure(person: dict[str, Any], pose: dict[str, Any],
            record: dict[str, Any]) -> list[tuple[list[tuple[float, float, float]], str]]:
    """A person: standing or sitting, a flat silhouette facing the camera (body 0.24 of height across the shoulders,
    a head disc); lying, a low slab along the zone's ``lyingAxis`` (default north-south) on top of the bed."""
    rx, ry = wm._right(pose["yaw"])
    h = person["top"]
    x, y = person["x"], person["y"]
    if person["lying"]:
        zone = next((z for z in record.get("zones") or [] if z.get("zoneId") == person.get("zoneId")), {})
        how = wm.lies(record, person) if wm.planned(record) else None
        ax, ay = how["way"] if how else zone.get("lyingAxis") or (0.0, 1.0)
        length, half_w = person["height"], 0.2
        if how:  # the person is placed where the face and chest are; the sketch shows the whole of them
            x, y = (how["head"][0] - ax * (length / 2 + 0.1), how["head"][1] - ay * (length / 2 + 0.1))
        nx, ny = -ay, ax
        z0, z1 = h - 0.25, h
        ends = [(x - ax * length / 2, y - ay * length / 2), (x + ax * length / 2, y + ay * length / 2)]
        c = [(ends[0][0] - nx * half_w, ends[0][1] - ny * half_w), (ends[1][0] - nx * half_w, ends[1][1] - ny * half_w),
             (ends[1][0] + nx * half_w, ends[1][1] + ny * half_w), (ends[0][0] + nx * half_w, ends[0][1] + ny * half_w)]
        faces = [([(px, py, z1) for px, py in c], "body")]
        for i in range(4):
            a, b = c[i], c[(i + 1) % 4]
            faces.append(([(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1)], "body"))
        hx, hy = ends[1][0] - ax * 0.12, ends[1][1] - ay * 0.12
        r = wm.HEAD * person["height"] / 2
        faces.append(([(hx + nx * r * math.cos(t) + ax * r * math.sin(t), hy + ny * r * math.cos(t) + ay * r * math.sin(t),
                        z1 + 0.02) for t in (2 * math.pi * k / 16 for k in range(16))], "head"))
        return faces
    head = wm.HEAD * person["height"]
    shoulder = 0.24 * person["height"] / 2
    hip = 0.17 * person["height"] / 2
    body_top = h - head
    body = [(x - rx * hip, y - ry * hip, 0.0), (x + rx * hip, y + ry * hip, 0.0),
            (x + rx * shoulder, y + ry * shoulder, body_top * 0.95), (x - rx * shoulder, y - ry * shoulder, body_top * 0.95)]
    r = head / 2
    disc = [(x + rx * r * math.cos(t), y + ry * r * math.cos(t), body_top + r + r * math.sin(t))
            for t in (2 * math.pi * k / 16 for k in range(16))]
    return [(body, "body"), (disc, "head")]


def render(record: dict[str, Any], plan: dict[str, Any], size: tuple[int, int] = (1280, 720),
           scale: int = 2) -> bytes:
    """The guide as PNG bytes for ``plan`` (``rc3_world_model.shot_plan``): every face clipped at the near plane and
    drawn into a per-pixel depth buffer (at ``1/scale`` resolution, then enlarged), so nearer things always cover
    farther ones."""
    import numpy as np
    from PIL import Image

    width, height = size[0] // scale, size[1] // scale
    aspect = size[0] / size[1]
    pose = {k: plan["camera"][k] for k in ("x", "y", "z", "yaw", "hfov", "pitch")}
    tan_h = math.tan(math.radians(pose["hfov"]) / 2)
    tan_v = math.tan(math.radians(wm._vfov(pose["hfov"], aspect)) / 2)
    colour_buf = np.full((height, width, 3), BACKGROUND, dtype=np.uint8)
    inv_depth = np.zeros((height, width), dtype=np.float64)
    ys, xs = np.mgrid[0:height, 0:width]
    px_x, px_y = xs + 0.5, ys + 0.5

    def triangle(a: tuple, b: tuple, c: tuple, colour: tuple) -> None:
        (x0, y0, w0), (x1, y1, w1), (x2, y2, w2) = a, b, c
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9:
            return
        lo_x, hi_x = max(int(min(x0, x1, x2)), 0), min(int(max(x0, x1, x2)) + 1, width)
        lo_y, hi_y = max(int(min(y0, y1, y2)), 0), min(int(max(y0, y1, y2)) + 1, height)
        if lo_x >= hi_x or lo_y >= hi_y:
            return
        gx, gy = px_x[lo_y:hi_y, lo_x:hi_x], px_y[lo_y:hi_y, lo_x:hi_x]
        l0 = ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / area
        l1 = ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / area
        l2 = 1.0 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        w = l0 * w0 + l1 * w1 + l2 * w2  # 1/depth, linear in screen space
        region = inv_depth[lo_y:hi_y, lo_x:hi_x]
        nearer = inside & (w > region * (1 + 1e-9))
        region[nearer] = w[nearer]
        colour_buf[lo_y:hi_y, lo_x:hi_x][nearer] = colour

    def add(poly: list[tuple[float, float, float]], colour: tuple) -> None:
        cam = _clip([_camera_space(pose, p) for p in poly])
        if len(cam) < 3:
            return
        pts = [(width * (0.5 + s / (d * 2 * tan_h)), height * (0.5 - u / (d * 2 * tan_v)), 1.0 / d) for s, u, d in cam]
        for i in range(1, len(pts) - 1):
            triangle(pts[0], pts[i], pts[i + 1], colour)

    for poly, colour in _quads(record, plan):
        add(poly, colour)
    colours = plan.get("guideColours") or {}
    for person in plan["placed"].values():
        colour = COLOURS.get(colours.get(person["name"], ""), None)
        if colour is None:
            continue
        for poly, part in _figure(person, pose, record):
            add(poly, colour if part == "body" else tuple(min(255, c + 25) for c in colour))
    # Edges: where the nearest face changes, a dark line, so blocks of one grey still read apart.
    edge = np.zeros((height, width), dtype=bool)
    diff_x = np.any(colour_buf[:, 1:] != colour_buf[:, :-1], axis=2) | (
        np.abs(inv_depth[:, 1:] - inv_depth[:, :-1]) > 0.08 * np.maximum(inv_depth[:, 1:], 1e-9))
    diff_y = np.any(colour_buf[1:, :] != colour_buf[:-1, :], axis=2) | (
        np.abs(inv_depth[1:, :] - inv_depth[:-1, :]) > 0.08 * np.maximum(inv_depth[1:, :], 1e-9))
    edge[:, 1:] |= diff_x
    edge[1:, :] |= diff_y
    colour_buf[edge] = EDGE
    image = Image.fromarray(colour_buf, "RGB").resize(size, Image.NEAREST)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False)
    return out.getvalue()
