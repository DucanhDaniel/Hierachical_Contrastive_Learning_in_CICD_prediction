"""Bộ test agent mở rộng + ablation (09/12/2026, góp ý GVHD trên báo cáo tuần 11).

Bộ lỗi: 45 lỗi cũ (bench_extract.cases) + lỗi bổ sung cho các loại còn thiếu (bench_more.cases).
Cách đưa đầu vào (cùng agent Claude Code chỉ đọc, cùng repo ở commit lỗi):
  A  log đầy đủ                                   (bench_agent)
  E  đoạn mô hình chọn: nhãn + 5 dòng nguyên nhân ±5 dòng + diff PR (đề xuất)
  G  đối chứng: nhãn + 5 dòng cuối khớp error/fail/exception ±5 dòng
  H  baseline LogDx-CI: grep từ khoá lỗi (3 dòng trước / 8 dòng sau), quá 120k token thì 200 dòng cuối (bench_hybrid)
  L  ablation: E bỏ nhãn của mô hình (giữ nguyên các dòng đã chọn)
  D  ablation: E bỏ diff của PR (_ci/pr.diff)
45 lỗi cũ đã có A/E/G (17/11) và H (25/11) -> chỉ chạy L, D. Lỗi bổ sung chạy đủ 6 cách.
Lời dặn agent cố định bằng bản 17/11 (TASK_V1, SCHEMA_V1: trước khi thêm `edits`, `fault`) để so được với A/E/G cũ.
Chấm: LLM chấm cả 6 bài của một lỗi trong một lượt, thứ tự xáo (seed 2), đối chiếu bản sửa thật.

    python scripts/analysis/bench_ablate.py run [--only-new] | judge | score
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import bench_agent as B  # noqa: E402
import bench_hybrid as H  # noqa: E402
import bench_more as M  # noqa: E402
from bench_extract import OUT, cases as cases45  # noqa: E402
from project3.demo.agent import MAX_TURNS, MODEL, WS, claude_bin, clone, pr_diff, rm  # noqa: E402

AG, JD = OUT / "agent_ablate", OUT / "judge6"
CONDS6, L6 = ("A", "E", "G", "H", "L", "D"), "UVWXYZ"
TASK_V1 = ("Read the failure description from standard input and investigate the repository in the current directory "
           "(checked out at the failing commit, no git history). `_ci/pr.diff` holds the changes introduced by the pull "
           "request (or the pushed commit). Paths must be relative to the repository root. Do not modify any file. In "
           "`suggested_fix`, describe the concrete change that fixes the failure (which file and line, what to replace "
           "with what; include a short code snippet when it helps), or say why no code change is needed.")
TASK_V1_NODIFF = TASK_V1.replace(" `_ci/pr.diff` holds the changes introduced by the pull request (or the pushed "
                                 "commit).", "")
SCHEMA_V1 = {"type": "object", "properties": {
    "needs_code_change": {"type": "boolean"},
    "suspects": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {
        "path": {"type": "string"}, "line": {"type": ["integer", "null"]}, "reason": {"type": "string"}},
        "required": ["path", "line", "reason"], "additionalProperties": False}},
    "root_cause": {"type": "string"}, "suggested_fix": {"type": "string"}, "confidence": {"type": "number"}},
    "required": ["needs_code_change", "suspects", "root_cause", "suggested_fix", "confidence"],
    "additionalProperties": False}
assert TASK_V1_NODIFF != TASK_V1


def all_cases():
    for c in cases45():
        yield c, OUT / "pred" / f"{c['case']}.json"
    for c in M.cases():
        yield c, M.MORE / "pred" / f"{c['case']}.json"


def no_label(agent_in: str) -> str:
    """E bỏ nhãn: bỏ câu nhắc bộ phân loại và dòng 'Predicted error category ...'; các dòng được chọn giữ nguyên."""
    s = agent_in.replace("An automatic classifier predicted the error category below and selected the log lines most "
                         "likely to show the cause", "An automatic model selected the log lines most likely to show the "
                         "cause")
    s2 = "\n".join(x for x in s.split("\n") if not x.startswith("Predicted error category:"))
    assert s2 != agent_in and "Predicted error category" not in s2, "khuôn prompt E đã đổi"
    return s2.replace("\n\n\n", "\n\n")


def prompts(c: dict, p: dict) -> dict:
    o = p["o"]
    pr = B.prompts(c, o, p["agent_in"])  # A, E, G
    ex, how = H.hybrid(c["log"])
    pr["H"] = H.PROMPT.format(event=o.get("event") or "unknown", repo=c["repo"], sha=o["head_sha"],
                              jobs=", ".join(o["failed_jobs"]), steps=o["failed_steps"] or "unknown", how=how, excerpt=ex)
    pr["L"] = no_label(p["agent_in"])
    pr["D"] = p["agent_in"]
    return pr


def run(only_new: bool = False) -> None:
    from project3.crawl.github import GitHub, load_token
    gh = GitHub(load_token())
    AG.mkdir(parents=True, exist_ok=True)
    for c, pf in all_cases():
        new = c["src"] == "Đề tài"
        if only_new and not new:
            continue
        if not pf.exists():
            continue
        conds = CONDS6 if new else ("L", "D")
        todo = [k for k in conds if not (AG / f"{c['case']}_{k}.json").exists()]
        if not todo:
            continue
        p = json.loads(pf.read_text(encoding="utf-8"))
        if not p.get("agent_in"):
            print(c["case"], "mô hình không trả đoạn log, bỏ", flush=True)
            continue
        pr, o = prompts(c, p), p["o"]
        ws = WS / str(c["run_id"])
        try:
            t0 = time.time()
            clone(c["repo"], o["head_sha"], ws)
            (ws / "_ci").mkdir()
            diff = pr_diff(gh, c["repo"], o["head_sha"], o.get("event", ""))
            clone_s = time.time() - t0
        except Exception as e:  # noqa: BLE001
            print(c["case"], "clone lỗi:", str(e)[:200], flush=True)
            rm(ws) if ws.exists() else None
            continue
        for k in todo:
            log, dff = ws / "_ci" / "log.txt", ws / "_ci" / "pr.diff"
            log.unlink(missing_ok=True)
            dff.unlink(missing_ok=True)
            if k == "A":
                log.write_text(c["log"].lstrip("﻿")[-B.LOG_BYTES:], encoding="utf-8")
            if k != "D":
                dff.write_text(diff, encoding="utf-8")
            cmd = [claude_bin(), "-p", TASK_V1_NODIFF if k == "D" else TASK_V1, "--output-format", "json",
                   "--json-schema", json.dumps(SCHEMA_V1), "--model", MODEL, "--tools", "Read,Grep,Glob",
                   "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
                   "--no-session-persistence", "--max-turns", str(MAX_TURNS), "--max-budget-usd", "4"]
            t1 = time.time()
            r = subprocess.run(cmd, cwd=ws, input=pr[k], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=3600)
            if "hit your" in (r.stdout + r.stderr).lower():
                rm(ws)
                sys.exit("hết hạn mức gói Claude, dừng")
            rec = {"case": c["case"], "cond": k, "seconds": round(time.time() - t1, 1), "clone_s": round(clone_s, 1),
                   "returncode": r.returncode, "stderr": r.stderr[-1500:], "prompt_chars": len(pr[k])}
            try:
                rec["out"] = json.loads(r.stdout)
            except json.JSONDecodeError:
                rec["raw"] = r.stdout[-3000:]
            (AG / f"{c['case']}_{k}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
            oo = rec.get("out", {})
            print(c["case"], k, f"{rec['seconds']:.0f}s", f"${oo.get('total_cost_usd', float('nan')):.2f}",
                  "lỗi" if r.returncode or oo.get("is_error") else "", flush=True)
        rm(ws)


def files(c: dict) -> dict:
    """Bài của 6 cách cho một lỗi (cũ: A/E/G ở bench/agent, H ở agent_hybrid; còn lại ở agent_ablate)."""
    old = {"A": B.AG, "E": B.AG, "G": B.AG, "H": H.AG} if c["src"] != "Đề tài" else {}
    return {k: old.get(k, AG) / f"{c['case']}_{k}.json" for k in CONDS6}


def judge() -> None:
    JD.mkdir(parents=True, exist_ok=True)
    sch = B.judge_schema()
    sch["properties"]["verdicts"].update(minItems=6, maxItems=6)
    sch["properties"]["verdicts"]["items"]["properties"]["answer"]["enum"] = list(L6)
    rng = np.random.default_rng(2)
    for c, _ in all_cases():
        perm = [str(x) for x in rng.permutation(list(CONDS6))]
        fs, out = files(c), JD / f"{c['case']}.json"
        if out.exists() or not all(f.exists() for f in fs.values()):
            continue
        a = {k: json.dumps(B.ans(json.loads(f.read_text(encoding="utf-8"))), ensure_ascii=False, indent=1)
             for k, f in fs.items()}
        ref = M.reference(c) if c["src"] == "Đề tài" else B.reference(c)
        body = (f"===== CI FAILURE LOG (last part) =====\n{c['log'][-B.JUDGE_LOG_CHARS:]}\n\n===== REFERENCE =====\n"
                f"{ref}\n" + "".join(f"\n===== ANALYSIS {L} =====\n{a[k]}\n" for L, k in zip(L6, perm)))
        cmd = [claude_bin(), "-p", B.JUDGE.format(n="six", letters="U, V, W, X, Y and Z"), "--output-format", "json",
               "--json-schema", json.dumps(sch), "--model", MODEL, "--tools", "", "--strict-mcp-config",
               "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence", "--max-turns", "3"]
        cwd = OUT / "judge_cwd"
        cwd.mkdir(exist_ok=True)
        r = subprocess.run(cmd, cwd=cwd, input=body, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=1800)
        if "hit your" in (r.stdout + r.stderr).lower():
            sys.exit("hết hạn mức gói Claude, dừng")
        rec = {"case": c["case"], "order": perm}
        try:
            rec["out"] = json.loads(r.stdout)
        except json.JSONDecodeError:
            rec["raw"] = r.stdout[-3000:]
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        so = (rec.get("out") or {}).get("structured_output") or {}
        print(c["case"], [(dict(zip(L6, perm))[v["answer"]], v["root_cause"][:4]) for v in so.get("verdicts", [])],
              f"${(rec.get('out') or {}).get('total_cost_usd', 0):.2f}", flush=True)


def score() -> None:
    rows = []
    for c, pf in all_cases():
        if not pf.exists():
            continue
        p = json.loads(pf.read_text(encoding="utf-8"))
        o = p["o"]
        rule = (o.get("rule") or {}).get("leaf") or None
        jf = JD / f"{c['case']}.json"
        jr = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
        so = (jr.get("out") or {}).get("structured_output") or {}
        verd = {dict(zip(L6, jr["order"]))[v["answer"]]: v for v in so.get("verdicts", [])} if jr else {}
        gt = {x.replace("\\", "/") for x in c["fix_files"]}
        m = lambda q: q in gt or any(g.endswith("/" + q) or q.endswith("/" + g) for g in gt)
        for k, f in files(c).items():
            if not f.exists():
                continue
            rec = json.loads(f.read_text(encoding="utf-8"))
            a, oo = B.ans(rec), rec.get("out") or {}
            sus = [s["path"].replace("\\", "/").removeprefix("./") for s in a.get("suspects", [])]
            u = oo.get("usage", {})
            v = verd.get(k, {})
            rows.append(dict(case=c["case"], src=c["src"], cond=k, leaf_model=o["pred"]["leaf"],
                             leaf_rule=c.get("leaf_rule") or rule, ok=bool(a), has_gt=bool(gt),
                             top1=(bool(sus) and m(sus[0])) if gt else np.nan,
                             top3=any(m(x) for x in sus[:3]) if gt else np.nan,
                             needs_code=a.get("needs_code_change"),
                             in_tok=u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                             + u.get("cache_creation_input_tokens", 0), out_tok=u.get("output_tokens", 0),
                             turns=oo.get("num_turns"), usd=oo.get("total_cost_usd"), seconds=rec["seconds"],
                             judge=v.get("root_cause"), reason=v.get("reason"),
                             fix_ok=so.get("fix_addresses_failure"), kind=so.get("failure_kind")))
    d = pd.DataFrame(rows)
    d.to_csv(OUT / "agent_scores_judge6.csv", index=False)
    pd.set_option("display.width", 250)
    print("số lỗi:", d.case.nunique(), "| đã chấm:", d.dropna(subset=["judge"]).case.nunique())
    print(pd.crosstab(d.cond, d.judge).to_string())
    print(d.groupby("cond")[["top1", "top3", "in_tok", "seconds", "usd"]].mean().round(3).to_string())
    print("trung vị token:", d.groupby("cond").in_tok.median().to_dict())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1]
    if cmd == "run":
        run("--only-new" in sys.argv)
    else:
        {"judge": judge, "score": score}[cmd]()
