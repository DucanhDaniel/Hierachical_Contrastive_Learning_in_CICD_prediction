"""Baseline rút gọn log của LogDx-CI cho agent (25/11/2026): điều kiện H = hybrid-grep-120k-tail-v2 của LogDx
(grep regex mặc định, 3 dòng trước / 8 dòng sau, gộp khoảng; nếu > 120k token (ký tự/4) thì lấy 200 dòng cuối).
Cùng 45 lỗi, cùng agent / schema / repo như bench_agent.py (A, E, G); chỉ đổi đầu vào. Chấm riêng H bằng cùng lời
dặn của giám khảo (một bài một lượt — khác A/E/G chấm chung 3 bài, xem hạn chế).

    python scripts/analysis/bench_hybrid.py run | judge | score
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bench_agent as B  # noqa: E402
from bench_extract import OUT, cases  # noqa: E402

REGEX = re.compile(r"error|failed|failure|traceback|exception|assert|panic|exit code|##\[error\]", re.I)  # LogDx
BEFORE, AFTER, TAIL, BUDGET = 3, 8, 200, 120_000
AG, JD = OUT / "agent_hybrid", OUT / "judge_hybrid"
PROMPT = B.A_PROMPT.replace(
    "The raw log of the failed job is in `_ci/log.txt` (very long logs keep only their last part).",
    "Below is an excerpt of the failed job's log ({how}).\n\n```\n{excerpt}\n```")


def hybrid(log: str) -> tuple:
    lines = log.lstrip("﻿").splitlines()
    n, rng = len(lines), []
    for i, l in enumerate(lines):
        if REGEX.search(l):
            a, b = max(0, i - BEFORE), min(n - 1, i + AFTER)
            if rng and a <= rng[-1][1] + 1:
                rng[-1][1] = max(rng[-1][1], b)
            else:
                rng.append([a, b])
    g = "\n".join("\n".join(lines[a:b + 1]) for a, b in rng)
    if g and len(g) // 4 <= BUDGET:
        return g, "grep for error keywords with 3 lines before / 8 after"
    return "\n".join(lines[-TAIL:]), "last 200 lines"


def run() -> None:
    from project3.crawl.github import GitHub, load_token
    from project3.demo.agent import MAX_TURNS, MODEL, SCHEMA, TASK, WS, claude_bin, clone, pr_diff, rm
    gh = GitHub(load_token())
    AG.mkdir(parents=True, exist_ok=True)
    for c in cases():
        pf, out = OUT / "pred" / f"{c['case']}.json", AG / f"{c['case']}_H.json"
        if not pf.exists() or out.exists():
            continue
        o = json.loads(pf.read_text(encoding="utf-8"))["o"]
        ex, how = hybrid(c["log"])
        prompt = PROMPT.format(event=o.get("event") or "unknown", repo=c["repo"], sha=o["head_sha"],
                               jobs=", ".join(o["failed_jobs"]), steps=o["failed_steps"] or "unknown", how=how,
                               excerpt=ex)
        ws = WS / str(c["run_id"])
        try:
            clone(c["repo"], o["head_sha"], ws)
            (ws / "_ci").mkdir()
            (ws / "_ci" / "pr.diff").write_text(pr_diff(gh, c["repo"], o["head_sha"], o.get("event", "")),
                                               encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            print(c["case"], "clone lỗi:", str(e)[:200], flush=True)
            rm(ws) if ws.exists() else None
            continue
        cmd = [claude_bin(), "-p", TASK, "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
               "--model", MODEL, "--tools", "Read,Grep,Glob", "--strict-mcp-config", "--setting-sources", "project",
               "--disable-slash-commands", "--no-session-persistence", "--max-turns", str(MAX_TURNS),
               "--max-budget-usd", "4"]
        t = time.time()
        r = subprocess.run(cmd, cwd=ws, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=3600)
        rec = {"case": c["case"], "cond": "H", "seconds": round(time.time() - t, 1), "returncode": r.returncode,
               "stderr": r.stderr[-1500:], "prompt_chars": len(prompt), "how": how}
        try:
            rec["out"] = json.loads(r.stdout)
        except json.JSONDecodeError:
            rec["raw"] = r.stdout[-3000:]
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(c["case"], how[:4], f"{rec['seconds']:.0f}s", (rec.get("out") or {}).get("total_cost_usd"), flush=True)
        rm(ws)
        if "hit your" in (r.stdout + r.stderr).lower():
            out.unlink()
            sys.exit("hết hạn mức gói Claude, dừng")


def judge() -> None:
    from project3.demo.agent import MODEL, claude_bin
    JD.mkdir(parents=True, exist_ok=True)
    sch = B.judge_schema()
    sch["properties"]["verdicts"].update(minItems=1, maxItems=1)
    for c in cases():
        f, out = AG / f"{c['case']}_H.json", JD / f"{c['case']}.json"
        if not f.exists() or out.exists():
            continue
        a = json.dumps(B.ans(json.loads(f.read_text(encoding="utf-8"))), ensure_ascii=False, indent=1)
        body = (f"===== CI FAILURE LOG (last part) =====\n{c['log'][-B.JUDGE_LOG_CHARS:]}\n\n===== REFERENCE =====\n"
                f"{B.reference(c)}\n\n===== ANALYSIS X =====\n{a}\n")
        cmd = [claude_bin(), "-p", B.JUDGE.format(n="one", letters="X"), "--output-format", "json",
               "--json-schema", json.dumps(sch), "--model", MODEL, "--tools", "", "--strict-mcp-config",
               "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence",
               "--max-turns", "3"]
        cwd = OUT / "judge_cwd"
        cwd.mkdir(exist_ok=True)
        r = subprocess.run(cmd, cwd=cwd, input=body, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=1800)
        rec = {"case": c["case"], "order": ["H"]}
        try:
            rec["out"] = json.loads(r.stdout)
        except json.JSONDecodeError:
            rec["raw"] = r.stdout[-3000:]
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(c["case"], (rec.get("out") or {}).get("structured_output", {}).get("verdicts"), flush=True)


def score() -> None:
    import pandas as pd
    meta, rows = {c["case"]: c for c in cases()}, []
    for f in sorted(AG.glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        c, a, o = meta[rec["case"]], B.ans(rec), rec.get("out") or {}
        gt = {x.replace("\\", "/") for x in c["fix_files"]}
        sus = [s["path"].replace("\\", "/").removeprefix("./") for s in a.get("suspects", [])]
        m = lambda p: p in gt or any(g.endswith("/" + p) or p.endswith("/" + g) for g in gt)  # như bench_agent
        u = o.get("usage", {})
        jf = JD / f"{rec['case']}.json"
        so = ((json.loads(jf.read_text(encoding="utf-8")).get("out") or {}).get("structured_output") or {}) \
            if jf.exists() else {}
        v = (so.get("verdicts") or [{}])[0]
        rows.append(dict(case=rec["case"], src=c["src"], cond="H", ok=bool(a), top1=bool(sus) and m(sus[0]),
                         top3=any(m(x) for x in sus[:3]), in_tok=u.get("input_tokens", 0)
                         + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                         out_tok=u.get("output_tokens", 0), turns=o.get("num_turns"), usd=o.get("total_cost_usd"),
                         seconds=rec["seconds"], prompt_k=rec["prompt_chars"] / 1e3, judge=v.get("root_cause"),
                         fix_ok=so.get("fix_addresses_failure"), kind=so.get("failure_kind"), how=rec.get("how")))
    old = pd.read_csv(OUT / "agent_scores.csv")
    d = pd.concat([old, pd.DataFrame(rows)], ignore_index=True)
    d.to_csv(OUT / "agent_scores_with_h.csv", index=False)
    print(d.groupby("cond")[["top1", "top3", "in_tok", "seconds", "usd"]].mean().round(3).to_string())
    print("trung vị token:", d.groupby("cond").in_tok.median().to_dict())
    print(pd.crosstab(d.cond, d.judge).to_string())


J4, C4, L4 = OUT / "judge4", ("A", "E", "G", "H"), "WXYZ"


def judge4() -> None:
    """25/11: chấm lại A/E/G/H chung một lượt (thứ tự xáo, seed 1) để so sánh công bằng."""
    import numpy as np
    from project3.demo.agent import MODEL, claude_bin
    J4.mkdir(parents=True, exist_ok=True)
    sch = B.judge_schema()
    sch["properties"]["verdicts"].update(minItems=4, maxItems=4)
    sch["properties"]["verdicts"]["items"]["properties"]["answer"]["enum"] = list(L4)
    rng = np.random.default_rng(1)
    for c in cases():
        perm = [str(x) for x in rng.permutation(list(C4))]
        fs = {k: (AG / f"{c['case']}_H.json") if k == "H" else (B.AG / f"{c['case']}_{k}.json") for k in C4}
        out = J4 / f"{c['case']}.json"
        if out.exists() or not all(f.exists() for f in fs.values()):
            continue
        a = {k: json.dumps(B.ans(json.loads(f.read_text(encoding="utf-8"))), ensure_ascii=False, indent=1)
             for k, f in fs.items()}
        body = (f"===== CI FAILURE LOG (last part) =====\n{c['log'][-B.JUDGE_LOG_CHARS:]}\n\n===== REFERENCE =====\n"
                f"{B.reference(c)}\n" + "".join(f"\n===== ANALYSIS {L} =====\n{a[k]}\n" for L, k in zip(L4, perm)))
        cmd = [claude_bin(), "-p", B.JUDGE.format(n="four", letters="W, X, Y and Z"), "--output-format", "json",
               "--json-schema", json.dumps(sch), "--model", MODEL, "--tools", "", "--strict-mcp-config",
               "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence",
               "--max-turns", "3"]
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
        print(c["case"], [(dict(zip(L4, perm))[v["answer"]], v["root_cause"]) for v in so.get("verdicts", [])],
              flush=True)


def score4() -> None:
    import pandas as pd
    d = pd.read_csv(OUT / "agent_scores_with_h.csv").drop(columns=["judge", "fix_ok", "kind"], errors="ignore")
    j = []
    for f in sorted(J4.glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        so = (rec.get("out") or {}).get("structured_output") or {}
        mp = dict(zip(L4, rec["order"]))
        j += [dict(case=rec["case"], cond=mp[v["answer"]], judge=v["root_cause"],
                   fix_ok=so.get("fix_addresses_failure")) for v in so.get("verdicts", [])]
    d = d.merge(pd.DataFrame(j), on=["case", "cond"], how="left")
    d.to_csv(OUT / "agent_scores_judge4.csv", index=False)
    print("số lỗi đã chấm:", len(list(J4.glob("*.json"))))
    print(pd.crosstab(d.cond, d.judge).to_string())
    w = d.pivot_table(index="case", columns="cond", values="judge", aggfunc="first").eq("correct")
    for x, y in [("A", "E"), ("H", "E"), ("A", "H")]:
        print(f"{x} đúng mà {y} không: {(w[x] & ~w[y]).sum()} | ngược lại: {(w[y] & ~w[x]).sum()}")
    old = pd.read_csv(OUT / "agent_scores_with_h.csv")
    m = old.merge(d[["case", "cond", "judge"]], on=["case", "cond"], suffixes=("_cu", "_moi"))
    print("đổi so với lần chấm trước:\n", pd.crosstab(m.cond, m.judge_cu != m.judge_moi).to_string())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"run": run, "judge": judge, "score": score, "judge4": judge4, "score4": score4}[sys.argv[1]]()
