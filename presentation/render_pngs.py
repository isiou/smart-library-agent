# PDF -> PNG（pymupdf），150dpi
import sys

import fitz

pdf, outdir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
doc = fitz.open(pdf)
for i, page in enumerate(doc, 1):
    pix = page.get_pixmap(dpi=150)
    pix.save(f"{outdir}/{prefix}-{i:02d}.png")
print(f"rendered {len(doc)} pages -> {outdir}/{prefix}-NN.png")
