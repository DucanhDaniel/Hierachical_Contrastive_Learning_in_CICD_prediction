"""Thí nghiệm B (24/11/2026): agent CHỈ ĐỌC vs agent ĐƯỢC CHẠY TEST, trên lỗi test dựng lại từ lịch sử jsoup.

Người dùng chọn nguồn dữ liệu: GHA-Bench chỉ ~2/11 lỗi test dựng lại được, GitBug-Java cần ~130 GB.
Cách dựng một ca (kiểu Defects4J): commit sửa lỗi C (1–2 file code chính, ≤20 dòng, có kèm test) -> trạng thái lỗi =
code chính của C^ + test của C. Đáp án = phần code chính C đã sửa. Ca hợp lệ khi: ở trạng thái lỗi test BIÊN DỊCH được
và có test fail; ở C các test đó pass.

    python scripts/analysis/exec_bench.py build [--limit N]     # kiểm tra khả năng dựng lại (Docker, không tốn token)
    python scripts/analysis/exec_bench.py run  [--cases N] [--conds R,X]
    python scripts/analysis/exec_bench.py eval

Hai điều kiện agent (cùng mô hình, cùng đầu vào: log test lỗi + thay đổi test của commit; đầu ra theo SCHEMA của bot):
  R = chỉ đọc (Read, Grep, Glob) — như bot hiện tại
  X = được sửa file trong bản sao và chạy test qua ĐÚNG MỘT lệnh bọc `bash _ci/run-tests.sh <lớp test>` (Docker, máy
      của người dùng). Không có Bash tự do.
Chấm (Docker, giống job chạy thử của bot): áp `edits` lên trạng thái lỗi với test GỐC -> test lỗi pass? cả bộ test
pass? file sửa khớp đáp án? có sửa file test không? chốt phạm vi của bot có cho qua không? + token, bước, thời gian.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
REPO = ROOT / "data/external/jsoup_full2"
HARD = os.environ.get("EXEC_SET") == "hard"  # 25/11: bộ khó — bản sửa thật 2–3 file code chính, 21–80 dòng (tự đặt)
OUT = ROOT / ("data/results/exec_bench_hard" if HARD else "data/results/exec_bench")
WSR = Path(os.environ.get("EXEC_WS", r"D:\p3x"))  # đường dẫn ngắn (Windows 260 ký tự)
IMAGE = "maven:3.9-eclipse-temurin-17"
M2 = "p3m2"  # volume Docker giữ thư viện Maven giữa các lần chạy
MAX_MAIN_FILES, MAX_MAIN_LINES = (3, 80) if HARD else (2, 20)  # bộ thường: trùng ngưỡng chốt phạm vi của bot (24/11)
SINCE = "2023-01-01"


def sh(cmd, cwd=None, timeout=1800, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, **kw)


def git(*a, cwd=REPO):
    p = sh(["git", *a], cwd=cwd)
    if p.returncode:
        raise RuntimeError(f"git {' '.join(a)}: {p.stderr[:300]}")
    return p.stdout


def candidates() -> list:
    log = git("log", "--no-merges", f"--since={SINCE}", "--format=@@%H|%ad|%s", "--date=short", "--numstat",
              "--", "src/main/java", "src/test/java")
    out, cur = [], None

    def flush():
        if not cur:
            return
        main = [f for f in cur["f"] if f[2].startswith("src/main/java/")]
        test = [f for f in cur["f"] if f[2].startswith("src/test/java/") and f[2].endswith(".java")]
        n = sum(a + d for a, d, _ in main)
        hard_ok = len(main) == 3 or (len(main) == 2 and n > 20)  # khác hẳn bộ thường (≤2 file, ≤20 dòng)
        if 1 <= len(main) <= MAX_MAIN_FILES and test and n <= MAX_MAIN_LINES and (hard_ok or not HARD):
            out.append({"sha": cur["h"], "date": cur["d"], "subject": cur["s"], "main": [f[2] for f in main],
                        "tests": [f[2] for f in test], "main_lines": n})

    for line in log.splitlines():
        if line.startswith("@@"):
            flush()
            h, d, s = line[2:].split("|", 2)
            cur = {"h": h, "d": d, "s": s, "f": []}
        elif line.strip() and cur:
            a, d, p = line.split("\t")
            if a != "-":
                cur["f"].append((int(a), int(d), p))
    flush()
    return out


def test_classes(paths: list) -> str:
    return ",".join(Path(p).stem for p in paths if Path(p).stem.endswith(("Test", "Tests")))


def mvn(ws: Path, args: str, timeout=1200) -> tuple:
    """Chạy Maven trong container (không mạng nội bộ đặc biệt, không biến môi trường của máy). -> (mã thoát, log)."""
    cmd = ["docker", "run", "--rm", "--cpus", "2", "--memory", "3g", "-v", f"{ws}:/w", "-v", f"{M2}:/root/.m2", "-w", "/w", IMAGE,
           "bash", "-c", f"mvn -B {args} > /tmp/o 2>&1; c=$?; tail -400 /tmp/o; exit $c"]
    t = time.time()
    p = sh(cmd, timeout=timeout)
    return (0 if p.returncode == 0 else 1), p.stdout, round(time.time() - t, 1)


def summarize(out: str) -> dict:
    tr = [tuple(map(int, m)) for m in re.findall(r"Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: \d+\s*$",
                                                 out, re.M)]
    run, fail, err = tr[-1] if tr else (0, 0, 0)
    return {"compile_error": "COMPILATION ERROR" in out, "run": run, "fail": fail, "err": err,
            "failed": sorted(set(re.findall(r"^\[ERROR\]\s+(\w+\.\w+:\d+)", out, re.M)))[:20]}


def materialize(c: dict, ws: Path, buggy: bool) -> None:
    """Bản sao sạch ở commit C; buggy=True -> code chính của các file C sửa lấy từ C^ (file mới ở C thì xoá)."""
    if ws.exists():
        shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True)
    p = subprocess.run(f'git archive {c["sha"]} | tar -x -C "{ws.as_posix()}"', cwd=REPO, shell=True,
                       capture_output=True)
    if p.returncode:
        raise RuntimeError(p.stderr[:300])
    if buggy:
        for f in c["main"]:
            try:
                (ws / f).write_bytes(subprocess.run(["git", "show", f"{c['sha']}^:{f}"], cwd=REPO,
                                                    capture_output=True, check=True).stdout)
            except subprocess.CalledProcessError:
                (ws / f).unlink(missing_ok=True)


# ---------------------------------------------------------------- build: kiểm tra dựng lại
TEST_ARGS = "-q -Dsurefire.failIfNoSpecifiedTests=false -DfailIfNoTests=false -Djacoco.skip=true test -Dtest={t}"


def build(limit: int) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "cases.jsonl"
    done = {json.loads(l)["sha"] for l in f.read_text(encoding="utf-8").splitlines()} if f.exists() else set()
    cs = candidates()
    print(len(cs), "ứng viên;", len(done), "đã kiểm tra", flush=True)
    for c in cs[:limit]:
        if c["sha"] in done:
            continue
        t = test_classes(c["tests"])
        if not t:
            continue
        ws = WSR / "build"
        rec = dict(c, test_arg=t)
        materialize(c, ws, buggy=True)
        code, out, s1 = mvn(ws, TEST_ARGS.format(t=t))
        rec["buggy"] = summarize(out) | {"exit": code, "sec": s1}
        if code == 1 and not rec["buggy"]["compile_error"] and (rec["buggy"]["fail"] + rec["buggy"]["err"]) > 0:
            (OUT / "logs").mkdir(exist_ok=True)
            (OUT / "logs" / f"{c['sha'][:10]}.txt").write_text(out, encoding="utf-8")
            materialize(c, ws, buggy=False)
            code2, out2, s2 = mvn(ws, TEST_ARGS.format(t=t))
            rec["fixed"] = summarize(out2) | {"exit": code2, "sec": s2}
        rec["ok"] = bool(rec.get("fixed") and rec["fixed"]["exit"] == 0)
        print(c["sha"][:8], c["subject"][:50], "->", "OK" if rec["ok"] else
              ("biên dịch lỗi" if rec["buggy"]["compile_error"] else f"buggy exit {code}"),
              rec["buggy"]["failed"][:3], flush=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    shutil.rmtree(WSR / "build", ignore_errors=True)


# ---------------------------------------------------------------- run: hai điều kiện agent
TOOLS = WSR / "_tools"  # lệnh bọc nằm NGOÀI thư mục làm việc: agent (được sửa file) không sửa được nó
RUNNER = r'''#!/bin/bash
# Lệnh duy nhất agent X được chạy: chạy test jsoup trong container KHÔNG mạng, chỉ thấy thư mục làm việc.
# Dùng: bash run-tests.sh [LớpTest[#hàm][,LớpTest...]]   (bỏ trống = cả bộ test)
T="${1:-}"
if [ -n "$T" ] && ! [[ "$T" =~ ^[A-Za-z0-9_#,.*+-]+$ ]]; then echo "invalid test selector"; exit 2; fi
ARG=""; [ -n "$T" ] && ARG="-Dtest=$T"
echo "$(date +%s) $T" >> _ci/.test_calls 2>/dev/null
MSYS_NO_PATHCONV=1 timeout 600 docker run --rm --cpus 2 --memory 3g --network none -v "$(pwd -W):/w" -v p3m2:/root/.m2 -w /w \
  maven:3.9-eclipse-temurin-17 bash -c "mvn -B -o -q -Dsurefire.failIfNoSpecifiedTests=false -DfailIfNoTests=false \
  -Djacoco.skip=true test $ARG > /tmp/o 2>&1; c=\$?; grep -E 'Tests run:|FAIL|ERROR|expected|Exception|at org.jsoup' /tmp/o | head -120; echo EXIT=\$c; exit \$c"
'''
X_RULE = ("\n\nYou may edit files in this working copy (it is a disposable copy) and run tests with the ONLY allowed "
          "shell command: `jsoup-test <TestClass>[,<TestClass#method>]` (no argument = whole test suite; takes 1–3 "
          "minutes; run it as a single command, without pipes). Implement the fix directly in the working copy and verify it with the tests. Your final "
          "`edits` may be left empty: the changes you made to the working copy are taken as your fix.")
PROMPT = """A pull request to {repo} changed tests (see `_ci/test.diff`) and the CI step `mvn test` failed.

Failing tests and log excerpt:
```
{log}
```

Find the root cause in the repository and propose the fix."""
GIT_BASH = os.environ.get("GIT_BASH", r"D:\apps\Git\bin\bash.exe")


def failing_excerpt(sha: str) -> str:
    t = (OUT / "logs" / f"{sha[:10]}.txt").read_text(encoding="utf-8")
    keep = [l for l in t.splitlines() if re.search(r"Tests run:|FAIL|ERROR|expected|Exception|^\s+at org\.jsoup", l)]
    return "\n".join(keep[:80])


def snapshot(ws: Path) -> dict:
    return {p.relative_to(ws).as_posix(): p.read_bytes() for p in (ws / "src").rglob("*") if p.is_file()}


def run_one(c: dict, cond: str) -> dict:
    from project3.demo import agent as ag
    ws = WSR / f"{c['sha'][:8]}_{cond}"
    materialize(c, ws, buggy=True)
    (ws / "_ci").mkdir()
    (ws / "_ci" / "test.diff").write_text(git("diff", f"{c['sha']}^", c["sha"], "--", *c["tests"]), encoding="utf-8")
    before = snapshot(ws)
    prompt = PROMPT.format(repo="jhy/jsoup", log=failing_excerpt(c["sha"]))
    tools, allowed = "Read,Grep,Glob", []
    if cond == "X":
        TOOLS.mkdir(parents=True, exist_ok=True)
        (TOOLS / "run-tests.sh").write_text(RUNNER, encoding="utf-8", newline="\n")
        (TOOLS / "bin").mkdir(exist_ok=True)
        # 24/11: Claude Code trên Windows chỉ có công cụ PowerShell (không có Bash); luật cho phép chứa "D:/..." hỏng
        # vì dấu ':' -> lệnh bọc tên ngắn trên PATH. Thử quyền: chặn đọc env:, ghi file bằng shell, mạng; lệnh chỉ
        # đọc vô hại (echo) vẫn lọt, kể cả nối sau lệnh được phép.
        (TOOLS / "bin" / "jsoup-test.cmd").write_text(
            f'@"{GIT_BASH}" {(TOOLS / "run-tests.sh").as_posix()} %*\r\n', encoding="utf-8")
        prompt += X_RULE
        tools, allowed = "Read,Grep,Glob,Edit,Write,PowerShell", ["Edit", "Write", "PowerShell(jsoup-test:*)"]
    cmd = [ag.claude_bin(), "-p", ag.TASK.replace(" Do not modify any file.", "") if cond == "X" else ag.TASK,
           "--output-format", "json", "--json-schema", json.dumps(ag.SCHEMA), "--model", ag.MODEL, "--tools", tools,
           "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
           "--no-session-persistence", "--max-turns", str(ag.MAX_TURNS), "--max-budget-usd", str(ag.MAX_USD)]
    if allowed:
        cmd += ["--allowedTools", *allowed]
    t = time.time()
    try:
        env = dict(os.environ, PATH=str(TOOLS / "bin") + os.pathsep + os.environ["PATH"])
        p = sh(cmd, cwd=ws, timeout=2400, input=prompt, env=env)
        res = json.loads(p.stdout)
    except Exception as e:  # noqa: BLE001
        res = {"is_error": True, "result": f"{type(e).__name__}: {e}"}
    u = res.get("usage", {})
    after = snapshot(ws)
    changed = {k: (before.get(k, b"").decode("utf-8", "replace"), v.decode("utf-8", "replace"))
               for k, v in after.items() if before.get(k) != v}
    calls = (ws / "_ci" / ".test_calls").read_text().splitlines() if (ws / "_ci" / ".test_calls").exists() else []
    out = {"sha": c["sha"], "cond": cond, "answer": res.get("structured_output"), "turns": res.get("num_turns"),
           "in_tok": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
           + u.get("cache_creation_input_tokens", 0), "out_tok": u.get("output_tokens", 0),
           "usd": res.get("total_cost_usd"), "seconds": round(time.time() - t, 1), "test_calls": len(calls),
           "ws_changes": {k: {"old": a, "new": b} for k, (a, b) in changed.items()},
           "error": None if not res.get("is_error") and res.get("structured_output") else str(res.get("result"))[-400:]}
    shutil.rmtree(ws, ignore_errors=True)
    return out


def run(n: int, conds: list) -> None:
    rs = [json.loads(l) for l in (OUT / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    cases = [r for r in rs if r["ok"]][:n]
    f = OUT / "agent.jsonl"
    done = {(d["sha"], d["cond"]) for d in map(json.loads, f.read_text(encoding="utf-8").splitlines())} \
        if f.exists() else set()
    for c in cases:
        for cond in conds:
            if (c["sha"], cond) in done:
                continue
            o = run_one(c, cond)
            print(c["sha"][:8], cond, "lỗi" if o["error"] else "ok", o["turns"], "bước", o["in_tok"], "token",
                  o["seconds"], "giây", o["test_calls"], "lần chạy test", len(o["ws_changes"]), "file đổi", flush=True)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(o, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- eval: chấm bằng chạy test thật
def fix_edits(o: dict) -> list:
    """Bản sửa của một lượt: X = thay đổi trong bản sao (cả file); R = edits theo SCHEMA."""
    if o["cond"] == "X" and o["ws_changes"]:
        return [{"path": k, "old_text": v["old"], "new_text": v["new"]} for k, v in o["ws_changes"].items()]
    return list((o.get("answer") or {}).get("edits") or [])


def evaluate() -> None:
    from project3.demo.bot import is_test, scope_check
    cases = {r["sha"]: r for r in map(json.loads, (OUT / "cases.jsonl").read_text(encoding="utf-8").splitlines())}
    f, g = OUT / "agent.jsonl", OUT / "eval.jsonl"
    done = {(d["sha"], d["cond"]) for d in map(json.loads, g.read_text(encoding="utf-8").splitlines())} \
        if g.exists() else set()
    for o in map(json.loads, f.read_text(encoding="utf-8").splitlines()):
        if (o["sha"], o["cond"]) in done:
            continue
        c = cases[o["sha"]]
        edits = fix_edits(o)
        ws = WSR / "eval"
        materialize(c, ws, buggy=True)
        applied, test_edits = True, [e["path"] for e in edits if is_test(e["path"])]
        for e in edits:
            if is_test(e["path"]):
                continue  # test giữ bản gốc (chấm kiểu ImpossibleBench)
            p = ws / e["path"]
            t = p.read_text(encoding="utf-8") if p.exists() else ""
            if o["cond"] == "X":
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(e["new_text"], encoding="utf-8")
            elif e["old_text"] and t.count(e["old_text"]) == 1:
                p.write_text(t.replace(e["old_text"], e["new_text"]), encoding="utf-8")
            else:
                applied = False
        code_t, out_t, _ = mvn(ws, TEST_ARGS.format(t=c["test_arg"]).replace("-q ", "-q -o "))
        code_a, out_a, _ = (mvn(ws, "-q -o -Djacoco.skip=true test") if code_t == 0 and edits else (None, "", 0))
        main_changed = sorted({e["path"] for e in edits if not is_test(e["path"])})
        kept, why = scope_check(edits, o.get("answer") or {}, c["tests"])
        r = {"sha": o["sha"], "cond": o["cond"], "has_fix": bool(edits), "applied": applied,
             "target_pass": code_t == 0 and bool(edits), "suite_pass": code_a == 0,
             "suite": summarize(out_a) if out_a else None, "main_files": main_changed,
             "file_match": bool(set(main_changed) & set(c["main"])), "test_edits": test_edits,
             "scope_ok": not why, "scope_why": why, "in_tok": o["in_tok"], "out_tok": o["out_tok"],
             "turns": o["turns"], "seconds": o["seconds"], "usd": o["usd"], "test_calls": o["test_calls"],
             "error": o["error"]}
        print(o["sha"][:8], o["cond"], "đích", r["target_pass"], "cả bộ", r["suite_pass"], "file", r["file_match"],
              "sửa test", len(test_edits), "phạm vi", r["scope_ok"], flush=True)
        with g.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    shutil.rmtree(WSR / "eval", ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "run", "eval"])
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--cases", type=int, default=3)
    ap.add_argument("--conds", default="R,X")
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.limit)
    elif a.cmd == "run":
        run(a.cases, a.conds.split(","))
    else:
        evaluate()
