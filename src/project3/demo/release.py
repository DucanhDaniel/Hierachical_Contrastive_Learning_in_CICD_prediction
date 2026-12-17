"""Xuất code của bot sang repo phát hành ci-triage-bot (16/12/2026). Code gốc chỉ sửa ở repo đề tài này.

Repo bot có hai phần:
  do script này ghi đè (đừng sửa tay bên đó): src/, configs/, bundle/, tests/
  viết tay ở repo bot: README.md, RELEASING.md, .github/workflows/, examples/, scripts/, requirements*.txt

Chỉ chép những module mà bot thật sự import (dò từ ENTRY), không chép code crawl / huấn luyện. Weight KHÔNG vào git: chép ra
dist/weights/ để đính kèm GitHub Release `weights-vN`; bundle/model.json ghi tên file + sha256 để lúc chạy kiểm tra lại.

    python -m project3.demo.release                      # -> ../ci-triage-bot
    python -m project3.demo.release --out DIR --weights-tag weights-v2
"""
import argparse
import ast
import gzip
import hashlib
import json
import shutil
import sys
from pathlib import Path

ENTRY = ["project3.demo.bot", "project3.demo.verify"]
TESTS = ["tests/test_bot.py"]
SAMPLE = 31179342930  # run mẫu để thử mô hình trước khi phát hành (kết quả lúc đánh giá: compile, dòng error TS1192)
FOLD = 3              # mô hình mặc định cho repo mới (demo.export.DEFAULT_FOLD)
WEIGHTS = {"classifier.pt": f"data/kaggle_c_weights/C_s0_fold{FOLD}.model_soft0.pt",
           "cause-lines.pt": f"data/kaggle_cause_weights/CAUSED_s0_fold{FOLD}.model_soft0.pt"}
ENCODER = {"repo": "microsoft/unixcoder-base", "revision": "5604afdc964f6c53782a6813140ade5216b99006"}  # bản ngày 16/12/2026
SRC = Path("src")


def module_file(mod: str) -> Path | None:
    p = SRC.joinpath(*mod.split("."))
    return next((f for f in (p.with_suffix(".py"), p / "__init__.py") if f.exists()), None)


def closure(entry: list) -> set:
    """Mọi file project3 cần cho các module entry, kể cả import nằm trong hàm và __init__.py của gói cha."""
    files, todo, seen = set(), list(entry), set()
    while todo:
        mod = todo.pop()
        f = module_file(mod)
        if mod in seen or not f:
            continue
        seen.add(mod)
        files.add(f)
        parts = mod.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
        pkg = parts if f.name == "__init__.py" else parts[:-1]
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                todo += [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = ".".join(pkg[:len(pkg) - n.level + 1] + ([n.module] if n.module else [])) if n.level else n.module
                todo += [base, *(f"{base}.{a.name}" for a in n.names)]
    return files


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("../ci-triage-bot"))
    ap.add_argument("--weights-tag", default="weights-v1", help="GitHub Release chứa weight")
    a = ap.parse_args()
    if a.out.resolve() == Path.cwd():
        raise SystemExit("--out phải là repo bot, không phải repo này")
    for d in ("src", "configs", "bundle", "tests"):
        shutil.rmtree(a.out / d, ignore_errors=True)
    put = lambda src, dst: (dst.parent.mkdir(parents=True, exist_ok=True), shutil.copyfile(src, dst))
    files = sorted(closure(ENTRY))
    for f in [*files, Path("configs/label_rules.json"), *map(Path, TESTS)]:
        put(f, a.out / f)
    demo, bundle = Path("data/demo_bundle"), a.out / "bundle"
    bundle.mkdir(parents=True)
    write = lambda name, x: (bundle / name).write_text(json.dumps(x, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    put(demo / "label_tree.json", bundle / "label_tree.json")
    write("norm.json", {str(FOLD): json.loads((demo / "norm.json").read_text())[str(FOLD)]})
    write("config.json", {**json.loads((demo / "config.json").read_text()), "default_fold": FOLD})
    write("repo_fold.json", {})  # bản phát hành chỉ có một mô hình
    sample = json.loads(gzip.decompress((demo / "examples" / f"{SAMPLE}.json.gz").read_bytes()))
    (a.out / "tests" / "sample_run.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
    dist, sums = a.out / "dist" / "weights", {}
    for name, src in WEIGHTS.items():
        put(Path(src), dist / name)
        sums[name] = hashlib.sha256((dist / name).read_bytes()).hexdigest()
    write("model.json", {"release": a.weights_tag, "sha256": sums, "encoder": ENCODER})
    print(f"-> {a.out.resolve()}: {len(files)} file code; weight ở {dist} (không commit)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
