# 修复 pptxgenjs 多 run 段落产生的重复 <a:pPr>（PowerPoint 严格校验会拒绝）
import os
import re
import sys
import zipfile

src = sys.argv[1]
tmp = src + ".tmp"

pat_p = re.compile(r"<a:p(?:\s[^>]*)?>.*?</a:p>", re.S)
pat_pOpen = re.compile(r"^<a:p(?:\s[^>]*)?>")
pat_pClose = re.compile(r"</a:p>$")
pat_ppr = re.compile(r"<a:pPr(?:\s[^>]*)?/>|<a:pPr(?:\s[^>]*)?>.*?</a:pPr>", re.S)


def fix_xml(xml):
    changed = 0

    def repl(m):
        nonlocal changed
        p = m.group(0)
        inner = pat_pOpen.sub("", pat_pClose.sub("", p))
        pprs = list(pat_ppr.finditer(inner))
        if len(pprs) <= 1:
            return p
        changed += 1
        keep = pprs[0]
        out, pos = [], 0
        for pm in pprs[1:]:
            out.append(inner[pos:pm.start()])
            pos = pm.end()
        out.append(inner[pos:])
        head = pat_pOpen.search(p).group(0)
        return head + keep.group(0) + "".join(out) + "</a:p>"

    xml = pat_p.sub(repl, xml)
    return xml, changed


total = 0
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        data = zin.read(item.filename)
        if re.match(r"ppt/(slides|notesSlides)/[^/]+\.xml$", item.filename):
            xml, n = fix_xml(data.decode("utf-8"))
            total += n
            data = xml.encode("utf-8")
        zout.writestr(item, data)
os.replace(tmp, src)
print("deduped paragraphs:", total)
