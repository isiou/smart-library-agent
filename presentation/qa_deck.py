# PPTX 程序化 QA：文本溢出估算 / 越界 / 文本框重叠（粗检，供人工复核）
import math
import sys

from pptx import Presentation
from pptx.util import Emu

PATH = sys.argv[1]
EMU_IN = 914400.0


def is_cjk(ch):
    o = ord(ch)
    return 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or o in (0x3000,)


def run_width_pt(text, fs):
    w = 0.0
    for ch in text:
        w += fs * (1.0 if is_cjk(ch) else 0.55)
    return w


def frame_text(tf):
    return "\n".join(p.text for p in tf.paragraphs).strip()


def est_height_in(shape):
    tf = shape.text_frame
    box_w_pt = shape.width / EMU_IN * 72 - 4  # margin≈0
    total_pt = 0.0
    for p in tf.paragraphs:
        fs = 12.0
        for r in p.runs:
            if r.font.size:
                fs = r.font.size.pt
                break
        w = sum(run_width_pt(r.text, r.font.size.pt if r.font.size else fs) for r in p.runs)
        lines = max(1, math.ceil(w / box_w_pt)) if box_w_pt > 0 else 1
        total_pt += lines * fs * 1.3
    return total_pt / 72.0


prs = Presentation(PATH)
W, H = prs.slide_width / EMU_IN, prs.slide_height / EMU_IN
issues = 0
for idx, slide in enumerate(prs.slides, 1):
    texts = []
    for sh in slide.shapes:
        x, y = sh.left / EMU_IN, sh.top / EMU_IN
        w, h = sh.width / EMU_IN, sh.height / EMU_IN
        if x < -0.02 or y < -0.02 or x + w > W + 0.02 or y + h > H + 0.02:
            print(f"[S{idx}] OUT-OF-BOUNDS {sh.shape_type} x={x:.2f} y={y:.2f} w={w:.2f} h={h:.2f}")
            issues += 1
        if sh.has_text_frame and frame_text(sh.text_frame):
            texts.append((x, y, w, h, frame_text(sh.text_frame)[:18]))
            est = est_height_in(sh)
            if est > h * 1.25 + 0.06:
                print(f"[S{idx}] OVERFLOW? est={est:.2f}in box={h:.2f}in  «{frame_text(sh.text_frame)[:24]}»")
                issues += 1
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i], texts[j]
            ox = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
            oy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            if ox > 0.08 and oy > 0.08:
                print(f"[S{idx}] TEXT-OVERLAP ({ox:.2f}x{oy:.2f}in) «{a[4]}» vs «{b[4]}»")
                issues += 1
print(f"slides={len(prs.slides)}  flagged={issues}")
