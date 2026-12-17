"""Nhãn yếu: tên bước hỏng -> loại lỗi. Bảng TABLE là tự đặt; `check` đo trên run cũ (có nhãn quy tắc + tên bước), `make` gán cho log GitHub.

    python step_label.py check | make
Chỉ gán khi tên bước khớp ĐÚNG MỘT nhóm và không khớp SKIP. Log phải có dấu hiệu khớp (CONFIRM) và không có dấu hiệu rất rõ của loại khác (VETO); không đạt thì bỏ, không gán lại.
"""
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

NAMES = {"quality": "Chất lượng mã", "doc": "Tài liệu", "git": "Git", "license": "Giấy phép", "itestfailure": "Test tích hợp / giao diện",
         "testfailure": "Test đơn vị", "compile": "Biên dịch", "dependency": "Thư viện", "infra": "Môi trường CI"}
TABLE = [
    ("quality", r"lint(er|ing|s)?|eslint|prettier|clippy|rustfmt|gofmt|cargo fmt|format(ting)? check|check(ing)? (code )?(format(ting)?|style)|code[ -]?style|"
                r"flake8|ruff|black|isort|mypy|pyright|type-?check(ing|s)?|rubocop|standardrb|ameba|credo|stylelint|biome|golangci(-lint)?|staticcheck|"
                r"pre-commit|prek(-action)?|checkstyle|spotless(check)?|detekt|ktlint|swiftlint|swiftformat|phpstan|psalm|phpcs|php-cs-fixer|rector|pint|"
                r"shellcheck|hadolint|yamllint|markdownlint|actionlint|zizmor|megalinter|super-linter|hlint|fourmolu|ormolu|clang-format|clang-tidy|"
                r"spell(ing|check)?|codespell|typos|cve|trivy|gitleaks|(security|vulnerability) (audit|scan)|cargo (audit|deny)|npm audit|sonar(qube|cloud)?( scan)?|static analysis"),
    ("doc", r"(build|generate|check|make|test|render) (the )?(api )?(docs?|documentation)|docs?(umentation)? (build|generation|check)|javadoc|dokka|sphinx|mkdocs|doxygen|rustdoc|cargo doc|typedoc|"
            r"docfx|docusaurus"),
    ("license", r"licen[sc]es?( headers?)?( check)?|reuse( compliance)?( check)?"),
    ("git", r"(actions/)?checkout( (code|repo(sitory)?|pr branch|pr|branch|source( code)?))?|git (push|commit|clone|merge|rebase)|(commit|push)( (and|&) (push|commit))?( changes)?"),
    ("itestfailure", r"e2e|end[ -]to[ -]end|integration( tests?)?|acceptance( tests?)?|playwright|cypress|system tests?|smoke tests?|(browser|ui|instrumented|functional) tests?|"
                     r"(reactivecircus/)?android-emulator-runner|molecule"),
    ("testfailure", r"tests?|unit ?tests?|pytest|jest|vitest|rspec|phpunit|pester|julia-runtest|runtest|specs?|ctest|nextest"),
    ("compile", r"compil(e|es|ation|ing)|cargo (build|check)|tsc|xcodebuild|cmake --build"),
    ("dependency", r"(install|restore|resolve|fetch|download)( \w+)? (deps|dependencies|packages|requirements|gems)|npm (ci|install)|(yarn|pnpm) install|pip install|bundle install|"
                   r"composer (install|update)|setup-r-dependencies|restore|(check|review) dependencies"),
    ("infra", r"set ?up (?!job).*|setup|.*\b(log ?in|login)\b.*|.*credentials.*|deploy to github pages|(actions/)?(deploy|configure)-pages|"
              r"publish(?! (doc|to local)).*|.*\b(upload|deploy)\b.*(pypi|npm|nuget|maven|google play|aws|azure|s3|heroku|cloudflare|firebase)\b.*|"
              r"(actions/)?setup-\w+|ruby/setup-ruby|start (services|emulator|containers?)|free disk space"),
]
SKIP = re.compile(r"report|result|summary|coverage|codecov|comment|notify|slack|artifact|required|verdict|alls-green|dependabot|labels?\b|stale|title|cla\b|contributor|greet|release-drafter|cache", re.I)
RX = [(k, re.compile(r"(?<![\w-])(?:" + p + r")(?![\w-])", re.I)) for k, p in TABLE if k != "infra"] + [("infra", re.compile(r"^(run )?(" + dict(TABLE)["infra"] + r")$", re.I))]
BUILD = re.compile(r"\b(build|compile|package|assemble|make|check|verify)\b", re.I)
VETO = {
    "network": re.compile(r"ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|could not resolve host|connection (timed out|reset)|temporary failure in name resolution|\b50[234] (bad gateway|service unavailable|gateway)|TLS handshake timeout", re.I),
    "crash": re.compile(r"OutOfMemoryError|out of memory|heap out of memory|exit code 137|Segmentation fault|exceeded the maximum execution time|No space left on device", re.I),
    "compile": re.compile(r"error\[E\d{4}\]|error CS\d{4}|error TS\d{4}|COMPILATION ERROR|undefined reference to|fatal error: .*No such file|\berror: cannot find symbol", re.I),
    "dependency": re.compile(r"ERESOLVE|could not (resolve|find) (all )?(dependenc|artifact|compatible versions)|No matching distribution|ModuleNotFoundError|Cannot find module|version solving failed|unable to resolve dependency", re.I),
}
CONFIRM = {      # phải có ít nhất một dòng khớp thì mới nhận nhãn
    "quality": re.compile(r"would (be )?reformat|not (properly )?formatted|formatting (issue|error|violation)|code style issues|\b[1-9]\d* (problems?|offenses?|violations?|warnings?|issues?|vulnerabilit\w+)\b|files were modified by this hook|"
                          r"\(\w+/[\w-]+\)$|^\s*\d+:\d+\s+(error|warning)\b|:\d+:\d+: (error|warning)?:? ?\[?[A-Z]{1,5}\d{2,4}\b|clippy::|-D warnings|Found \d+ errors?|lint (errors?|failed|violations?)|CVE-\d{4}|RUSTSEC-|GHSA-|Diff in |"
                          r"rule violations?|weighted issues|checkstyle|spotless.*(violations|apply)|detekt|ktlint|misspell|unknown word|leaks? found|\[\w+/\w+\]", re.I | re.M),
    "doc": re.compile(r"\b(404|dead links?|broken links?|links? (error|broken|not found))\b|warning: .*treated as errors?|WARNING: .*(document|reference|toctree|label)|javadoc|unresolved (link|reference)|doc(umentation)? (build|generation)? ?(failed|error)|cross-?reference|ERROR.*\.(md|rst|adoc)\b|"
                      r"docstring|\[ERROR\].*\.(md|rst)", re.I),
    "license": re.compile(r"licen[sc]e", re.I),
    "git": re.compile(r"fatal: |\[rejected\]|non-fast-forward|remote rejected|Permission to \S+ denied|Merge conflict|CONFLICT \(|nothing to commit|pathspec|unable to access|failed to push|unrelated histories|Repository not found|could not read Username", re.I),
    "itestfailure": re.compile(r"\b[1-9]\d* (tests? )?(failed|failures?|failing|errors?)\b|\bfail(ed|ures?):? +[1-9]|FAILURES!|^\s*(--- )?FAIL(ED)?\b|AssertionError|assertion .*failed|✗|✘|×|\bnot ok \d|Expected.*(but|actual|received|got)|Test(s)? failed|^E  +|TimeoutError.*(locator|waiting)|FAILED$|failed=[1-9]", re.I | re.M),
    "compile": re.compile(r"error\[E\d{4}\]|error CS\d{4}|error TS\d{4}|\berror: |COMPILATION ERROR|compilation (failed|error)|undefined reference|compiler error|compileerror|syntax ?error|cannot find symbol|^e: ", re.I | re.M),
    "dependency": re.compile(r"ERESOLVE|could not (resolve|find)|No matching (distribution|version|package)|version solving failed|unable to (resolve|locate|find)|not found in (registry|any)|ETARGET|E404|conflict|incompatible|unmet|lock ?file|"
                             r"dependenc(y|ies) .*(not available|missing|failed)|requires? .*(version|>=)|unsatisfiable|has no installation candidate|NU1\d{3}|frozen", re.I),
    # môi trường CI: dấu hiệu phải nằm trên chính dòng báo lỗi (dòng thường cũng hay có chữ token, credentials)
    "infra": re.compile(r"^(?!.*(warning|already exists: skipping)).*(##\[error\]|\berror\b|fatal|failed|denied).*?(permission|forbidden|unauthori[sz]ed|access denied|denied|\b(401|403)\b|credential|authenticat|secret|"
                        r"token|\bOIDC\b|not enabled|Pages site|no space left|docker daemon|version .*(not (found|available|supported)|already)|(not (found|available|supported)|unsupported|unknown).*version|"
                        r"already (exists|published)|Input required|ensure GITHUB_TOKEN|quota|environment variable|Deployment failed|Creating Pages deployment failed)", re.I | re.M),
}
CONFIRM["testfailure"] = CONFIRM["itestfailure"]
DROP = {"license"}          # 5 log, đo chỉ đúng một nửa
CAP = 30                    # tối đa số log mỗi tên bước (trừ bước test): "Deploy to GitHub Pages" có 120 log gần như giống nhau
HOLD = 4                    # 1/4 số repo giữ riêng để đo
OKV = {"infra": {"network"}, "git": {"network"}, "quality": {"compile"}}     # loại khác hay xuất hiện kèm nhưng không đủ để bác


def leaf_of(step: str) -> str | None:
    s = re.sub(r"@\S+", "", step).replace("_", " ").strip()
    s = re.sub(r"^[^\w]+", "", s)
    if SKIP.search(s):
        return None
    got = [k for k, p in RX if p.search(s)]
    if "itestfailure" in got and "testfailure" in got:
        got.remove("testfailure")
    if got in (["testfailure"], ["itestfailure"]) and BUILD.search(s):      # "Build and test": không rõ hỏng ở đâu
        return None
    return got[0] if len(got) == 1 and got[0] not in DROP else None


def group(leaf: str) -> list:
    """Tên bước không phân biệt chắc hai loại test -> chỉ học 'một trong hai'."""
    return ["testfailure", "itestfailure"] if leaf in ("testfailure", "itestfailure") else [leaf]


def veto(leaf: str, lines: list) -> str | None:
    t = "\n".join(lines)
    return next((k for k, p in VETO.items() if k != leaf and k not in OKV.get(leaf, ()) and p.search(t)), None)


def ok(leaf: str, lines: list) -> bool:
    return not veto(leaf, lines) and bool(CONFIRM[leaf].search("\n".join(lines)))


def load(n):
    with gzip.open(f"data/robust/stage2/{n}.jsonl.gz", "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f]


def check():
    import duckdb
    q = duckdb.sql("select run_id, any_value(failed_steps) from 'data/run_dataset/chunks.parquet' where failed_steps<>'' group by run_id").fetchall()
    st = {f"old-{r}": s.split(" | ") for r, s in q}
    full = {r["id"]: r for r in load("relog")}
    rows = [full.get(r["id"], r) for r in load("old")]
    c = defaultdict(lambda: defaultdict(list))           # (nhóm, veto?) -> repo -> đúng/sai
    sai, ten = defaultdict(Counter), defaultdict(Counter)
    for r in rows:
        s = st.get(r["id"])
        if not s or len(s) != 1 or not (k := leaf_of(s[0])):
            continue
        v = not ok(k, r["text"])
        c[k, bool(v)][r["repo"]].append(r["leaf"] in group(k))
        if not v and r["leaf"] not in group(k):
            sai[k][r["leaf"]] += 1
            ten[k][s[0][:40], r["leaf"]] += 1
    M = lambda d: (sum(map(len, d.values())), len(d), sum(sum(x) / len(x) for x in d.values()) / max(len(d), 1))
    for k, _ in TABLE:
        a, b = M(c[k, False]), M(c[k, True])
        print(f"{k:13s} giữ {a[0]:5d} log/{a[1]:4d} repo đúng {a[2]:.2f} (TB theo repo) | bác {b[0]:4d} log đúng {b[2]:.2f} | nhầm {dict(sai[k].most_common(4))}\n     {ten[k].most_common(5)}")


def make():
    """Ghi stage2/weak.jsonl.gz: id, weak (các nhãn chấp nhận), hold (giữ riêng để đo)."""
    import hashlib
    n, c, rp, ex, hold = Counter(), Counter(), defaultdict(set), defaultdict(Counter), Counter()
    rows = sorted(load("gh"), key=lambda r: hashlib.md5(r["id"].encode()).hexdigest())
    with gzip.open("data/robust/stage2/weak.jsonl.gz", "wt", encoding="utf-8") as f:
        for r in rows:
            k = leaf_of(r["step"])
            if not k or not ok(k, r["text"]):
                continue
            name = re.sub(r"@\S+", "", r["step"].lower()).strip()
            n[name] += 1
            if n[name] > CAP and "test" not in k:
                continue
            h = int(hashlib.md5(r["repo"].lower().encode()).hexdigest(), 16) % HOLD == 0
            f.write(json.dumps({"id": r["id"], "weak": group(k), "hold": h}) + "\n")
            c[k] += 1
            hold[k] += h
            rp[k].add(r["repo"])
            ex[k][re.sub(r"@\S+", "", r["step"])[:45]] += 1
    for k in c:
        print(f"{k:13s} {c[k]:4d} log ({hold[k]} giữ riêng) {len(rp[k]):4d} repo | " + "; ".join(f"{s} ({m})" for s, m in ex[k].most_common(9)))
    print("tổng", sum(c.values()), "giữ riêng", sum(hold.values()))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"check": check, "make": make}[sys.argv[1]]()
