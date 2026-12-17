"""Đọc và làm sạch log CI của mọi nền tảng; dựng bản rút gọn có đánh số dòng cho Claude gán nhãn.

Chỉ dùng thao tác không phụ thuộc công cụ build: bỏ mã màu ANSI, bỏ mốc giờ đầu dòng, gộp dòng lặp.
"""
import gzip
import re
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[=>()][A-Z0-9]?|\x08")
STAMP = re.compile(r"^\ufeff?\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?\]?\s?(?:\d\d[OE][+ ]?)?")
ERR = re.compile(r"error|fail|fatal|exception|panic|traceback|cannot|could not|unable|not found|denied|refused|timed? ?out|"
                 r"killed|undefined|unresolved|invalid|missing|mismatch|abort|segfault|no such|✗|✖|×|❌|npm ERR|not ok|"
                 r"violation|expected|exit(?:ed)? (?:code|status|with)", re.I)
MAX_LINE = 400


def read(path) -> str:
    p = Path(path)
    b = gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    return b.decode("utf-8", "replace")


def clean(text: str) -> list[str]:
    """Danh sách dòng sạch; số dòng (từ 1) trong toàn dự án là chỉ số của danh sách này."""
    out = []
    for line in re.split(r"\r?\n", text):
        line = line.rstrip("\r").split("\r")[-1]       # thanh tiến trình: giữ trạng thái cuối
        line = STAMP.sub("", ANSI.sub("", line)).rstrip()
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return out


def _cut(s: str) -> str:
    return s if len(s) <= MAX_LINE else s[:MAX_LINE * 3 // 4] + " … " + s[-MAX_LINE // 4:]


def condense(lines: list[str], budget: int = 12_000) -> str:
    """Bản rút gọn có số dòng: đầu log (môi trường) + đuôi log + vùng quanh dòng nghi lỗi, ưu tiên mẫu dòng mới, muộn."""
    n, keep, used = len(lines), {}, 0

    def add(i: int) -> bool:
        nonlocal used
        if not 0 <= i < n or i in keep or not lines[i].strip():
            return True
        s = _cut(lines[i])
        if used + len(s) + 7 > budget:
            return False
        keep[i] = s
        used += len(s) + 7
        return True

    for i in range(min(12, n)):
        add(i)
    i = n - 1
    while i >= 0 and used < budget * 0.45 and add(i):
        i -= 1
    seen, hits = {}, []
    for i, l in enumerate(lines):
        if ERR.search(l):
            key = re.sub(r"[\d\W_]+", " ", l)[:80]
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= 2:
                hits.append(i)
    half = hits[:len(hits) // 4] + hits[len(hits) // 4:][::-1]   # phần muộn trước, rồi phần sớm
    for h in (hits[len(hits) // 4:][::-1] + hits[:len(hits) // 4]) if hits else half:
        if not all(add(j) for j in range(h - 2, h + 5)):
            break
    out, prev = [], -1
    for i in sorted(keep):
        if i != prev + 1 and prev >= 0:
            out.append(f"  … ({i - prev - 1} lines)")
        out.append(f"{i + 1}| {keep[i]}")
        prev = i
    return "\n".join(out)
