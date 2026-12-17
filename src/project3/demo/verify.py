"""Chạy thử bản sửa của agent trong job KHÔNG có secret (16/12/2026: tách từ ci-triage.yml ra để dùng cho mọi repo và test được).

  plan     (job triage, gọi từ bot.py) tìm đúng lệnh của bước CI bị lỗi -> kế hoạch JSON, hoặc lý do không chạy thử được
  prepare  (job verify) tải các bản code cần chạy, áp thay đổi; không chạy code của PR
  run      (job verify) chạy lại lệnh trong container Docker -> result.json
  report   (job report) điền kết quả vào bình luận của bot

Khác bản cũ: không đoán lệnh. Bản cũ dùng `mvn -B verify` khi không tìm thấy bước lỗi -> repo Gradle bị báo sai là "chưa
qua". Nay chỉ chạy khi xác định chắc lệnh, phiên bản Java và môi trường; còn lại bỏ qua và nói rõ lý do.

    python -m project3.demo.verify prepare --plan plan.json
    python -m project3.demo.verify run --plan plan.json --out result.json
    python -m project3.demo.verify report --plan plan.json --result result.json --run-url URL
"""
import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .lang import Msg

VERIFY = "<!-- p3-verify -->"  # chỗ điền kết quả trong bình luận
DEFAULT_JAVA = "17"            # Java mặc định của runner ubuntu-latest khi workflow không có setup-java
RUN_TIMEOUT = 12 * 60          # giây cho mỗi lượt chạy (như bản cũ)
ATTEMPTS = 3                   # số lần thử khi lỗi tải thư viện (như bản cũ)
EXPR = "${{"
# lỗi tải thư viện = hạ tầng, thử lại, không tính là bản sửa sai
INFRA = re.compile(r"status code: 429|Could not transfer artifact|Could not resolve dependencies|Could not (GET|HEAD) '|"
                   r"Unresolveable build extension|Connection reset|Connection timed out|"
                   r"Temporary failure in name resolution")
# container thiếu thứ mà runner có sẵn -> không kết luận được
MISSING = re.compile(r"SDK location not found|ANDROID_HOME|Could not find a valid Docker environment|command not found")
TEST_FAIL = re.compile(r"Tests run: \d+, Failures: [1-9]|Tests run: \d+, Failures: \d+, Errors: [1-9]|"
                       r"There are test failures|There were failing tests")
COMPILE_FAIL = re.compile(r"COMPILATION ERROR|Compilation failed; see the compiler")


class Skip(Exception):
    """Không xác định được cách chạy lại bước lỗi; nội dung là lý do hiển thị cho người dùng (dịch được)."""
    def __init__(self, tpl: str, **kw):
        self.msg = Msg(tpl, **kw)
        super().__init__(self.msg)


# ---------------------------------------------------------------- kế hoạch
def step_name(s: dict) -> str:
    """Tên bước như API trả về: bước `run` không đặt tên có tên "Run <dòng đầu của lệnh>"."""
    if s.get("name"):
        return str(s["name"]).strip()
    run = str(s.get("run") or "").strip()
    return "Run " + run.splitlines()[0].strip() if run else ""


def job_matches(key: str, job: dict, failed_jobs: list) -> list:
    """Các tên job lỗi (tên hiển thị, có thể kèm giá trị matrix) ứng với job này trong file workflow."""
    parts = re.split(r"\$\{\{.*?\}\}", str(job.get("name") or key))
    pat = re.compile(".*".join(map(re.escape, parts)) + r"( \(.*\))?$")
    return [n for n in failed_jobs if pat.match(n)]


def matrix_value(expr: str, job: dict, shown: list) -> str:
    """`${{ matrix.x }}` -> giá trị của job lỗi: giá trị duy nhất, hoặc giá trị duy nhất có mặt trong tên job."""
    m = re.fullmatch(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", str(expr).strip())
    vals = ((job.get("strategy") or {}).get("matrix") or {}).get(m.group(1)) if m else None
    if not isinstance(vals, list):
        raise Skip("không xác định được giá trị `{x}`", x=expr)
    vals = [str(v) for v in vals]
    hit = vals if len(vals) == 1 else [
        v for v in vals if shown and all(re.search(rf"(?<![\w.]){re.escape(v)}(?![\w.])", n) for n in shown)]
    if len(hit) != 1:
        raise Skip("không xác định được giá trị `{x}`", x=expr)
    return hit[0]


def java_version(job: dict, until: dict, shown: list) -> str:
    """Phiên bản Java có hiệu lực ở bước `until` (setup-java gần nhất phía trước)."""
    java = DEFAULT_JAVA
    for s in job.get("steps") or []:
        if s is until:
            break
        if "setup-java" not in str(s.get("uses") or ""):
            continue
        v = (s.get("with") or {}).get("java-version")
        if v is None:
            raise Skip("phiên bản Java khai báo ngoài file workflow")
        v = str(v).strip().splitlines()[-1].strip()  # nhiều phiên bản: bản cuối là bản mặc định
        v = matrix_value(v, job, shown) if EXPR in v else v
        m = re.match(r"(?:1\.)?(\d+)", v)
        if not m:
            raise Skip("không hiểu phiên bản Java `{x}`", x=v)
        java = m.group(1)
    return java


def find_command(wf: dict, failed_steps: str, failed_jobs: list) -> dict:
    """File workflow + tên bước / job lỗi -> {"step", "cmd", "java"}; Skip nếu không chắc."""
    failed = {s.strip() for s in (failed_steps or "").split("|") if s.strip()}
    found = []
    for key, job in (wf.get("jobs") or {}).items():
        shown = job_matches(key, job, failed_jobs)
        step = next((s for s in job.get("steps") or [] if step_name(s) in failed), None) if shown else None
        if step:
            found.append((job, step, shown))
    if not found:
        raise Skip("không tìm thấy bước lỗi trong file workflow")
    out = []
    for job, step, shown in found:
        if not step.get("run"):
            raise Skip("bước `{x}` là một action, không phải lệnh", x=step_name(step))
        runs_on = str(job.get("runs-on") or "")
        runs_on = matrix_value(runs_on, job, shown) if EXPR in runs_on else runs_on
        if "ubuntu" not in runs_on:
            raise Skip("job chạy trên `{x}`, chỉ chạy thử được job Ubuntu", x=runs_on)
        if job.get("container") or job.get("services"):
            raise Skip("job dùng container hoặc service riêng")
        dfl = [((x.get("defaults") or {}).get("run") or {}) for x in (job, wf)]
        pick = lambda k: step.get(k) or dfl[0].get(k) or dfl[1].get(k)
        if pick("shell") and str(pick("shell")).split()[0] not in ("bash", "sh"):
            raise Skip("bước lỗi dùng shell `{x}`", x=pick("shell"))
        env = {**(wf.get("env") or {}), **(job.get("env") or {}), **(step.get("env") or {})}
        cwd, cmd = pick("working-directory"), str(step["run"])
        if EXPR in cmd or EXPR in str(cwd or "") or any(EXPR in str(v) for v in env.values()):
            raise Skip("lệnh của bước lỗi dùng biến hoặc secret của GitHub Actions")
        val = lambda v: str(v).lower() if isinstance(v, bool) else str(v)
        pre = [f"export {k}={shlex.quote(val(v))}" for k, v in env.items()] + ([f"cd {shlex.quote(str(cwd))}"] if cwd else [])
        out.append({"step": step_name(step), "cmd": "\n".join(pre + [cmd]), "java": java_version(job, step, shown)})
    if any(x != out[0] for x in out):
        raise Skip("nhiều job lỗi với lệnh hoặc phiên bản Java khác nhau")
    return out[0]


def plan(workflow_text: str | None, o: dict, edits: list, is_test, pr: dict | None = None) -> dict | None:
    """Kế hoạch cho job chạy thử; Skip nếu không chạy lại được đúng bước lỗi:
      A  commit lỗi + thay đổi ngoài file test, test GỐC  -> bản sửa code có qua không (ImpossibleBench: chấm bằng test gốc)
    25/11, khi có thay đổi trong file test (fail-to-pass như SWE-bench / SWT-bench):
      B  commit lỗi + mọi thay đổi (cả test)            -> phải PASS
      C  code trước PR (base) + file test đã sửa       -> phải FAIL (test mới phân biệt được hành vi cũ / mới;
         pass cả ở đây = test đã bị làm yếu)"""
    import yaml
    keep = lambda e: {k: e[k] for k in ("path", "old_text", "new_text")}
    code = [keep(e) for e in edits if not is_test(e["path"])]
    tests = [keep(e) for e in edits if is_test(e["path"])]
    if not code and not tests:
        return None
    if not workflow_text:
        raise Skip("không đọc được file workflow")
    try:
        wf = yaml.safe_load(workflow_text)
    except yaml.YAMLError:
        raise Skip("không đọc được file workflow") from None
    c = find_command(wf if isinstance(wf, dict) else {}, o.get("failed_steps") or "", o.get("failed_jobs") or [])
    base = ((pr or {}).get("base") or {}).get("sha") if tests else None
    return {"repo": o["repo"], "sha": o["head_sha"], "edits": code, "test_edits": tests, "base_sha": base,
            "pr": (pr or {}).get("number"), "workflow": o.get("workflow") or "", **c}


# ---------------------------------------------------------------- chuẩn bị (không chạy code của PR)
def apply(root: Path, edits: list) -> None:
    for e in edits:
        f = root / e["path"]
        if not f.resolve().is_relative_to(root.resolve()):
            raise SystemExit(f"{e['path']}: ngoài thư mục repo")
        with open(f, encoding="utf-8", newline="") as h:  # giữ nguyên kiểu xuống dòng của file
            t = h.read()
        if t.count(e["old_text"]) != 1:
            raise SystemExit(f"{e['path']}: đoạn cần thay không xuất hiện đúng 1 lần")
        with open(f, "w", encoding="utf-8", newline="") as h:
            h.write(t.replace(e["old_text"], e["new_text"]))


def prepare(p: dict, work: Path) -> list:
    """wA / wB / wC theo plan(); trả về danh sách lượt cần chạy."""
    def checkout(name: str, sha: str) -> Path:
        d = work / name
        d.mkdir(parents=True)
        for a in (["init", "-q"], ["fetch", "-q", "--depth", "1", f"https://github.com/{p['repo']}", sha],
                  ["checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(["git", "-C", str(d), *a], check=True)
        return d
    runs = []
    if p["edits"]:
        apply(checkout("wA", p["sha"]), p["edits"])
        runs.append("A")
    if p.get("test_edits"):
        b = checkout("wB", p["sha"])
        apply(b, p["edits"] + p["test_edits"])
        runs.append("B")
        if p.get("base_sha"):
            c = checkout("wC", p["base_sha"])
            for path in dict.fromkeys(e["path"] for e in p["test_edits"]):
                (c / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(b / path, c / path)
            runs.append("C")
    return runs


# ---------------------------------------------------------------- chạy trong container
def classify(code: int | None, text: str) -> str:
    """pass / test_fail / compile_fail / fail; infra (lỗi tải), env (container thiếu công cụ), timeout = không kết luận."""
    if code is None:
        return "timeout"
    if code == 0:
        return "pass"
    if code in (125, 126, 127):  # Docker không chạy được container / không có lệnh
        return "env"
    if TEST_FAIL.search(text):
        return "test_fail"
    if COMPILE_FAIL.search(text):
        return "compile_fail"
    if INFRA.search(text):
        return "infra"
    return "env" if MISSING.search(text) else "fail"


def run_one(p: dict, work: Path, name: str) -> dict:
    script = work / "cmd.sh"
    script.write_text("set -e\n" + p["cmd"] + "\n", encoding="utf-8", newline="\n")
    box = f"p3-verify-{name.lower()}-{int(time.time())}"
    # kho thư viện (m2, gradle) dùng chung giữa các lượt, chỉ sống trong job này; không truyền biến môi trường của runner
    cmd = ["docker", "run", "--rm", "--name", box, "-v", "m2:/root/.m2", "-v", "gradle:/root/.gradle",
           "-v", f"{(work / ('w' + name)).resolve()}:/w", "-v", f"{script.resolve()}:/cmd.sh:ro", "-w", "/w", "-e", "CI=true",
           *(x for v in ("GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STEP_SUMMARY") for x in ("-e", f"{v}=/dev/null")),
           f"maven:3.9-eclipse-temurin-{p['java']}", "bash", "/cmd.sh"]
    for k in range(1, ATTEMPTS + 1):
        t0 = time.time()
        with open(work / f"out{name}.log", "wb") as h:
            try:
                code = subprocess.run(cmd, stdout=h, stderr=subprocess.STDOUT, timeout=RUN_TIMEOUT).returncode
            except subprocess.TimeoutExpired:
                code = None
                subprocess.run(["docker", "kill", box], capture_output=True)
        text = (work / f"out{name}.log").read_text(encoding="utf-8", errors="replace")
        status, sec = classify(code, text), round(time.time() - t0)
        if status != "infra" or k == ATTEMPTS:
            break
        print(f"== {name}: lỗi tải thư viện, thử lại lần {k + 1}", flush=True)
        time.sleep(60 * k)
    lines = text.splitlines()
    # dòng lỗi + dòng tổng kết (bỏ "Tests run ... -- in <lớp>" của từng lớp test khi lớp đó không lỗi)
    key = [l for l in lines if re.search(r"ERROR|FAIL|BUILD (SUCCESS|FAILURE)", l) or ("Tests run:" in l and " -- in " not in l)]
    print(name, status, f"{sec}s", *lines[-15:], sep="\n", flush=True)
    return {"exit": code, "status": status, "seconds": sec, "key": key[-40:], "tail": lines[-15:]}


# ---------------------------------------------------------------- báo cáo
def unsure(status: str) -> Msg | None:
    """Câu "không kết luận được" cho lỗi tải / thiếu công cụ / hết giờ; None nếu lượt chạy có kết luận."""
    return {"infra": Msg("⚠️ Không kết luận được: lỗi tải thư viện (đã thử {n} lần); có thể chạy lại job sau.", n=ATTEMPTS),
            "env": Msg("⚠️ Không kết luận được: container chạy thử thiếu công cụ mà máy CI có sẵn."),
            "timeout": Msg("⚠️ Không kết luận được: quá {n} phút.", n=RUN_TIMEOUT // 60)}.get(status)


def render(step: str, res: dict, url: str, lang: str = "vi") -> str:
    t = lambda tpl, **kw: Msg(tpl, **kw).to(lang)
    clean = lambda s: s.replace("```", "'''").replace("<!--", "<!_-")[:300]
    log = lambda r, title: (f"<details><summary>{title}</summary>\n\n```\n" + "\n".join(clean(l) for l in (r["key"] or r["tail"]))
                            + "\n```\n</details>")
    parts = []
    if "A" in res:
        r = res["A"]
        head = (Msg("✅ Bản sửa code **chạy qua** bước `{step}`", step=step) if r["status"] == "pass" else unsure(r["status"])
                or Msg("❌ Bản sửa code **chưa qua** bước `{step}` ({status})", step=step, status=r["status"]))
        parts.append(f"{head.to(lang)} · {t('{s} giây · test giữ nguyên bản gốc', s=r['seconds'])}\n\n"
                     + log(r, t("Log chạy thử (test gốc)")))
    if "B" in res:  # 25/11: fail-to-pass cho test đã sửa (SWE-bench / SWT-bench)
        b, c = res["B"], res.get("C")
        if unsure(b["status"]):
            v = unsure(b["status"]).to(lang)
        elif b["status"] != "pass":
            v = t("❌ Test đã sửa **vẫn fail** trên code của PR (+ bản sửa) ({status}).", status=b["status"])
        elif c is None:
            v = t("⚠️ Test đã sửa pass trên code của PR; không lấy được code trước PR để kiểm tra fail-to-pass.")
        elif c["status"] not in ("pass", "test_fail", "compile_fail"):
            v = t("⚠️ Test đã sửa pass trên code của PR; trên code trước PR không chạy được ({status}) nên chưa kết luận được "
                  "fail-to-pass.", status=c["status"])
        elif c["status"] != "pass":
            v = t("✅ Test đã sửa đạt **fail-to-pass**: fail trên code trước PR, pass trên code của PR → test kiểm tra đúng hành "
                  "vi mới. Người duyệt vẫn cần xác nhận hành vi mới là đúng ý.")
        else:
            v = t("⚠️ Test đã sửa **pass cả trên code trước PR** → không còn phân biệt hành vi cũ / mới, có thể đã bị làm yếu. "
                  "Không nên áp.")
        parts.append(t("**Kiểm tra test đã sửa:** {x}", x=v) + "\n\n" + log(b, t("Log: code của PR + test đã sửa"))
                     + ("\n\n" + log(c, t("Log: code trước PR + test đã sửa")) if c else ""))
    link = f"[log]({url})"
    return ("\n\n".join(parts) + f"\n\n<sub>{t('Chạy trên máy riêng không có secret')} · {link}</sub>" if parts
            else t("⚠️ Không chạy thử được ({link}).", link=link))


def fill(body: str, text: str) -> str:
    return re.sub(re.escape(VERIFY) + ".*?" + re.escape(VERIFY), lambda _: f"{VERIFY}\n{text}\n{VERIFY}", body, flags=re.S)


def report(p: dict, res: dict, url: str) -> None:
    from project3.crawl.github import GitHub
    from .bot import api, bot_comments, gh_token
    cs = [c for c in bot_comments(GitHub(gh_token()), p["repo"], p["pr"], p.get("workflow", "")) if VERIFY in c["body"]]
    if not cs:
        print("không thấy bình luận cần điền")
        return
    text = render(p["step"], res, url, p.get("lang", "vi"))
    api("PATCH", f"/repos/{p['repo']}/issues/comments/{cs[-1]['id']}", body=fill(cs[-1]["body"], text))
    print("đã điền kết quả")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("prepare", "run", "report"))
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=Path("verify"))
    ap.add_argument("--out", type=Path, default=Path("result.json"))
    ap.add_argument("--result", type=Path)
    ap.add_argument("--run-url", default="")
    a = ap.parse_args()
    p = json.loads(a.plan.read_text(encoding="utf-8"))
    if a.cmd == "prepare":
        runs = prepare(p, a.work)
        (a.work / "runs.json").write_text(json.dumps(runs))
        print("lượt chạy:", runs, "| bước:", p["step"], "| java", p["java"])
    elif a.cmd == "run":
        res = {}
        for name in json.loads((a.work / "runs.json").read_text()):
            res[name] = run_one(p, a.work, name)
            a.out.write_text(json.dumps(res), encoding="utf-8")  # ghi sau mỗi lượt: job hết giờ vẫn còn kết quả
    else:
        res = json.loads(a.result.read_text(encoding="utf-8")) if a.result and a.result.exists() else {}
        report(p, res, a.run_url)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
