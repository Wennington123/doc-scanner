#!/usr/bin/env python3
"""docscan.py - recorta, corrige perspectiva, orienta e junta fotos de documentos em PDF.

Uso:
    python3 docscan.py foto1.jpg foto2.jpg --output documento.pdf --mode gray --page A4
"""
from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

MODES = ("gray", "color", "bw")


def imread(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"Erro: nao foi possivel ler a imagem: {path}")
    return img


def order_points(pts: np.ndarray) -> np.ndarray:
    """Ordena 4 pontos: topo-esquerda, topo-direita, baixo-direita, baixo-esquerda."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    ordered = np.zeros((4, 2), dtype=np.float32)
    ordered[0] = pts[np.argmin(s)]  # TL
    ordered[2] = pts[np.argmax(s)]  # BR
    ordered[1] = pts[np.argmin(d)]  # TR
    ordered[3] = pts[np.argmax(d)]  # BL
    if len({tuple(np.round(p, 3)) for p in ordered}) < 4:
        c = pts.mean(axis=0)
        ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
        cyc = pts[np.argsort(ang)]  # ordem horaria a partir do angulo -pi
        k = int(np.argmin(cyc.sum(axis=1)))
        ordered = np.roll(cyc, -k, axis=0)
    return ordered


def _quad_from_contour(c: np.ndarray, img_area: float) -> np.ndarray | None:
    hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    if peri <= 0:
        return None
    for eps in (0.012, 0.02, 0.03, 0.05, 0.08):
        approx = cv2.approxPolyDP(hull, eps * peri, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            if cv2.contourArea(approx) >= 0.10 * img_area:
                return approx.reshape(4, 2).astype(np.float32)
    return None


def _angles_deg(q: np.ndarray) -> list[float]:
    """Angulos internos (graus) de um quadrilatero ordenado TL,TR,BR,BL."""
    out = []
    for i in range(4):
        a = q[(i - 1) % 4] - q[i]
        b = q[(i + 1) % 4] - q[i]
        den = float(np.linalg.norm(a) * np.linalg.norm(b))
        if den < 1e-6:
            out.append(0.0)
            continue
        cosv = max(-1.0, min(1.0, float(np.dot(a, b)) / den))
        out.append(math.degrees(math.acos(cosv)))
    return out


def _quad_metrics(V: np.ndarray, paper: np.ndarray, q: np.ndarray) -> dict | None:
    """Mede pureza (quanto do quad e papel) e suporte das bordas (contraste com o fundo)."""
    sh, sw = V.shape
    mask = np.zeros((sh, sw), np.uint8)
    cv2.fillConvexPoly(mask, np.round(q).astype(np.int32), 1)
    area = float(mask.sum()) / float(sh * sw)
    if area <= 0:
        return None
    purity = float(paper[mask > 0].mean())
    c = q.mean(axis=0)
    L = float(max(sh, sw))
    clipped: list[bool] = []
    supported: list[bool] = []
    for i in range(4):
        p1, p2 = q[i], q[(i + 1) % 4]
        mid = (p1 + p2) / 2.0
        e = p2 - p1
        n = np.array([-e[1], e[0]], dtype=np.float64)
        nn = np.linalg.norm(n)
        if nn < 1e-6:
            clipped.append(True)
            supported.append(False)
            continue
        n /= nn
        if np.dot(mid - c, n) < 0:
            n = -n
        out_v: list[float] = []
        in_v: list[float] = []
        n_out = 0
        n_tot = 0
        for t in np.linspace(0.15, 0.85, 9):
            base = p1 + (p2 - p1) * t
            for off in (0.003, 0.006, 0.010, 0.015):
                n_tot += 1
                po = base + n * L * off
                pi = base - n * L * off
                if 0 <= po[0] < sw and 0 <= po[1] < sh:
                    n_out += 1
                    out_v.append(float(V[int(po[1]), int(po[0])]))
                if 0 <= pi[0] < sw and 0 <= pi[1] < sh:
                    in_v.append(float(V[int(pi[1]), int(pi[0])]))
        cl = n_out < 0.25 * n_tot
        clipped.append(cl)
        if cl:
            supported.append(False)
        else:
            ov = float(np.mean(out_v)) if out_v else 0.0
            iv = float(np.mean(in_v)) if in_v else 255.0
            supported.append(bool(ov < iv - 15.0))

    measurable = sum(1 for x in clipped if not x)
    nsup = sum(1 for i in range(4) if (not clipped[i]) and supported[i])
    opp_clipped = (clipped[0] and clipped[2]) or (clipped[1] and clipped[3])
    lens = [float(np.linalg.norm(q[(i + 1) % 4] - q[i])) for i in range(4)]
    min_side = min(lens) / L
    angs = _angles_deg(q)
    right_angles = all(70.0 <= a <= 110.0 for a in angs)
    valid_paper = bool(
        (not opp_clipped)
        and right_angles
        and measurable >= 2
        and nsup >= max(2, int(math.ceil(0.6 * measurable)))
        and purity >= 0.85
        and 0.20 <= area <= 0.97
    )
    return {
        "area": area,
        "purity": purity,
        "valid_paper": valid_paper,
        "right_angles": right_angles,
        "opp_clipped": opp_clipped,
        "measurable": measurable,
        "supported": nsup,
        "min_side": min_side,
    }


def find_document(img: np.ndarray) -> tuple[np.ndarray, str]:
    """Retorna (cantos em coordenadas da imagem original, descricao do metodo)."""
    h, w = img.shape[:2]
    scale = min(1.0, 1100.0 / max(h, w))
    small = cv2.resize(img, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    area = float(sh * sw)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    V = hsv[:, :, 2].astype(np.float32)
    # "papel" aqui e so a parte clara/colorida do documento (vale para folha branca e cartao colorido).
    paper = V > 120

    raw: list[tuple[np.ndarray, str]] = []

    def add(cnts, source: str) -> None:
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:12]:
            if cv2.contourArea(c) < 0.12 * area:
                continue
            q = _quad_from_contour(c, area)
            if q is not None:
                raw.append((order_points(q), source))

    # 1) Bordas Canny: contorno externo e contornos internos (moldura impressa, etc.).
    edges = cv2.Canny(blur, 30, 100)
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    add(cnts, "borda")
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    add(cnts, "borda-interna")

    # 2) Segmentacao por brilho (folha clara sobre mesa escura).
    for t in (80, 100, 120, 140, 160, 180, 200):
        m = (cv2.GaussianBlur(gray, (9, 9), 0) > t).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        add(cnts, f"brilho>{t}")
    _, otsu = cv2.threshold(cv2.GaussianBlur(gray, (9, 9), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
    cnts, _ = cv2.findContours(otsu, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    add(cnts, "otsu")

    # Deduplica candidatos parecidos.
    uniq: list[tuple[np.ndarray, str]] = []
    for q, src in raw:
        dup = False
        for u, _ in uniq:
            if float(np.mean(np.linalg.norm(q - u, axis=1))) < 0.006 * max(sh, sw):
                dup = True
                break
        if not dup:
            uniq.append((q, src))

    valid: list[tuple[float, float, int, np.ndarray, str]] = []
    content: list[tuple[float, float, np.ndarray, str]] = []
    dbg = bool(os.environ.get("DOCSCAN_DEBUG"))
    for q, src in uniq:
        m = _quad_metrics(V, paper, q)
        if m is None:
            continue
        if m["valid_paper"]:
            valid.append((m["area"], m["purity"], m["measurable"], q, src))
        if (0.15 <= m["area"] <= 0.80 and m["purity"] >= 0.85
                and m["min_side"] >= 0.15 and m["right_angles"]
                and not m["opp_clipped"]):
            content.append((m["area"], m["purity"], q, src))
        if dbg:
            a = q / scale
            print(f"  [cand] {src}: area={m['area']:.2f} purity={m['purity']:.2f} "
                  f"valid={m['valid_paper']} meas={m['measurable']} sup={m['supported']} "
                  f"angs={[round(x) for x in _angles_deg(q)]} pts={np.round(a).astype(int).tolist()}",
                  file=sys.stderr)

    if valid:
        # Entre candidatos de area parecida, prefere o que teve os 4 lados
        # verificados contra o fundo (evita um quadrilatero que so encosta na
        # borda da foto e corta uma tira do documento).
        max_area = max(t[0] for t in valid)
        near = [t for t in valid if t[0] >= 0.93 * max_area]
        _, _, _, q, src = max(near, key=lambda t: (t[2] == 4, t[0], t[1]))
        return q / scale, f"folha ({src})"
    if content:
        _, _, q, src = max(content, key=lambda t: (t[0], t[1]))
        c = q.mean(axis=0)
        q = (q - c) * 1.06 + c  # margem extra para nao cortar conteudo na borda
        return q / scale, f"conteudo+6% ({src})"

    return np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32), "recorte-seguro"


def warp_document(img: np.ndarray, pts: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = order_points(pts)
    wA = np.linalg.norm(tr - tl)
    wB = np.linalg.norm(br - bl)
    hA = np.linalg.norm(bl - tl)
    hB = np.linalg.norm(br - tr)
    w_out = int(round(max(wA, wB)))
    h_out = int(round(max(hA, hB)))
    if w_out < 10 or h_out < 10:
        raise SystemExit("Erro: documento detectado e pequeno demais.")
    src = np.array([tl, tr, br, bl], dtype=np.float32)
    dst = np.array([[0, 0], [w_out - 1, 0], [w_out - 1, h_out - 1], [0, h_out - 1]], dtype=np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(img, m, (w_out, h_out), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def osd_angle(img: np.ndarray) -> tuple[int, float] | None:
    """Retorna (graus a girar no sentido ANTI-horario, confianca) via tesseract OSD."""
    if shutil.which("tesseract") is None:
        return None
    h, w = img.shape[:2]
    scale = min(1.0, 1600.0 / max(h, w))
    small = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else img
    ok, buf = cv2.imencode(".png", small)
    if not ok:
        return None
    try:
        out = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "0"],
            input=buf.tobytes(), capture_output=True, timeout=60,
        )
    except Exception:
        return None
    text = out.stdout.decode("utf-8", "ignore") + out.stderr.decode("utf-8", "ignore")
    m = re.search(r"Rotate:\s*(\d+)", text)
    if not m:
        return None
    deg = int(m.group(1)) % 360
    if deg not in (0, 90, 180, 270):
        return None
    c = re.search(r"Orientation confidence:\s*([\d.]+)", text)
    conf = float(c.group(1)) if c else 0.0
    # No tesseract, "Rotate: 90" significa girar 90 graus no sentido anti-horario.
    return deg, conf


def rotate_ccw(img: np.ndarray, deg: int) -> np.ndarray:
    deg %= 360
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    return img


def normalize_illumination(gray: np.ndarray) -> np.ndarray:
    """Remove sombras/iluminacao desigual dividindo pela estimativa de fundo."""
    h, w = gray.shape[:2]
    k = max(31, (min(h, w) // 12) | 1)
    k = min(k, 151)
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 4.0)
    return cv2.divide(gray, np.maximum(bg, 1), scale=255)


def enhance(img: np.ndarray, mode: str) -> np.ndarray:
    if mode == "color":
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        l = normalize_illumination(l)
        l = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(l)
        sharp = cv2.GaussianBlur(l, (0, 0), 1.2)
        l = cv2.addWeighted(l, 1.25, sharp, -0.25, 0)
        return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = normalize_illumination(gray)
    if mode == "bw":
        gray = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY, 35, 18)
        return cv2.medianBlur(gray, 3)
    gray = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(gray)
    sharp = cv2.GaussianBlur(gray, (0, 0), 1.2)
    return cv2.addWeighted(gray, 1.25, sharp, -0.25, 0)


def apply_mode(img: np.ndarray, mode: str) -> np.ndarray:
    """Converte para o modo pedido sem realce (usado com --no-enhance)."""
    if mode == "color":
        return img
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if mode == "bw":
        gray = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY, 35, 18)
        return cv2.medianBlur(gray, 3)
    return gray


def trim(img: np.ndarray, px: int) -> np.ndarray:
    if px <= 0:
        return img
    h, w = img.shape[:2]
    px = min(px, h // 4, w // 4)
    return img[px:h - px, px:w - px]


def parse_points(s: str) -> np.ndarray:
    pts = []
    for part in s.replace(";", " ").split():
        x, y = part.split(",")
        pts.append((float(x), float(y)))
    if len(pts) != 4:
        raise argparse.ArgumentTypeError("--points exige exatamente 4 pares x,y")
    return np.array(pts, dtype=np.float32)


def page_args(page: str) -> list[str]:
    if page == "original":
        return []
    if page == "A4":
        return ["--pagesize", "A4", "--fit", "into", "--auto-orient", "--border", "8mm"]
    if re.fullmatch(r"\d+(\.\d+)?x\d+(\.\d+)?", page):
        return ["--pagesize", page + "mm", "--fit", "into", "--auto-orient", "--border", "5mm"]
    raise SystemExit(f"Erro: --page invalido: {page} (use A4, original ou LARGxALT em mm)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Recorta, endireita e junta fotos de documentos em PDF.")
    ap.add_argument("images", nargs="+", help="imagens de entrada (jpg/png/webp...)")
    ap.add_argument("--output", "-o", help="PDF de saida (padrao: docscan.pdf ao lado da 1a imagem)")
    ap.add_argument("--mode", choices=MODES, default="gray", help="tratamento: gray (padrao), color ou bw")
    ap.add_argument("--rotate", default="auto", choices=["auto", "0", "90", "180", "270"],
                    help="graus ANTI-horarios para orientar (padrao: auto via tesseract)")
    ap.add_argument("--page", default="A4", help="A4 (padrao), original ou LARGxALT em mm")
    ap.add_argument("--no-enhance", action="store_true", help="nao aplicar realce de iluminacao/contraste")
    ap.add_argument("--trim", type=int, default=0, help="recorte extra em px em cada borda apos a correcao")
    ap.add_argument("--points", type=parse_points, help='cantos manuais: "x1,y1;x2,y2;x3,y3;x4,y4"')
    ap.add_argument("--debug-dir", help="salva paginas intermediarias em PNG nessa pasta")
    args = ap.parse_args()

    inputs = [Path(p).expanduser() for p in args.images]
    for p in inputs:
        if not p.is_file():
            raise SystemExit(f"Erro: arquivo nao encontrado: {p}")
    out_pdf = Path(args.output).expanduser() if args.output else inputs[0].with_name("docscan.pdf")
    if out_pdf.suffix.lower() != ".pdf":
        out_pdf = out_pdf.with_suffix(".pdf")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    for p in inputs:
        if out_pdf.resolve() == p.resolve():
            raise SystemExit("Erro: a saida nao pode sobrescrever uma imagem de entrada.")

    base_tmp = "/tmp/opencode" if os.path.isdir("/tmp/opencode") else None
    tmpdir = Path(tempfile.mkdtemp(prefix="docscan_", dir=base_tmp))
    debug_dir = Path(args.debug_dir).expanduser() if args.debug_dir else None
    if debug_dir:
        debug_dir.mkdir(parents=True, exist_ok=True)
    page_files: list[str] = []
    try:
        for i, src in enumerate(inputs, 1):
            img = imread(src)
            if args.points is not None:
                pts, method = args.points, "manual"
            else:
                pts, method = find_document(img)
            wx, wy = img.shape[1], img.shape[0]
            warped = warp_document(img, pts)

            if args.rotate == "auto":
                osd = osd_angle(warped)
                if osd is None:
                    ccw, rot_note = 0, "auto (OSD indisponivel; mantido)"
                else:
                    deg, conf = osd
                    if deg == 0 or conf >= 0.3:
                        ccw, rot_note = deg, f"auto (OSD: {deg} anti-horario, conf {conf:.2f})"
                    else:
                        ccw, rot_note = 0, f"auto (OSD incerto: {deg}, conf {conf:.2f}; mantido)"
            else:
                ccw, rot_note = int(args.rotate) % 360, f"manual {args.rotate} anti-horario"
            page = rotate_ccw(warped, ccw)
            page = trim(page, args.trim)
            if args.no_enhance:
                page = apply_mode(page, args.mode)
            else:
                page = enhance(page, args.mode)

            png_path = tmpdir / f"page_{i:03d}.png"
            jpg_path = tmpdir / f"page_{i:03d}.jpg"
            cv2.imwrite(str(png_path), page)
            cv2.imwrite(str(jpg_path), page, [cv2.IMWRITE_JPEG_QUALITY, 95])
            page_files.append(str(jpg_path))
            if debug_dir:
                shutil.copyfile(png_path, debug_dir / f"page_{i:03d}.png")

            print(f"[{i}/{len(inputs)}] {src.name}: {wx}x{wy}, metodo={method}, "
                  f"cantos={np.round(pts).astype(int).tolist()}, rotacao={rot_note}, "
                  f"pagina={page.shape[1]}x{page.shape[0]}")

        cmd = ["img2pdf", "-o", str(out_pdf)] + page_args(args.page) + page_files
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(res.stderr, file=sys.stderr)
            raise SystemExit(f"Erro: img2pdf falhou (codigo {res.returncode}).")
        if res.stderr.strip():
            print(res.stderr.strip(), file=sys.stderr)

        try:
            info = subprocess.run(["pdfinfo", str(out_pdf)], capture_output=True, text=True, timeout=30)
            for line in info.stdout.splitlines():
                if line.startswith(("Pages:", "Page size:")):
                    print("PDF:", line)
        except Exception:
            pass
        print(f"OK: {out_pdf}")
        return 0
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
