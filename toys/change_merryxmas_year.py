"""Change the engraved year on merryxmas.stl.

The ornament has 2017/18 cut into two outer faces. This script fills those
grooves and engraves a new year in the same place and orientation.

Examples:
    python change_merryxmas_year.py 2026/27
    python change_merryxmas_year.py 2027
    python change_merryxmas_year.py 2028/29 -o merryxmas_2028-29.stl

A bare 4-digit year is treated as the season ending year:
    2027 -> 2026/27

Dependencies:
    pip install numpy trimesh manifold3d fonttools shapely
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import trimesh
import manifold3d as m3d
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import RecordingPen
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

HERE = Path(__file__).resolve().parent
DEFAULT_INPUT = HERE / "merryxmas.stl"

ENGRAVE_DEPTH = 0.80
FILL_DEPTH = 1.00
OVERCUT = 0.12
BASE_SIZE = 13.90
MAX_STRING_MM = 50.0
MAX_GLYPH_SPAN_MM = 11.0

# Outward face angles of the two year engravings on this model.
YEAR_FACES = {
    "A": 126.0,
    "B": -162.09,
}


def find_font() -> Path:
    candidates = [
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\Arial.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError("Could not find Arial or a compatible sans-serif font.")


def normalize_year(value: str) -> str:
    text = value.strip().replace("-", "/").replace("–", "/")
    if not text:
        raise ValueError("Year text is empty.")
    if text.isdigit() and len(text) == 4:
        end = int(text)
        start = end - 1
        return f"{start}/{str(end)[-2:]}"
    return text


def load_triangles(path: Path):
    mesh = trimesh.load(str(path), force="mesh")
    if mesh.is_empty:
        raise RuntimeError(f"Could not read a mesh from {path}")
    triangles = np.asarray(mesh.vertices[mesh.faces], dtype=np.float64)
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    return mesh, triangles, normals


def face_frame(triangles, normals, target_ang: float):
    cent = triangles.mean(axis=1)
    rad = np.linalg.norm(cent[:, :2], axis=1)
    nang = np.degrees(np.arctan2(normals[:, 1], normals[:, 0]))
    dang = np.abs(((nang - target_ang + 180.0) % 360.0) - 180.0)
    mask = (np.abs(normals[:, 2]) < 0.02) & (rad > 22.8) & (dang < 4.0)
    if mask.sum() < 20:
        raise RuntimeError(
            f"Could not find the year face near {target_ang:.1f} deg. "
            "Is this the original merryxmas.stl?"
        )
    normal = normals[mask].mean(axis=0)
    normal[2] = 0.0
    normal /= np.linalg.norm(normal)
    dist = float(np.median((cent[mask] * normal).sum(axis=1)))
    right = np.array([-normal[1], normal[0], 0.0])
    return normal, right, dist


def text_bbox_on_face(triangles, normal, right, dist, umin, umax, zmin, zmax):
    cent = triangles.mean(axis=1)
    near = (
        ((cent * normal).sum(axis=1) > dist - 1.05)
        & ((cent * normal).sum(axis=1) < dist + 0.05)
        & ((cent * right).sum(axis=1) > umin)
        & ((cent * right).sum(axis=1) < umax)
        & (cent[:, 2] > zmin)
        & (cent[:, 2] < zmax)
    )
    selected = triangles[near]
    if len(selected) == 0:
        raise RuntimeError("No year engraving found on the expected face.")

    rng = np.random.default_rng(4)
    chunks = [selected.reshape(-1, 3)]
    for tri in selected:
        a = rng.random((18, 1))
        b = rng.random((18, 1))
        swap = (a + b) > 1.0
        a[swap] = 1.0 - a[swap]
        b[swap] = 1.0 - b[swap]
        chunks.append(tri[0] + a * (tri[1] - tri[0]) + b * (tri[2] - tri[0]))
    pts = np.vstack(chunks)
    uu = pts @ right
    zz = pts[:, 2]
    recess = dist - (pts @ normal)
    keep = (
        (recess > 0.30)
        & (recess < 1.02)
        & (uu > umin)
        & (uu < umax)
        & (zz > zmin)
        & (zz < zmax)
    )
    if keep.sum() < 50:
        raise RuntimeError(
            "The year engraving was not found. Start from the original merryxmas.stl."
        )
    uu = uu[keep]
    zz = zz[keep]
    return {
        "u0": float(uu.min()),
        "u1": float(uu.max()),
        "z0": float(zz.min()),
        "z1": float(zz.max()),
        "cu": float(0.5 * (uu.min() + uu.max())),
        "cz": float(0.5 * (zz.min() + zz.max())),
    }


def flatten_recording(recording, steps=12):
    contours = []
    current = []

    def add(pt):
        current.append((float(pt[0]), float(pt[1])))

    for op, pts in recording:
        if op == "moveTo":
            if current:
                contours.append(current)
            current = []
            add(pts[0])
        elif op == "lineTo":
            add(pts[0])
        elif op == "qCurveTo":
            pts = list(pts)
            if pts and pts[-1] is None:
                pts = pts[:-1]
                pts.append(current[0])
            if not pts:
                continue
            p0 = current[-1]
            seq = [p0] + pts[:-1] + [pts[-1]]
            i = 1
            while i < len(seq) - 1:
                control = seq[i]
                if i + 1 == len(seq) - 1:
                    end = seq[i + 1]
                    start = current[-1]
                    for s in range(1, steps + 1):
                        t = s / steps
                        mt = 1.0 - t
                        add(
                            (
                                mt * mt * start[0] + 2 * mt * t * control[0] + t * t * end[0],
                                mt * mt * start[1] + 2 * mt * t * control[1] + t * t * end[1],
                            )
                        )
                    break
                nxt = seq[i + 1]
                mid = ((control[0] + nxt[0]) * 0.5, (control[1] + nxt[1]) * 0.5)
                start = current[-1]
                for s in range(1, steps + 1):
                    t = s / steps
                    mt = 1.0 - t
                    add(
                        (
                            mt * mt * start[0] + 2 * mt * t * control[0] + t * t * mid[0],
                            mt * mt * start[1] + 2 * mt * t * control[1] + t * t * mid[1],
                        )
                    )
                i += 1
        elif op == "curveTo":
            start = current[-1]
            c1, c2, end = pts
            for s in range(1, steps + 1):
                t = s / steps
                mt = 1.0 - t
                add(
                    (
                        mt**3 * start[0]
                        + 3 * mt**2 * t * c1[0]
                        + 3 * mt * t**2 * c2[0]
                        + t**3 * end[0],
                        mt**3 * start[1]
                        + 3 * mt**2 * t * c1[1]
                        + 3 * mt * t**2 * c2[1]
                        + t**3 * end[1],
                    )
                )
        elif op == "closePath":
            if current:
                if current[0] != current[-1]:
                    current.append(current[0])
                contours.append(current)
            current = []
        elif op == "endPath":
            if current:
                contours.append(current)
            current = []
    if current:
        contours.append(current)
    return [c for c in contours if len(c) >= 4]


def build_text_polygons(text: str, size: float, font_path: Path):
    font = TTFont(str(font_path))
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    missing = [ch for ch in text if ord(ch) not in cmap]
    if missing:
        raise ValueError(f"Font cannot draw: {''.join(missing)}")

    contours = []
    x = 0.0
    for ch in text:
        glyph = glyphs[cmap[ord(ch)]]
        pen = RecordingPen()
        glyph.draw(pen)
        for contour in flatten_recording(pen.value):
            arr = np.array(contour, dtype=np.float64) * scale
            arr[:, 0] += x
            contours.append(arr)
        x += glyph.width * scale

    rings = []
    for contour in contours:
        if np.linalg.norm(contour[0] - contour[-1]) > 1e-9:
            contour = np.vstack([contour, contour[0]])
        poly = Polygon(contour)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty:
            continue
        if poly.geom_type == "Polygon":
            rings.append(poly)
        else:
            rings.extend(g for g in poly.geoms if g.geom_type == "Polygon")

    rings = sorted(rings, key=lambda p: abs(p.area), reverse=True)
    parent = [-1] * len(rings)
    for i, poly in enumerate(rings):
        pt = poly.representative_point()
        for j in range(i):
            if rings[j].contains(pt):
                parent[i] = j
                break

    depth = [0] * len(rings)
    for i in range(len(rings)):
        d = 0
        j = parent[i]
        while j != -1:
            d += 1
            j = parent[j]
        depth[i] = d

    polygons = []
    for i, poly in enumerate(rings):
        if depth[i] % 2:
            continue
        holes = [
            list(rings[k].exterior.coords)
            for k in range(len(rings))
            if parent[k] == i and depth[k] % 2 == 1
        ]
        polygons.append(orient(Polygon(poly.exterior.coords, holes), sign=1.0))
    if not polygons:
        raise RuntimeError(f"No outline generated for {text!r}")
    return polygons


def text_manifold(text: str, size: float, depth: float, font_path: Path):
    polygons = build_text_polygons(text, size, font_path)
    minx = min(p.bounds[0] for p in polygons)
    miny = min(p.bounds[1] for p in polygons)
    maxx = max(p.bounds[2] for p in polygons)
    maxy = max(p.bounds[3] for p in polygons)
    cx = 0.5 * (minx + maxx)
    cy = 0.5 * (miny + maxy)
    contours = []
    for poly in polygons:
        contours.append(np.array(poly.exterior.coords, dtype=np.float64) - [cx, cy])
        for hole in poly.interiors:
            contours.append(np.array(hole.coords, dtype=np.float64) - [cx, cy])
    solid = m3d.Manifold.extrude(m3d.CrossSection(contours), depth)
    ink_w = maxx - minx
    ink_h = maxy - miny
    return solid, ink_w, ink_h


def choose_size(text: str, font_path: Path) -> float:
    _, ink_w, ink_h = text_manifold(text, BASE_SIZE, 1.0, font_path)
    scale = min(1.0, MAX_STRING_MM / ink_w, MAX_GLYPH_SPAN_MM / ink_h)
    return BASE_SIZE * scale


def rotate_cw_90(man: m3d.Manifold) -> m3d.Manifold:
    # (x, y, z) -> (y, -x, z): first character moves to the top.
    mat = np.array(
        [
            [0.0, 1.0, 0.0, 0.0],
            [-1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
        ],
        dtype=np.float64,
    )
    return man.transform(mat)


def filler_box(normal, right, dist, u0, u1, z0, z1, depth, margin):
    u0 -= margin
    u1 += margin
    z0 -= margin
    z1 += margin
    box = m3d.Manifold.cube([u1 - u0, z1 - z0, depth], False)
    up = np.array([0.0, 0.0, 1.0])
    origin = right * u0 + up * z0 + normal * (dist - depth)
    mat = np.array(
        [
            [right[0], up[0], normal[0], origin[0]],
            [right[1], up[1], normal[1], origin[1]],
            [right[2], up[2], normal[2], origin[2]],
        ],
        dtype=np.float64,
    )
    return box.transform(mat)


def place_cutter(cutter, normal, right, dist, cu, cz, overcut):
    up = np.array([0.0, 0.0, 1.0])
    origin = right * cu + up * cz + normal * (dist + overcut)
    inward = -normal
    mat = np.array(
        [
            [right[0], up[0], inward[0], origin[0]],
            [right[1], up[1], inward[1], origin[1]],
            [right[2], up[2], inward[2], origin[2]],
        ],
        dtype=np.float64,
    )
    return cutter.transform(mat)


def manifold_from_mesh(mesh: trimesh.Trimesh) -> m3d.Manifold:
    solid = m3d.Manifold(
        m3d.Mesh(
            vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
            tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
        )
    )
    if solid.status() != m3d.Error.NoError:
        raise RuntimeError(f"Mesh is not a closed solid: {solid.status()}")
    return solid


def save_manifold(solid: m3d.Manifold, path: Path) -> trimesh.Trimesh:
    mesh_out = solid.to_mesh()
    tri = trimesh.Trimesh(
        vertices=np.asarray(mesh_out.vert_properties)[:, :3],
        faces=np.asarray(mesh_out.tri_verts),
        process=True,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tri.export(str(path))
    return tri


def change_year(src: Path, dst: Path, year_text: str) -> None:
    font_path = find_font()
    mesh, triangles, normals = load_triangles(src)
    size = choose_size(year_text, font_path)
    print(f"Engraving {year_text!r} at size {size:.2f} mm using {font_path.name}")

    faces = {key: face_frame(triangles, normals, ang) for key, ang in YEAR_FACES.items()}
    bboxes = {
        "A": text_bbox_on_face(triangles, *faces["A"], -6.5, 6.5, 26.0, 80.0),
        "B": text_bbox_on_face(triangles, *faces["B"], -6.6, 5.2, 36.0, 79.0),
    }

    solid = manifold_from_mesh(mesh)
    cutter_depth = ENGRAVE_DEPTH + OVERCUT

    for key in ("A", "B"):
        normal, right, dist = faces[key]
        bb = bboxes[key]
        fill_u0, fill_u1 = bb["u0"], bb["u1"]
        fill_z0, fill_z1 = bb["z0"], bb["z1"]
        margin = 0.55
        if key == "B":
            # The original slash reaches the left edge of this face.
            fill_u0 = min(fill_u0, -7.95)
            fill_u1 = max(fill_u1, 5.10)
            fill_z0 = min(fill_z0, 37.80)
            fill_z1 = max(fill_z1, 77.40)
            margin = 0.05

        filler = filler_box(
            normal, right, dist, fill_u0, fill_u1, fill_z0, fill_z1, FILL_DEPTH, margin
        )
        solid = solid + filler

        cutter, _, _ = text_manifold(year_text, size, cutter_depth, font_path)
        cutter = rotate_cw_90(cutter)
        cu = -0.30 if key == "B" else bb["cu"]
        cz = bboxes["A"]["cz"]
        solid = solid - place_cutter(cutter, normal, right, dist, cu, cz, OVERCUT)
        print(f"Updated face {key}")

    if solid.is_empty() or solid.status() != m3d.Error.NoError:
        raise RuntimeError(f"Boolean operation failed: {solid.status()}")

    out = save_manifold(solid, dst)
    print(f"Wrote {dst}")
    print(f"Watertight: {out.is_watertight}, triangles: {len(out.faces)}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Replace the engraved year on merryxmas.stl."
    )
    parser.add_argument(
        "year",
        help="Year to engrave, for example 2026/27 or 2027",
    )
    parser.add_argument(
        "-i",
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="Source STL. Default: merryxmas.stl beside this script",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output STL. Default: merryxmas_<year>.stl beside the source",
    )
    parser.add_argument(
        "--literal",
        action="store_true",
        help="Engrave the year argument exactly, without season conversion",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    year_text = args.year.strip() if args.literal else normalize_year(args.year)
    src = args.input
    if not src.exists():
        print(f"Input STL not found: {src}", file=sys.stderr)
        return 1

    if args.output is None:
        safe = year_text.replace("/", "-")
        dst = src.with_name(f"{src.stem}_{safe}.stl")
    else:
        dst = args.output

    if dst.resolve() == src.resolve():
        print("Refusing to overwrite the source STL. Choose a different --output.", file=sys.stderr)
        return 1

    try:
        change_year(src, dst, year_text)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
