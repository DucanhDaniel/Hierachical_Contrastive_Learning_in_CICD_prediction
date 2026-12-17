"""Ngôn ngữ của nội dung bot đăng lên PR (16/12/2026): khóa "language" trong .github/ci-triage.json, "vi" (mặc định) hoặc "en".

Câu tiếng Việt viết thẳng trong code và làm khóa tra bảng EN bên dưới. Thêm câu mới thì thêm bản dịch ở đây
(tests/test_bot.py quét code và báo câu còn thiếu). Nhật ký chạy trên Actions luôn bằng tiếng Việt.
"""
LANG = {"vi": "Vietnamese", "en": "English"}  # tên ngôn ngữ ghi trong yêu cầu gửi agent
DEFAULT = "vi"


class Msg(str):
    """Chuỗi tiếng Việt đã điền giá trị, nhớ mẫu gốc để dịch lúc đăng: Msg("bước `{s}`", s="x").to("en")."""
    def __new__(cls, tpl: str, **kw):
        s = super().__new__(cls, tpl.format(**kw))
        s.tpl, s.kw = tpl, kw
        return s

    def to(self, lang: str) -> str:
        return (EN.get(self.tpl, self.tpl) if lang == "en" else self.tpl).format(**self.kw)


def say(x, lang: str) -> str:
    """Msg -> đúng ngôn ngữ; chuỗi thường (chữ của agent, thông báo lỗi của máy) giữ nguyên."""
    return x.to(lang) if isinstance(x, Msg) else str(x)


def lang_of(team: dict) -> str:
    v = str(team.get("language") or DEFAULT).strip().lower()
    if v not in LANG:
        print(f"ci-triage.json: không có ngôn ngữ {v!r} (chọn {' / '.join(LANG)}), dùng {DEFAULT!r}", flush=True)
    return v if v in LANG else DEFAULT


GROUP = {  # tên tầng 1 và 2 trong bình luận
    "vi": {"du_an": "Lỗi ở dự án", "moi_truong": "Lỗi ở môi trường CI", "viet_code": "Sửa code theo thông báo lỗi",
           "build_local": "Tái hiện lỗi ở máy để sửa", "ci_merge": "Sửa dựa trên kết quả CI",
           "cau_hinh_ci": "Sửa cấu hình CI", "chay_lai": "Kiểm tra hạ tầng ngoài"},
    "en": {"du_an": "Project failure", "moi_truong": "CI environment failure",
           "viet_code": "Fix the code from the error message", "build_local": "Reproduce locally",
           "ci_merge": "Fix based on CI results", "cau_hinh_ci": "Fix the CI configuration",
           "chay_lai": "Check external infrastructure"}}
LEAF_EN = {  # tên tiếng Việt: catalog.LEAF
    "compile": "Compilation error", "quality": "Code quality", "doc": "Documentation", "buildconfig": "Build configuration",
    "testfailure": "Unit test", "dependency": "Dependency", "license": "License header",
    "compatibility": "Breaking API change", "itestfailure": "Integration test", "flaky": "Flaky test",
    "git": "Git operation", "androidsdk": "Android environment", "infra": "CI or runner configuration",
    "network": "Network or external service", "crash": "Runner stopped"}
# ô tick tạo PR sửa lỗi; .github/workflows/fix.yml ở repo bot so đúng các chuỗi này -> đổi thì sửa cả bên đó
BOX = {"vi": "**Tạo pull request sửa lỗi**", "en": "**Create a fix pull request**"}

EN = {
    # người xử lý
    "tác giả pull request, đã sửa `{f}` trong PR này": "pull request author, changed `{f}` in this PR",
    "chủ của `{f}` theo CODEOWNERS": "owner of `{f}` in CODEOWNERS",
    "người sửa gần nhất `{f}` (lỗi nằm ở code cũ, PR không sửa file này)":
        "last person to change `{f}` (the problem is in existing code; this PR doesn't change that file)",
    "tác giả pull request": "pull request author",
    "không xác định được": "could not be determined",
    "người sửa gần nhất file workflow `{f}`": "last person to change the workflow file `{f}`",
    "người phụ trách CI (cấu hình nhóm)": "CI maintainer (from ci-triage.json)",
    "không xác định được người phụ trách CI": "the CI maintainer could not be determined",
    "người trực hạ tầng (cấu hình nhóm); trước hết nên chạy lại job":
        "on call for infrastructure (from ci-triage.json); try re-running the job first",
    "lỗi hạ tầng ngoài: nên chạy lại job; chưa khai báo người trực hạ tầng":
        "external infrastructure problem: re-run the job; no one is set as on call for infrastructure",
    # gợi ý trên dòng code
    "**Gợi ý sửa lỗi CI** (bấm *Apply suggestion* để áp dụng)": "**Suggested CI fix** (click *Apply suggestion* to apply it)",
    "Bot phân tích CI: gợi ý sửa trên các dòng do PR này thay đổi.": "CI triage bot: suggested fixes on lines this PR changes.",
    # chốt phạm vi
    "`{f}`: bớt assert": "`{f}`: fewer assertions",
    "`{f}`: xoá test": "`{f}`: removed tests",
    "`{f}`: tắt test (@Disabled/@Ignore)": "`{f}`: disabled tests (@Disabled/@Ignore)",
    "`{f}`: comment assert": "`{f}`: commented-out assertions",
    "`{f}`: file workflow / cấu hình build hoặc lint — bot không được sửa":
        "`{f}`: workflow, build or lint configuration file, which the bot may not change",
    "`{f}`: không thuộc {k} file nghi ngờ hàng đầu, cũng không thuộc phần PR đã đổi":
        "`{f}`: not one of the top {k} suspected files and not changed by this PR",
    "`{f}`: sửa file test trong khi agent kết luận lỗi không nằm ở test (fault = {fault})":
        "`{f}`: changes a test file although the agent concluded the test is not at fault (fault = {fault})",
    # bình luận
    "đủ tin cậy": "confident",
    "chưa đủ tin cậy — nên có người xem lại": "not confident, someone should check",
    "## 🔎 Phân tích lỗi CI": "## 🔎 CI failure analysis",
    "> **Tóm tắt:** {x}": "> **Summary:** {x}",
    "Loại lỗi": "Failure type",
    "Độ tin cậy": "Confidence",
    "xác suất {p} · {conf}": "probability {p} · {conf}",
    "Người xử lý": "Assignee",
    "Job / bước lỗi": "Failed job / step",
    "không rõ": "unknown",
    "### Nguyên nhân": "### Root cause",
    "### Cách sửa đề xuất": "### Suggested fix",
    "### 🛡️ Bản sửa của AI bị chặn\nThay đổi agent đề xuất vượt phạm vi cho phép nên bot không đặt gợi ý sửa; người xử lý "
    "sửa tay theo mô tả ở trên.":
        "### 🛡️ AI fix blocked\nThe agent's change goes beyond what is allowed, so the bot did not post it as a suggestion. "
        "Please fix it by hand, following the description above.",
    "⚠️ Agent kết luận **test lỗi thời** và đề xuất sửa file test — chỉ đặt dạng gợi ý, không đưa vào pull request sửa lỗi; "
    "người duyệt xác nhận kỳ vọng mới của test là đúng.":
        "⚠️ The agent concluded that **the test is outdated** and suggests changing it. This is only a suggestion and is not "
        "included in the fix pull request. Please confirm that the test's new expectation is correct.",
    "- dấu hiệu làm yếu test: {x}": "- sign of a weakened test: {x}",
    "bản sửa code với test gốc": "the code fix with the original tests",
    "test đã sửa (fail-to-pass: phải fail trên code trước PR, pass trên code của PR)":
        "the edited test (it must fail on the code before the PR and pass on the PR's code)",
    "### 🧪 Chạy thử bản sửa": "### 🧪 Fix test",
    "⏳ Đang chạy lại bước `{step}` trên máy riêng không có secret: {what}…":
        "⏳ Re-running step `{step}` on a separate machine without secrets: {what}…",
    "🧪 Không chạy thử bản sửa: {why}.": "🧪 Fix not tested: {why}.",
    "📏 Bản sửa: **{nf} file, {nl} dòng** thêm/xoá — bản sửa càng lớn càng cần xem kỹ.":
        "📏 Fix size: **{nf} file(s), {nl} line(s)** added or removed. The larger the fix, the more carefully you should review it.",
    "💡 Đã đặt **{n} gợi ý sửa** trực tiếp trên dòng code của PR — bấm *Apply suggestion* ở tab *Files changed* để áp dụng.":
        "💡 Suggestions posted on the PR's code: **{n}**. Click *Apply suggestion* in the *Files changed* tab to apply.",
    "📄 File nghi ngờ ({n})": "📄 Suspected files ({n})",
    "_Agent chưa chạy được: {x}_": "_The agent could not run: {x}_",
    "🧾 Dòng log mô hình chọn làm căn cứ": "🧾 Log lines the model selected",
    "🤖 Prompt cho AI agent": "🤖 Prompt for an AI agent",
    "Dán vào Claude Code (hoặc agent khác) đang mở repo ở commit lỗi:":
        "Paste into Claude Code (or another agent) with the repository open at the failing commit:",
    "bot áp đúng {n} thay đổi đề xuất vào nhánh mới và mở pull request vào nhánh của PR này (cần quyền ghi repo).":
        "the bot applies exactly the suggested changes ({n}) to a new branch and opens a pull request into this PR's branch "
        "(needs write access).",
    "{s} giây phân loại": "classified in {s}s",
    "agent {s} giây, {turns} bước, {tok} token": "agent {s}s, {turns} turns, {tok} tokens",
    "Bot chỉ đọc code, không tự sửa file. Loại lỗi: mô hình phân loại của đề tài":
        "The bot only reads code and never edits files. Failure type: dedicated classification model",
    "nguyên nhân và cách sửa: Claude Code": "root cause and fix: Claude Code",
    "người xử lý: quy tắc (CODEOWNERS / lịch sử commit / cấu hình nhóm)":
        "assignee: rules (CODEOWNERS, commit history, ci-triage.json)",
    # pull request sửa lỗi
    "Bot áp các thay đổi đã đề xuất trong bình luận phân tích lỗi CI của #{pr} (yêu cầu bởi `{who}`).\n\nFile: {files}\n\n"
    "Lưu ý: pull request do GITHUB_TOKEN tạo không tự kích hoạt workflow; hãy chạy lại CI hoặc gộp vào nhánh của PR để kiểm tra.":
        "The bot applied the changes suggested in the CI failure analysis of #{pr} (requested by `{who}`).\n\nFiles: {files}\n\n"
        "Note: GitHub does not start workflows for pull requests created with GITHUB_TOKEN. Re-run CI, or merge this into the "
        "PR's branch to check it.",
    "đã mở {url}": "opened {url}",
    # agent
    "Claude Code không trả JSON (mã {code}): {x}": "Claude Code did not return JSON (exit code {code}): {x}",
    "Chưa có dòng nguyên nhân (Colab chưa nạp mô hình dòng nguyên nhân?).": "The model selected no log lines.",
    "Không biết commit của lần chạy.": "The commit of this run is unknown.",
    # lý do không chạy thử
    "repo riêng tư": "the repository is private",
    "không xác định được giá trị `{x}`": "the value of `{x}` could not be determined",
    "phiên bản Java khai báo ngoài file workflow": "the Java version is set outside the workflow file",
    "không hiểu phiên bản Java `{x}`": "unrecognized Java version `{x}`",
    "không tìm thấy bước lỗi trong file workflow": "the failed step was not found in the workflow file",
    "bước `{x}` là một action, không phải lệnh": "step `{x}` is an action, not a command",
    "job chạy trên `{x}`, chỉ chạy thử được job Ubuntu": "the job runs on `{x}`; only Ubuntu jobs can be tested",
    "job dùng container hoặc service riêng": "the job has its own container or services",
    "bước lỗi dùng shell `{x}`": "the failed step uses the `{x}` shell",
    "lệnh của bước lỗi dùng biến hoặc secret của GitHub Actions": "the failed step uses GitHub Actions variables or secrets",
    "nhiều job lỗi với lệnh hoặc phiên bản Java khác nhau": "several jobs failed with different commands or Java versions",
    "không đọc được file workflow": "the workflow file could not be read",
    # kết quả chạy thử
    "⚠️ Không kết luận được: lỗi tải thư viện (đã thử {n} lần); có thể chạy lại job sau.":
        "⚠️ Inconclusive: a library could not be downloaded (tried {n} times). You can re-run the job later.",
    "⚠️ Không kết luận được: container chạy thử thiếu công cụ mà máy CI có sẵn.":
        "⚠️ Inconclusive: the test container lacks a tool that the CI machine has.",
    "⚠️ Không kết luận được: quá {n} phút.": "⚠️ Inconclusive: took more than {n} minutes.",
    "✅ Bản sửa code **chạy qua** bước `{step}`": "✅ The code fix **passes** step `{step}`",
    "❌ Bản sửa code **chưa qua** bước `{step}` ({status})": "❌ The code fix **still fails** step `{step}` ({status})",
    "{s} giây · test giữ nguyên bản gốc": "{s}s · tests unchanged",
    "Log chạy thử (test gốc)": "Test run log (original tests)",
    "❌ Test đã sửa **vẫn fail** trên code của PR (+ bản sửa) ({status}).":
        "❌ The edited test **still fails** on the PR's code (plus the fix) ({status}).",
    "⚠️ Test đã sửa pass trên code của PR; không lấy được code trước PR để kiểm tra fail-to-pass.":
        "⚠️ The edited test passes on the PR's code. The code before the PR was not available, so the bot could not check that "
        "the test fails there.",
    "⚠️ Test đã sửa pass trên code của PR; trên code trước PR không chạy được ({status}) nên chưa kết luận được fail-to-pass.":
        "⚠️ The edited test passes on the PR's code, but could not run on the code before the PR ({status}), so the bot can't "
        "tell whether it fails there.",
    "✅ Test đã sửa đạt **fail-to-pass**: fail trên code trước PR, pass trên code của PR → test kiểm tra đúng hành vi mới. "
    "Người duyệt vẫn cần xác nhận hành vi mới là đúng ý.":
        "✅ The edited test **fails on the code before the PR and passes on the PR's code**, so it does check the new behavior. "
        "Please still confirm that the new behavior is intended.",
    "⚠️ Test đã sửa **pass cả trên code trước PR** → không còn phân biệt hành vi cũ / mới, có thể đã bị làm yếu. Không nên áp.":
        "⚠️ The edited test **also passes on the code before the PR**, so it no longer tells the old and new behavior apart and "
        "may have been weakened. Applying it is not recommended.",
    "**Kiểm tra test đã sửa:** {x}": "**Edited test check:** {x}",
    "Log: code của PR + test đã sửa": "Log: PR's code + edited test",
    "Log: code trước PR + test đã sửa": "Log: code before the PR + edited test",
    "Chạy trên máy riêng không có secret": "Ran on a separate machine without secrets",
    "⚠️ Không chạy thử được ({link}).": "⚠️ The fix could not be tested ({link}).",
}
