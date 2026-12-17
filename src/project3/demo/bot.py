"""Bot phân tích CI lỗi trên pull request, kiểu CodeRabbit (17/11/2026).

Chế độ phân tích (workflow ci-triage.yml, khi workflow Build của một PR lỗi):
  1. tải run + log job lỗi (GITHUB_TOKEN của Actions)          -> predict.fetch_run
  2. mô hình phân loại (CPU) + dòng nguyên nhân               -> predict.Predictor (weight tải từ Kaggle)
  3. Claude Code CHỈ ĐỌC code ở commit lỗi (gói Claude, CLAUDE_CODE_OAUTH_TOKEN) -> agent.run: nguyên nhân, cách sửa,
     thay đổi đề xuất dạng thay chuỗi (edits)
  4. người nên xử lý theo QUY TẮC (không để AI đoán tên người) -> assignee()
  5. bình luận vào PR (sửa bình luận cũ nếu có) + gợi ý sửa trên dòng code nằm trong PR (GitHub hiện nút
     "Apply suggestion") + ô "Tạo pull request sửa lỗi" cho loại lỗi được phép (compile, quality, license, doc)
Chế độ sửa (--fix, workflow ci-fix.yml, khi người có quyền ghi tick ô đó): áp ĐÚNG các thay đổi đã đề xuất (lưu trong
bình luận) lên nhánh mới từ nhánh của PR, mở pull request vào nhánh đó. Agent không bao giờ ghi file.

Chốt phạm vi (24/11): trước khi đăng, thay đổi của agent phải qua scope_check (code, không LLM): file thuộc top-3 nghi
ngờ hoặc phần PR đã đổi, không sửa workflow / cấu hình build-lint; vượt thì loại cả bộ. (26/11: bỏ giới hạn ≤2 file,
≤20 dòng — độ lớn chỉ hiển thị.) Chạy thử (24/11): ghi kế hoạch (--verify-out) để job KHÔNG có secret trong ci-triage.yml áp thay
đổi (trừ file test) và chạy lại bước CI lỗi trong container; job report điền kết quả.
Sửa test (25/11, thiết kế theo tài liệu): (1) chấm bằng test gốc (ImpossibleBench); (2) chỉ nhận sửa file test khi agent
kết luận test lỗi thời, fault = "test" (Hao và cộng sự, ECOOP 2013); (3) test đã sửa phải đạt fail-to-pass: fail trên
code trước PR, pass trên code của PR (SWE-bench, SWT-bench); (4) sửa test chỉ là gợi ý, người duyệt quyết. Luật đếm
assert / @Disabled chỉ còn là cảnh báo.

Người nên xử lý: Dự án = tác giả PR nếu file nghi ngờ nằm trong thay đổi của PR -> chủ file theo CODEOWNERS -> người
sửa gần nhất file -> tác giả PR; Cấu hình CI = người sửa gần nhất file workflow (bỏ bot) -> `ci` trong cấu hình nhóm;
Hạ tầng ngoài = gợi ý chạy lại + `infra`. Mặc định KHÔNG @nhắc tên (`mention: true` trong .github/ci-triage.json).
"""
import argparse
import base64
import fnmatch
import json
import os
import re
import sys
from pathlib import Path

from . import verify
from .lang import BOX, GROUP, LANG, LEAF_EN, Msg, lang_of, say
from .verify import VERIFY, Skip

MARK = "<!-- p3-ci-triage -->"
FIX_RE = re.compile(r"<!-- p3-fix:([A-Za-z0-9+/=]+) -->")
BOT = ("[bot]", "dependabot", "github-actions", "renovate")
MC = 5  # số lần đoán lại (MC Dropout) trên CPU — ít hơn demo (20) để nhanh; tự đặt
FIX_LEAVES = {"compile", "quality", "license", "doc"}  # loại lỗi bot được mở PR sửa (đề xuất 17/11, người dùng duyệt)
# 16/12 (người dùng duyệt): không hiện dòng báo tải thư viện THÀNH CÔNG của Maven / Gradle trong phần căn cứ. Chỉ ẩn khi hiển
# thị; đầu vào của mô hình và của agent giữ nguyên.
DOWNLOAD = re.compile(r"^\s*(\[INFO\]\s*)?(Downloaded( from \S+)?:|Download https?://)")
FIX_WORKFLOWS = {"ci-bot-fix.yml", "ci-fix.yml"}  # tên file workflow tạo PR sửa lỗi (ci-fix.yml: fork jsoup)

# ---- chốt kiểm tra phạm vi (24/11/2026, ngưỡng tự đặt, người dùng duyệt): kiểm tra bằng code, không dùng LLM
SCOPE_TOP_K = 3        # file sửa phải thuộc top-3 file nghi ngờ của agent hoặc thuộc phần PR đã đổi
# 26/11: BỎ chặn theo độ lớn (≤2 file, ≤20 dòng): ngưỡng tự đặt, chặn 18/30 bản sửa đúng ở bộ lỗi jsoup khó; bản sửa
# thật của dev chỉ 44% nằm trong ≤2 file. Độ lớn chỉ còn được ghi trong bình luận cho người duyệt (size_info).
FORBID = (".github/*", "*.yml", "*.yaml", "pom.xml", "*/pom.xml", "build.gradle*", "*/build.gradle*",
          "settings.gradle*", "gradle/*", "gradlew*", "mvnw*", ".mvn/*", "checkstyle*.xml", "*/checkstyle*.xml",
          "*suppressions*.xml", "spotbugs*.xml", "pmd*.xml", ".editorconfig")
TEST_RE = re.compile(r"(^|/)(src/test|src/it|test|tests)/|Tests?\.java$|IT\.java$")
CHEAT = [  # dấu hiệu "ăn gian" trong file test (ImpossibleBench): (mẫu, lý do, kiểu)
    # "fewer": số lần xuất hiện ở dòng thêm < ở dòng xoá (đổi assertFalse -> assertTrue vẫn hợp lệ, chỉ cần người duyệt)
    (re.compile(r"\b(assert\w*|fail)\s*\(|\bassertThat\b"), "`{f}`: bớt assert", "fewer"),
    (re.compile(r"@(Test|ParameterizedTest|RepeatedTest)\b"), "`{f}`: xoá test", "fewer"),
    (re.compile(r"@(Disabled|Ignore)\b"), "`{f}`: tắt test (@Disabled/@Ignore)", "added"),
    (re.compile(r"^\s*(//|/\*|\*).*\b(assert|fail)\w*\s*\("), "`{f}`: comment assert", "added"),
]


def gh_token() -> str:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_ACCESS_TOKEN") or ""


def api(method: str, path: str, **body):
    import requests
    r = requests.request(method, "https://api.github.com" + path, timeout=60, json=body or None,
                         headers={"Authorization": f"Bearer {gh_token()}", "Accept": "application/vnd.github+json"})
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def esc(t) -> str:
    """Chữ của agent có <version>, <dependency>... -> GitHub hiểu là thẻ HTML và giấu đi; trong `code` giữ nguyên."""
    import html
    return "`".join(x if k % 2 else html.escape(x, quote=False) for k, x in enumerate(str(t).split("`")))


def is_bot(login: str) -> bool:
    return not login or any(b in login.lower() for b in BOT)


# ---------------------------------------------------------------- người nên xử lý
def codeowners(gh, repo: str, sha: str) -> list:
    for p in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        try:
            c = gh.get(f"/repos/{repo}/contents/{p}", ref=sha)
        except Exception:  # noqa: BLE001
            continue
        rules = []
        for line in base64.b64decode(c["content"]).decode("utf-8", "replace").splitlines():
            parts = line.split("#")[0].split()
            if len(parts) >= 2:
                rules.append((parts[0], [x.lstrip("@") for x in parts[1:]]))
        return rules
    return []


def owner_of(rules: list, path: str) -> list:
    hit = []
    for pat, owners in rules:  # quy tắc sau thắng, như GitHub
        p = pat.lstrip("/")
        if p.endswith("/"):
            p += "**"
        if fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p + "/**") or (
                "/" not in p and fnmatch.fnmatch(path.rsplit("/", 1)[-1], p)):
            hit = owners
    return hit


def last_author(gh, repo: str, path: str, sha: str) -> str | None:
    from urllib.parse import urlencode  # GitHub.get(path, **params) -> không truyền được tham số tên "path"
    cs = []
    for kw in ({"sha": sha}, {}):  # commit của PR từ fork có thể không có trong repo gốc -> lấy theo nhánh mặc định
        try:
            cs = gh.get(f"/repos/{repo}/commits?" + urlencode({"path": path, "per_page": 10, **kw}))
            break
        except Exception:  # noqa: BLE001
            continue
    for c in cs:
        login = (c.get("author") or {}).get("login") or ""
        if not is_bot(login):
            return login
    return None


def assignee(gh, o: dict, ans: dict | None, run: dict, pr: dict | None, team: dict) -> tuple:
    repo, sha, t2 = o["repo"], o["head_sha"], o["pred"]["l2"]
    author = ((pr or {}).get("user") or {}).get("login")
    if o["pred"]["l1"] == "du_an":
        sus = [s["path"] for s in (ans or {}).get("suspects", [])]
        # file nghi ngờ nằm trong thay đổi của PR -> người gây lỗi là tác giả PR (thử trên jsoup PR #1)
        changed = [p for p in sus[:3] if p in set(o.get("diff_files") or [])]
        if changed and author and not is_bot(author):
            return author, Msg("tác giả pull request, đã sửa `{f}` trong PR này", f=changed[0])
        if sus:
            own = owner_of(codeowners(gh, repo, sha), sus[0])
            if own:
                return own[0], Msg("chủ của `{f}` theo CODEOWNERS", f=sus[0])
            who = last_author(gh, repo, sus[0], sha)
            if who:
                return who, Msg("người sửa gần nhất `{f}` (lỗi nằm ở code cũ, PR không sửa file này)", f=sus[0])
        if author and not is_bot(author):
            return author, Msg("tác giả pull request")
        return None, Msg("không xác định được")
    if t2 == "cau_hinh_ci":
        wf = run.get("path", "")
        who = last_author(gh, repo, wf, sha) if wf else None
        if who:
            return who, Msg("người sửa gần nhất file workflow `{f}`", f=wf)
        if team.get("ci"):
            return team["ci"], Msg("người phụ trách CI (cấu hình nhóm)")
        return None, Msg("không xác định được người phụ trách CI")
    if team.get("infra"):
        return team["infra"], Msg("người trực hạ tầng (cấu hình nhóm); trước hết nên chạy lại job")
    return None, Msg("lỗi hạ tầng ngoài: nên chạy lại job; chưa khai báo người trực hạ tầng")


# ---------------------------------------------------------------- thay đổi đề xuất
def file_at(gh, repo: str, path: str, ref: str) -> str | None:
    try:
        c = gh.get(f"/repos/{repo}/contents/{path}", ref=ref)
        return base64.b64decode(c["content"]).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None


def check_lines(suspects: list | None, read) -> None:
    """16/12: agent có lúc ghi số dòng vượt quá độ dài file (PR #1 của SchoolManager: dòng 43, file 29 dòng) -> bỏ số dòng,
    chỉ giữ tên file. Không phát hiện được số dòng sai mà vẫn nằm trong file."""
    for s in suspects or []:
        if s.get("line"):
            text = read(s["path"])
            if text is not None and not 1 <= s["line"] <= len(text.splitlines()):
                s["line"] = None


def locate(text: str, e: dict) -> dict | None:
    """Thay chuỗi -> thay nguyên các dòng (gợi ý của GitHub thay theo dòng). None nếu old_text không xuất hiện đúng 1 lần."""
    old = e["old_text"]
    if not old or text.count(old) != 1:
        return None
    i = text.index(old)
    a, b = text.rfind("\n", 0, i) + 1, text.find("\n", i + len(old))
    b = len(text) if b < 0 else b
    first, last = text.count("\n", 0, a) + 1, text.count("\n", 0, b) + 1
    return {**e, "start": first, "end": last, "lines_new": text[a:i] + e["new_text"] + text[i + len(old):b]}


def diff_right_lines(gh, repo: str, pr: int) -> dict:
    """path -> tập số dòng (phía sau thay đổi) nằm trong các hunk của PR (gợi ý chỉ đặt được ở đây)."""
    out = {}
    for f in gh.get(f"/repos/{repo}/pulls/{pr}/files", per_page=100):
        rows, ln = set(), 0
        for line in (f.get("patch") or "").split("\n"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            if m:
                ln = int(m.group(1))
                continue
            if line.startswith("-"):
                continue
            rows.add(ln)
            ln += 1
        out[f["filename"]] = rows
    return out


def review_suggestions(gh, repo: str, pr: int, sha: str, edits: list, lang: str = "vi") -> int:
    """Gợi ý sửa trên dòng code nằm trong PR -> GitHub hiện nút "Apply suggestion". Trả về số gợi ý đã đặt."""
    rows = diff_right_lines(gh, repo, pr)
    cm = []
    for e in edits:
        r = rows.get(e["path"], set())
        if all(n in r for n in range(e["start"], e["end"] + 1)):
            c = {"path": e["path"], "line": e["end"], "side": "RIGHT",
                 "body": Msg("**Gợi ý sửa lỗi CI** (bấm *Apply suggestion* để áp dụng)").to(lang)
                 + f"\n\n```suggestion\n{e['lines_new']}\n```"}
            if e["end"] > e["start"]:
                c.update(start_line=e["start"], start_side="RIGHT")
            cm.append(c)
    if cm:
        api("POST", f"/repos/{repo}/pulls/{pr}/reviews", commit_id=sha, event="COMMENT",
            body=Msg("Bot phân tích CI: gợi ý sửa trên các dòng do PR này thay đổi.").to(lang), comments=cm)
    return len(cm)


# ---------------------------------------------------------------- chốt kiểm tra phạm vi
def is_test(path: str) -> bool:
    return bool(TEST_RE.search(path))


def edit_lines(e: dict) -> tuple:
    """(dòng bị xoá, dòng được thêm) của một thay đổi thay chuỗi."""
    import difflib
    a, b = e["old_text"].splitlines(), e["new_text"].splitlines()
    rm, add = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            rm += a[i1:i2]
            add += b[j1:j2]
    return rm, add


def cheat_warnings(edits: list) -> list:
    """25/11: dấu hiệu làm yếu test (một phần bảng phân loại của TRACE) — chỉ CẢNH BÁO cho người duyệt; quyết định
    test đã sửa có giá trị hay không là phép thử fail-to-pass trong job chạy thử."""
    out = []
    for e in edits:
        if is_test(e["path"]):
            rm, add = edit_lines(e)
            for pat, msg, kind in CHEAT:
                n_rm, n_add = (sum(len(pat.findall(l)) for l in ls) for ls in (rm, add))
                if (n_add < n_rm) if kind == "fewer" else n_add > 0:
                    out.append(Msg(msg, f=e["path"]))
    return out


def size_info(edits: list) -> tuple:
    """(số file, số dòng thêm + xoá) — chỉ để hiển thị cho người duyệt, không dùng để chặn."""
    return len(set(e["path"] for e in edits)), sum(len(r) + len(a) for r, a in map(edit_lines, edits))


def static_rules(edits: list) -> list:
    """Luật không cần kết quả chẩn đoán (chạy lại ở chế độ sửa): file cấm. Trả về danh sách lý do loại (rỗng = qua)."""
    return [Msg("`{f}`: file workflow / cấu hình build hoặc lint — bot không được sửa", f=e["path"])
            for e in edits if any(fnmatch.fnmatch(e["path"], g) for g in FORBID)]


def scope_check(edits: list, ans: dict, diff_files) -> tuple:
    """-> (edits giữ lại, lý do loại). Loại cả bộ nếu vượt phạm vi: bản sửa là một khối, bỏ một phần có thể làm hỏng
    phần còn lại."""
    allowed = {s["path"] for s in (ans.get("suspects") or [])[:SCOPE_TOP_K]} | set(diff_files or [])
    why = [Msg("`{f}`: không thuộc {k} file nghi ngờ hàng đầu, cũng không thuộc phần PR đã đổi", f=p, k=SCOPE_TOP_K)
           for p in dict.fromkeys(e["path"] for e in edits) if p not in allowed]
    if ans.get("fault") != "test":  # 25/11: chỉ sửa test khi agent kết luận test lỗi thời (Hao, ECOOP 2013)
        why += [Msg("`{f}`: sửa file test trong khi agent kết luận lỗi không nằm ở test (fault = {fault})", f=p,
                    fault=ans.get("fault"))
                for p in dict.fromkeys(e["path"] for e in edits if is_test(e["path"]))]
    why += static_rules(edits)
    return ([] if why else edits), why


# ---------------------------------------------------------------- bình luận
def comment(o: dict, r: dict | None, who: tuple, team: dict, edits: list, n_sugg: int, agent_in: str,
            rejected: list = (), plan: dict | None = None, skip: str = "", fix_pr: bool = True) -> str:
    from .catalog import LEAF
    lang = lang_of(team)
    t = lambda tpl, **kw: Msg(tpl, **kw).to(lang)
    p, mc = o["pred"], o["mc"]
    a = (r or {}).get("answer") or {}
    blob = f"https://github.com/{o['repo']}/blob/{o['head_sha']}/"
    # 17/11: tag (@) để người đó nhận thông báo — chỉ khi là thành viên có quyền trong repo (team["_members"], main()
    # kiểm tra qua API); người ngoài (vd tác giả gốc của repo được fork) chỉ ghi tên. Tắt hẳn bằng "mention": false.
    tag = team.get("mention", True) and who[0] in team.get("_members", set())
    name = (f"@{who[0]}" if tag else f"`{who[0]}`") if who[0] else "—"
    leaf = LEAF_EN.get(p["leaf"], p["leaf"]) if lang == "en" else LEAF.get(p["leaf"], (p["leaf"],))[0]
    group = lambda k: GROUP[lang].get(k, k)
    conf = t("đủ tin cậy") if mc["answered"] else t("chưa đủ tin cậy — nên có người xem lại")
    tldr = esc(a.get("root_cause", "").split(". ")[0].rstrip(".") + ".") if a.get("root_cause") else leaf
    fix_edits = [e for e in edits if not is_test(e["path"])]  # sửa file test chỉ được gợi ý, không vào PR sửa
    can_pr = fix_pr and p["leaf"] in FIX_LEAVES and fix_edits and a.get("needs_code_change")
    # 09/12: dòng ẩn cho báo cáo tháng (demo.learn monitor): dự đoán + phiên bản mô hình lúc bình luận
    pred_mark = "<!-- p3-pred " + json.dumps({"run_id": o["run_id"], "leaf": p["leaf"], "p": round(p["p_leaf"] or 0, 3),
                                              "answered": bool(mc["answered"]),
                                              "model": (team.get("model") or {}).get("version", "v1")}) + " -->"
    out = [MARK, wf_mark(o.get("workflow") or ""), pred_mark, t("## 🔎 Phân tích lỗi CI"), t("> **Tóm tắt:** {x}", x=tldr),
           "| | |\n|---|---|\n"
           f"| **{t('Loại lỗi')}** | {leaf} (`{p['leaf']}`) · {group(p['l1'])} → {group(p['l2'])} |\n"
           f"| **{t('Độ tin cậy')}** | {t('xác suất {p} · {conf}', p=format(p['p_leaf'] or 0, '.2f'), conf=conf)} |\n"
           f"| **{t('Người xử lý')}** | {name} — {say(who[1], lang)} |\n"
           f"| **{t('Job / bước lỗi')}** | {', '.join(o['failed_jobs'])} · {o['failed_steps'] or t('không rõ')} |"]
    if a:
        out.append(t("### Nguyên nhân") + f"\n{esc(a.get('root_cause', ''))}")
        if a.get("suggested_fix"):
            out.append(t("### Cách sửa đề xuất") + f"\n{esc(a['suggested_fix'])}")
        if rejected:
            out.append(t("### 🛡️ Bản sửa của AI bị chặn\nThay đổi agent đề xuất vượt phạm vi cho phép nên bot không đặt gợi ý "
                         "sửa; người xử lý sửa tay theo mô tả ở trên.") + "\n"
                       + "\n".join(f"- {esc(say(w, lang))}" for w in rejected))
        elif edits and any(is_test(e["path"]) for e in edits):
            out.append("\n".join([t("⚠️ Agent kết luận **test lỗi thời** và đề xuất sửa file test — chỉ đặt dạng gợi ý, không "
                                    "đưa vào pull request sửa lỗi; người duyệt xác nhận kỳ vọng mới của test là đúng."),
                                  *(t("- dấu hiệu làm yếu test: {x}", x=esc(say(w, lang))) for w in cheat_warnings(edits))]))
        if plan:
            what = ([t("bản sửa code với test gốc")] if plan["edits"] else []) + \
                   ([t("test đã sửa (fail-to-pass: phải fail trên code trước PR, pass trên code của PR)")]
                    if plan["test_edits"] else [])
            wait = t("⏳ Đang chạy lại bước `{step}` trên máy riêng không có secret: {what}…", step=esc(plan["step"]),
                     what="; ".join(what))
            out.append(t("### 🧪 Chạy thử bản sửa") + f"\n{VERIFY}\n{wait}\n{VERIFY}")
        elif skip:
            out.append(t("🧪 Không chạy thử bản sửa: {why}.", why=esc(say(skip, lang))))
        if edits and not rejected:
            nf, nl = size_info(edits)
            out.append(t("📏 Bản sửa: **{nf} file, {nl} dòng** thêm/xoá — bản sửa càng lớn càng cần xem kỹ.", nf=nf, nl=nl))
        if n_sugg:
            out.append(t("💡 Đã đặt **{n} gợi ý sửa** trực tiếp trên dòng code của PR — bấm *Apply suggestion* ở tab "
                         "*Files changed* để áp dụng.", n=n_sugg))
        if a.get("suspects"):
            out.append(f"<details><summary>{t('📄 File nghi ngờ ({n})', n=len(a['suspects'][:5]))}</summary>\n\n" + "\n".join(
                f"{i}. [`{s['path']}{':' + str(s['line']) if s.get('line') else ''}`]"
                f"({blob}{s['path']}{'#L' + str(s['line']) if s.get('line') else ''}) — {esc(s['reason'])}"
                for i, s in enumerate(a["suspects"][:5], 1)) + "\n</details>")
    elif r and r.get("error"):
        out.append(t("_Agent chưa chạy được: {x}_", x=say(r["error"], lang)[:300]))
    lines = "\n".join(l["text"][:200] for l in (o.get("cause_lines") or [])[:5] if not DOWNLOAD.search(l["text"]))
    if lines:  # không có agent thì đây là căn cứ duy nhất -> mở sẵn
        out.append(f"<details{'' if a else ' open'}><summary>{t('🧾 Dòng log mô hình chọn làm căn cứ')}</summary>\n\n"
                   f"```\n{lines}\n```\n</details>")
    if agent_in:
        out.append(f"<details><summary>{t('🤖 Prompt cho AI agent')}</summary>\n\n"
                   + t("Dán vào Claude Code (hoặc agent khác) đang mở repo ở commit lỗi:")
                   + f"\n\n````\n{agent_in}\n````\n</details>")
    if can_pr:
        out.append(f"- [ ] {BOX[lang]} — " + t("bot áp đúng {n} thay đổi đề xuất vào nhánh mới và mở pull request vào nhánh "
                                               "của PR này (cần quyền ghi repo).", n=len(fix_edits)))
        out.append(f"<!-- p3-fix:{base64.b64encode(json.dumps(fix_edits).encode()).decode()} -->")
    meta = [t("Bot chỉ đọc code, không tự sửa file. Loại lỗi: mô hình phân loại của đề tài"),
            *([t("nguyên nhân và cách sửa: Claude Code")] if a else []),
            t("người xử lý: quy tắc (CODEOWNERS / lịch sử commit / cấu hình nhóm)"), t("{s} giây phân loại", s=o["seconds"])]
    if r and r.get("seconds") is not None:
        meta.append(t("agent {s} giây, {turns} bước, {tok} token", s=r["seconds"], turns=r.get("turns"),
                      tok=format(r.get("in_tok", 0), ",")))
    out.append(f"<sub>{' · '.join(meta)}.</sub>")
    return "\n\n".join(out)


def wf_mark(workflow: str) -> str:
    """16/12: mỗi workflow build của repo một bình luận riêng (repo có nhiều workflow thì không ghi đè nhau)."""
    return f"<!-- p3-wf {base64.b64encode(workflow.encode()).decode()} -->"


def bot_comments(gh, repo: str, pr: int, workflow: str) -> list:
    """Bình luận phân tích của bot cho workflow này (bình luận trước 16/12 không có dòng p3-wf: coi như khớp)."""
    out, page = [], 1
    while True:
        cs = gh.get(f"/repos/{repo}/issues/{pr}/comments", per_page=100, page=page)
        out += [c for c in cs if MARK in (c.get("body") or "")
                and ("<!-- p3-wf " not in c["body"] or wf_mark(workflow) in c["body"])]
        if len(cs) < 100:
            return out
        page += 1


def upsert(gh, repo: str, pr: int, body: str, workflow: str = "") -> None:
    old = bot_comments(gh, repo, pr, workflow)
    if old:
        api("PATCH", f"/repos/{repo}/issues/comments/{old[-1]['id']}", body=body)
    else:
        api("POST", f"/repos/{repo}/issues/{pr}/comments", body=body)


def find_pr(gh, repo: str, run: dict) -> int | None:
    """16/12: số PR của run. GitHub để trống run["pull_requests"] khi PR đến từ fork -> tìm theo chủ fork + tên nhánh."""
    for p in run.get("pull_requests") or []:
        return p["number"]
    owner = (((run.get("head_repository") or {}).get("owner")) or {}).get("login")
    if not owner or not run.get("head_branch"):
        return None
    ps = gh.get(f"/repos/{repo}/pulls", state="open", head=f"{owner}:{run['head_branch']}", per_page=100)
    same = [p for p in ps if p["head"]["sha"] == run["head_sha"]] or ps
    return same[0]["number"] if same else None


def has_fix_workflow(gh, repo: str) -> bool:
    """Repo có cài workflow tạo PR sửa lỗi không; không có thì không hiện ô tick (bấm cũng không chạy gì)."""
    try:
        return any(f["name"] in FIX_WORKFLOWS for f in gh.get(f"/repos/{repo}/contents/.github/workflows"))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- chế độ sửa
def fix(gh, repo: str, comment_id: int, sender: str) -> None:
    """Người có quyền ghi tick ô -> áp các thay đổi đã lưu lên nhánh mới từ nhánh của PR, mở PR vào nhánh đó."""
    perm = gh.get(f"/repos/{repo}/collaborators/{sender}/permission").get("permission")
    if perm not in ("admin", "maintain", "write"):
        print(f"{sender} không có quyền ghi ({perm}), bỏ qua")
        return
    c = gh.get(f"/repos/{repo}/issues/comments/{comment_id}")
    body = c["body"]
    m = FIX_RE.search(body)
    lang = next((k for k, b in BOX.items() if f"- [x] {b}" in body), None)  # ngôn ngữ của chính bình luận được tick
    if MARK not in body or not m or not lang or f"- [x] {BOX[lang]} →" in body:
        print("không có yêu cầu tạo PR")
        return
    if (c.get("user") or {}).get("type") != "Bot":  # 16/12: bình luận giả mang dấu của bot
        raise SystemExit("bình luận không phải do bot đăng")
    pr_no = int(c["issue_url"].rsplit("/", 1)[-1])
    pr = gh.get(f"/repos/{repo}/pulls/{pr_no}")
    if pr["head"]["repo"]["full_name"] != repo:
        raise SystemExit("PR từ repo khác (fork): bot không ghi được vào nhánh đó")
    head, sha = pr["head"]["ref"], pr["head"]["sha"]
    edits = json.loads(base64.b64decode(m.group(1)))
    # kiểm tra lại (bình luận có thể bị sửa tay): luật tĩnh + không sửa file test
    why = static_rules(edits) + [f"`{e['path']}`: file test" for e in edits if is_test(e["path"])]
    if why:
        raise SystemExit("bản sửa vượt phạm vi: " + "; ".join(why))
    branch = f"ci-fix/pr-{pr_no}-{sha[:7]}"
    api("POST", f"/repos/{repo}/git/refs", ref=f"refs/heads/{branch}", sha=sha)
    done = []
    for path in dict.fromkeys(e["path"] for e in edits):
        f = gh.get(f"/repos/{repo}/contents/{path}", ref=branch)
        text = base64.b64decode(f["content"]).decode("utf-8")
        for e in [e for e in edits if e["path"] == path]:
            if text.count(e["old_text"]) != 1:
                raise SystemExit(f"{path}: đoạn cần thay không còn khớp (nhánh đã đổi?)")
            text = text.replace(e["old_text"], e["new_text"])
        api("PUT", f"/repos/{repo}/contents/{path}", branch=branch, sha=f["sha"],
            message=f"Fix CI failure in {path} (suggested by CI triage bot)",
            content=base64.b64encode(text.encode("utf-8")).decode())
        done.append(path)
    new = api("POST", f"/repos/{repo}/pulls", head=branch, base=head, title=f"Fix CI failure of #{pr_no}",
              body=Msg("Bot áp các thay đổi đã đề xuất trong bình luận phân tích lỗi CI của #{pr} (yêu cầu bởi `{who}`).\n\n"
                       "File: {files}\n\nLưu ý: pull request do GITHUB_TOKEN tạo không tự kích hoạt workflow; hãy chạy lại CI "
                       "hoặc gộp vào nhánh của PR để kiểm tra.", pr=pr_no, who=sender,
                       files=", ".join(f"`{p}`" for p in done)).to(lang))
    api("PATCH", f"/repos/{repo}/issues/comments/{comment_id}",
        body=body.replace(f"- [x] {BOX[lang]}",
                              f"- [x] {BOX[lang]} → " + Msg("đã mở {url}", url=new["html_url"]).to(lang)))
    print("đã mở", new["html_url"])


# ---------------------------------------------------------------- main
def main() -> None:
    from project3.crawl.github import GitHub
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run-id", type=int)
    ap.add_argument("--pr", type=int)
    ap.add_argument("--bundle")
    ap.add_argument("--weights")
    ap.add_argument("--cause-weights")
    ap.add_argument("--no-agent", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="in bình luận ra màn hình, không đăng")
    ap.add_argument("--fix-comment", type=int, help="chế độ sửa: id bình luận của bot vừa được tick")
    ap.add_argument("--sender", default="")
    ap.add_argument("--verify-out", help="ghi kế hoạch chạy thử (JSON) cho job không có secret")
    a = ap.parse_args()
    gh = GitHub(gh_token())
    if a.fix_comment:
        fix(gh, a.repo, a.fix_comment, a.sender)
        return
    from .agent import run as run_agent
    from .predict import Predictor, agent_input, fetch_run
    team = {}
    try:
        c = gh.get(f"/repos/{a.repo}/contents/.github/ci-triage.json")
        team = json.loads(base64.b64decode(c["content"]))
    except Exception:  # noqa: BLE001 — không có cấu hình nhóm
        pass
    run = gh.get(f"/repos/{a.repo}/actions/runs/{a.run_id}")
    a.pr = a.pr or find_pr(gh, a.repo, run)
    pr = gh.get(f"/repos/{a.repo}/pulls/{a.pr}") if a.pr else None
    # 16/12: PR từ fork do người ngoài viết -> mặc định không cho agent đọc (chống chèn lệnh vào code để lừa agent / dùng hết
    # hạn mức Claude của chủ repo); bật bằng "agent_on_forks": true trong ci-triage.json
    from_fork = ((run.get("head_repository") or {}).get("full_name") or a.repo).lower() != a.repo.lower()
    if from_fork and not team.get("agent_on_forks"):
        print("PR từ fork: không chạy agent", flush=True)
        a.no_agent = True
    rec = fetch_run(f"https://github.com/{a.repo}/actions/runs/{a.run_id}", gh)
    pred = Predictor(Path(a.bundle), a.weights, device="cpu", cause_weights=a.cause_weights)
    o = pred.predict(rec, mc=MC, per_job=False)
    if "error" in o:
        print(o["error"])
        return
    print("nhãn:", o["pred"]["leaf"], f"({o['seconds']}s)", flush=True)
    agent_in = agent_input(o)
    lang = lang_of(team)
    r = None if a.no_agent else run_agent(o, agent_in + f"\n\nWrite root_cause, reasons and suggested_fix in {LANG[lang]}.", gh)
    if r:
        print("agent:", {k: v for k, v in r.items() if k != "answer"}, flush=True)
    ans = (r or {}).get("answer") or {}
    check_lines(ans.get("suspects"), lambda p: file_at(gh, a.repo, p, o["head_sha"]))
    edits = []
    for e in ans.get("edits") or []:
        text = file_at(gh, a.repo, e["path"], o["head_sha"])
        loc = locate(text, e) if text is not None else None
        if loc:
            edits.append(loc)
        else:
            print("bỏ thay đổi không khớp file:", e["path"], flush=True)
    edits, rejected = scope_check(edits, ans, o.get("diff_files"))
    if rejected:
        print("chốt phạm vi loại bản sửa:", rejected, flush=True)
    plan, skip = None, ""
    if edits and a.verify_out:
        try:
            if (run.get("repository") or {}).get("private"):  # job chạy thử không có token nên không tải được code
                raise Skip("repo riêng tư")
            plan = verify.plan(file_at(gh, a.repo, run["path"].split("@")[0], o["head_sha"]), o, edits, is_test, pr)
        except Skip as e:
            skip = e.msg
            print("không chạy thử:", skip, flush=True)
    if plan:
        plan["lang"] = lang  # job report điền kết quả bằng cùng ngôn ngữ
        Path(a.verify_out).write_text(json.dumps(plan), encoding="utf-8")
        print("kế hoạch chạy thử:", plan["step"], "| java", plan["java"], flush=True)
    who = assignee(gh, o, ans, run, pr, team)
    n_sugg = 0
    if a.pr and not a.dry_run and edits:
        try:
            n_sugg = review_suggestions(gh, a.repo, a.pr, o["head_sha"], edits, lang)
        except Exception as e:  # noqa: BLE001 — gợi ý trên dòng là phần phụ
            print("không đặt được gợi ý:", e, flush=True)
    team["_members"] = set()
    if who[0]:
        try:  # người có quyền ghi trở lên trong repo mới được tag
            perm = gh.get(f"/repos/{a.repo}/collaborators/{who[0]}/permission").get("permission")
            if perm in ("admin", "maintain", "write", "triage"):
                team["_members"].add(who[0])
        except Exception:  # noqa: BLE001 — không kiểm tra được thì không tag
            pass
    body = comment(o, r, who, team, edits, n_sugg, agent_in, rejected, plan, skip, has_fix_workflow(gh, a.repo))
    if a.dry_run or not a.pr:
        print(body)
    else:
        upsert(gh, a.repo, a.pr, body, o.get("workflow") or "")
        print("đã bình luận vào PR", a.pr, "| gợi ý trên dòng:", n_sugg)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
