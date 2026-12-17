"""Bot phân tích CI: phần không cần mô hình, không gọi mạng (16/12/2026)."""
import ast
import base64
import gzip
import json
import re
import string
from pathlib import Path

import pytest

from project3.demo import agent, bot, catalog, lang, verify
from project3.demo.predict import preprocess

WF = """
name: Build
on: [push, pull_request]
jobs:
  test:
    name: Test JDK ${{ matrix.java }}
    runs-on: ubuntu-latest
    strategy: {matrix: {java: [17, 21]}}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with: {java-version: "${{ matrix.java }}", distribution: temurin}
      - name: Verify
        run: mvn -B verify
      - run: |
          ./gradlew check
          echo done
      - name: With secret
        run: ./deploy.sh
        env: {TOKEN: "${{ secrets.T }}"}
      - name: Module
        working-directory: sub dir
        env: {OPT: a b, FLAG: true}
        run: mvn test
  win:
    runs-on: windows-latest
    steps:
      - name: Win build
        run: mvn verify
  plain:
    runs-on: ubuntu-latest
    steps:
      - name: Lint
        uses: some/action@v1
      - name: Plain
        run: make
"""
EDIT = {"path": "src/main/java/A.java", "old_text": "a", "new_text": "b"}
TEST_EDIT = {"path": "src/test/java/ATest.java", "old_text": "a", "new_text": "b"}


def plan(step, jobs, edits=(EDIT,), wf=WF, pr=None):
    o = {"repo": "o/r", "head_sha": "s", "failed_steps": step, "failed_jobs": jobs, "workflow": "Build"}
    return verify.plan(wf, o, list(edits), bot.is_test, pr)


def test_plan_finds_command_and_matrix_java():
    p = plan("Verify", ["Test JDK 21"])
    assert (p["cmd"], p["java"], p["step"]) == ("mvn -B verify", "21", "Verify")


def test_plan_unnamed_step_uses_its_own_command():  # bản cũ rơi về `mvn -B verify`
    assert plan("Run ./gradlew check", ["Test JDK 17"])["cmd"].startswith("./gradlew check")


def test_plan_keeps_env_and_directory():
    assert plan("Module", ["Test JDK 17"])["cmd"] == "export OPT='a b'\nexport FLAG=true\ncd 'sub dir'\nmvn test"


def test_plan_default_java_and_test_edits():
    p = plan("Plain", ["plain"], [TEST_EDIT], pr={"number": 7, "base": {"sha": "b"}})
    assert p["java"] == "17" and p["edits"] == [] and p["base_sha"] == "b" and p["pr"] == 7


@pytest.mark.parametrize("step, jobs", [
    ("Verify", ["Test JDK 17", "Test JDK 21"]),  # hai phiên bản Java cùng lỗi
    ("With secret", ["Test JDK 17"]), ("Win build", ["win"]), ("Lint", ["plain"]), ("Không có", ["plain"])])
def test_plan_skips_when_unsure(step, jobs):
    with pytest.raises(verify.Skip):
        plan(step, jobs)


def test_plan_skips_without_workflow():
    for wf in (None, "a: [", "[]"):
        with pytest.raises(verify.Skip):
            plan("Verify", ["Test JDK 17"], wf=wf)


@pytest.mark.parametrize("code, text, want", [
    (0, "", "pass"), (1, "Tests run: 5, Failures: 1, Errors: 0", "test_fail"), (1, "There were failing tests", "test_fail"),
    (1, "COMPILATION ERROR", "compile_fail"), (1, "status code: 429", "infra"), (127, "gradle: command not found", "env"),
    (1, "SDK location not found", "env"), (None, "", "timeout"), (1, "BUILD FAILURE", "fail")])
def test_classify(code, text, want):
    assert verify.classify(code, text) == want


def test_apply_stays_inside_repo(tmp_path):
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "A.java").write_bytes(b"x\r\na\r\n")
    (tmp_path / "out").write_text("a")
    verify.apply(tmp_path / "r", [{"path": "A.java", "old_text": "a", "new_text": "b"}])
    assert (tmp_path / "r" / "A.java").read_bytes() == b"x\r\nb\r\n"
    with pytest.raises(SystemExit):
        verify.apply(tmp_path / "r", [{"path": "../out", "old_text": "a", "new_text": "b"}])


def test_report_text():
    r = {"status": "pass", "seconds": 9, "key": ["BUILD SUCCESS ```"], "tail": []}
    body = verify.fill(f"x\n{verify.VERIFY}\nchờ\n{verify.VERIFY}\ny", verify.render("Verify", {"A": r}, "u"))
    assert "chạy qua" in body and "chờ" not in body and body.startswith("x") and body.endswith("y")
    assert "Không kết luận được" in verify.render("Verify", {"A": {**r, "status": "timeout"}}, "u")
    weak = verify.render("Verify", {"B": r, "C": r}, "u")
    assert "Không nên áp" in weak


class GH:
    """GitHub giả: đường dẫn -> dữ liệu (hoặc hàm nhận tham số)."""
    def __init__(self, data):
        self.data, self.calls = data, []

    def get(self, path, **kw):
        self.calls.append((path, kw))
        v = self.data[path]
        return v(**kw) if callable(v) else v


def test_find_pr_from_fork():
    gh = GH({"/repos/o/r/pulls": [{"number": 1, "head": {"sha": "old"}}, {"number": 2, "head": {"sha": "s"}}]})
    run = {"pull_requests": [], "head_sha": "s", "head_branch": "fix", "head_repository": {"owner": {"login": "dev"}}}
    assert bot.find_pr(gh, "o/r", run) == 2
    assert gh.calls[0][1]["head"] == "dev:fix"
    assert bot.find_pr(gh, "o/r", {"pull_requests": [{"number": 9}]}) == 9


def test_bot_comments_per_workflow_and_pages():
    page1 = [{"id": i, "body": "x"} for i in range(99)] + [{"id": 99, "body": bot.MARK + bot.wf_mark("Lint")}]
    page2 = [{"id": 100, "body": bot.MARK + bot.wf_mark("Build")}, {"id": 101, "body": bot.MARK}]
    gh = GH({"/repos/o/r/issues/1/comments": lambda per_page, page: [page1, page2][page - 1]})
    assert [c["id"] for c in bot.bot_comments(gh, "o/r", 1, "Build")] == [100, 101]


@pytest.mark.parametrize("box", lang.BOX.values())
def test_fix_refuses_comment_not_from_bot(box):
    data = base64.b64encode(json.dumps([EDIT]).encode()).decode()
    body = f"{bot.MARK}\n- [x] {box}\n<!-- p3-fix:{data} -->"
    gh = GH({"/repos/o/r/collaborators/dev/permission": {"permission": "write"},
             "/repos/o/r/issues/comments/5": {"body": body, "user": {"type": "User"}, "issue_url": "x/1"}})
    with pytest.raises(SystemExit, match="không phải do bot"):
        bot.fix(gh, "o/r", 5, "dev")


def result(**kw):
    return {"repo": "o/r", "run_id": 1, "head_sha": "s", "workflow": "Build", "failed_jobs": ["test"], "failed_steps": "Verify",
            "seconds": 3, "cause_lines": [{"text": "[ERROR] cannot find symbol"}],
            "pred": {"l1": "du_an", "l2": "viet_code", "leaf": "compile", "p_leaf": .9}, "mc": {"answered": True}, **kw}


def test_comment_without_agent():
    c = bot.comment(result(), None, ("dev", "tác giả pull request"), {}, [], 0, "")
    assert "Lỗi biên dịch" in c and "<details open>" in c and "Claude Code" not in c and "p3-fix" not in c


def test_comment_in_vietnamese_without_download_lines():
    ok = "[INFO] Downloaded from central: https://repo.maven.apache.org/maven2/a.jar (189 kB at 2.8 MB/s)"
    bad = "[ERROR] Could not transfer artifact a:b:jar:1 from/to central"
    c = bot.comment(result(cause_lines=[{"text": bad}, {"text": ok}, {"text": "Download https://x/a.jar"}]),
                    None, (None, ""), {}, [], 0, "")
    assert "Lỗi ở dự án → Sửa code theo thông báo lỗi" in c and bad in c and "Download" not in c


def test_group_names_cover_label_tree():
    from project3.demo.predict import NAMES
    assert lang.GROUP["vi"].keys() == lang.GROUP["en"].keys() == NAMES.keys()
    assert lang.LEAF_EN.keys() == catalog.LEAF.keys()


def test_check_lines_drops_impossible_numbers():
    s = [{"path": "A", "line": 43}, {"path": "A", "line": 2}, {"path": "B", "line": 9}, {"path": "A", "line": None}]
    bot.check_lines(s, {"A": "x\ny\n"}.get)
    assert [x["line"] for x in s] == [None, 2, 9, None]
    bot.check_lines(None, None)


def test_comment_fix_box_needs_fix_workflow():
    r = {"answer": {"root_cause": "x.", "suggested_fix": "y", "needs_code_change": True, "suspects": []}}
    show = lambda on: bot.comment(result(), r, (None, ""), {}, [EDIT], 0, "", skip="lý do", fix_pr=on)
    assert "p3-fix:" in show(True) and "p3-fix:" not in show(False) and "Không chạy thử bản sửa: lý do" in show(True)


def test_agent_workspace_drops_claude_config(tmp_path):
    for p in (".claude/settings.json", "sub/.claude/settings.json", ".mcp.json", "src/A.java"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("{}")
    agent.strip_agent_config(tmp_path)
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["A.java"]


def test_preprocess_reads_log():
    p = Path(__file__).parent / "sample_run.json"  # có trong repo bot; ở repo đề tài lấy từ gói demo
    q = Path("data/demo_bundle/examples/31179342930.json.gz")
    if not p.exists() and not q.exists():
        pytest.skip("không có run mẫu")
    x = preprocess(json.loads(p.read_text(encoding="utf-8") if p.exists() else gzip.decompress(q.read_bytes())))
    assert x["chunks"] and x["rule"]["leaf"] == "compile" and x["failed_steps"]


# ---- ngôn ngữ của bình luận
VIET = re.compile("[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)


def test_every_message_has_english_text():
    """Mọi câu đi qua Msg / Skip / t trong code đều có bản dịch, cùng các chỗ điền giá trị."""
    used = {m for _, m, _ in bot.CHEAT}
    for mod in (bot, verify, agent):
        for n in ast.walk(ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("Msg", "Skip", "t") and n.args:
                if isinstance(n.args[0], ast.Constant):
                    used.add(n.args[0].value)
                else:  # chỉ được là biến chuyển tiếp, không phải f-string
                    assert isinstance(n.args[0], ast.Name), ast.unparse(n)
    assert used == lang.EN.keys()
    fields = lambda s: {f for _, f, _, _ in string.Formatter().parse(s) if f is not None}
    for vi, en in lang.EN.items():
        assert fields(vi) == fields(en) and not VIET.search(en), vi


def test_english_comment_has_no_vietnamese():
    agent_says = {"root_cause": "The method is missing. It fails.", "suggested_fix": "Add it.", "needs_code_change": True,
                  "fault": "test", "suspects": [{"path": "A.java", "line": 2, "reason": "calls it"}]}
    team, r = {"language": "en"}, {"answer": agent_says, "seconds": 2, "turns": 3, "in_tok": 1000}
    both = [EDIT, {**TEST_EDIT, "old_text": "assertTrue(x)"}]
    why = bot.scope_check([{**EDIT, "path": "pom.xml"}, TEST_EDIT], {**agent_says, "fault": "code"}, [])[1]
    who = ("dev", lang.Msg("tác giả pull request"))
    plan = {"step": "Verify", "edits": [EDIT], "test_edits": [TEST_EDIT]}
    for c in (bot.comment(result(), r, who, team, both, 1, "prompt", plan=plan),
              bot.comment(result(failed_steps=""), r, who, team, [], 0, "", rejected=why),
              bot.comment(result(), r, who, team, [EDIT], 0, "", skip=verify.Skip("repo riêng tư").msg),
              bot.comment(result(mc={"answered": False}), {"error": lang.Msg("Không biết commit của lần chạy.")}, who, team, [], 0, "")):
        assert not VIET.search(c), VIET.search(c)
        assert "Compilation error" in c and "pull request author" in c and "Project failure → Fix the code" in c
    assert len(why) == 4
    run = {"seconds": 9, "key": ["ok"], "tail": []}
    for a in ("pass", "fail", "infra", "env", "timeout"):
        for c in ({"A": a}, {"B": a}, {"B": "pass", "C": a}, {}):
            text = verify.render("Verify", {k: {**run, "status": v} for k, v in c.items()}, "u", "en")
            assert text and not VIET.search(text)


def test_language_setting(capsys):
    assert [lang.lang_of(x) for x in ({}, {"language": "EN "}, {"language": "vi"})] == ["vi", "en", "vi"]
    assert not capsys.readouterr().out
    assert lang.lang_of({"language": "fr"}) == "vi" and "fr" in capsys.readouterr().out


def test_fix_box_matches_comment_language():
    r = {"answer": {"root_cause": "x.", "needs_code_change": True}}
    for k, box in lang.BOX.items():
        assert f"- [ ] {box} — " in bot.comment(result(), r, (None, ""), {"language": k}, [EDIT], 0, "")
    wf = Path(__file__).parents[1] / ".github/workflows/fix.yml"  # chỉ có ở repo bot
    if wf.exists():
        assert all(f"- [x] {b}" in wf.read_text(encoding="utf-8") for b in lang.BOX.values())
