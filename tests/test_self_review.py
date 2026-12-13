"""The reviewer only says what is in the diff, and says it plainly."""
import textwrap

from app.coding.code_graph import build_graph
from app.coding.self_review import names_touched, review_diff

DIFF = textwrap.dedent("""\
    --- a/app/core/auth.py
    +++ b/app/core/auth.py
    @@ -3,7 +3,14 @@
     def validate_token(token):
    -    return bool(token)
    +    print("checking", token)
    +    try:
    +        return bool(token)
    +    except:
    +        pass
    +
    +
    +def login(user, token, remember=False):
    +    return validate_token(token)
""")


def test_the_review_finds_the_things_a_test_will_not():
    review = review_diff(DIFF)
    rules = {finding.rule for finding in review.findings}
    assert "debug-output" in rules
    assert "bare-except" in rules
    assert "swallowed-error" in rules


def test_every_finding_quotes_a_line_from_the_diff():
    review = review_diff(DIFF)
    diff_lines = {line[1:].strip() for line in DIFF.splitlines() if line.startswith("+")}
    for finding in review.findings:
        # A two-line finding quotes both lines, joined; each part must be real.
        parts = [part.strip() for part in finding.evidence.split(" / ")]
        for part in parts:
            assert part in diff_lines, finding.render()


def test_a_clean_diff_has_no_fixes():
    clean = "--- a/x.py\n+++ b/x.py\n@@ -1 +1,2 @@\n+def helper(value):\n+    return value * 2\n"
    review = review_diff(clean)
    assert review.fixes == []


def test_a_skipped_test_is_a_fix_not_a_note():
    diff = ("--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1,2 +1,3 @@\n"
            "+@pytest.mark.skip\n def test_x():\n     assert True\n")
    review = review_diff(diff)
    assert any(f.rule == "skipped-test" and f.severity == "fix" for f in review.findings)


def test_a_secret_in_the_source_is_caught():
    diff = '--- a/app/config.py\n+++ b/app/config.py\n@@ -1 +1,2 @@\n+API_KEY = "sk-live-abcdef123456"\n'
    review = review_diff(diff)
    assert any(f.rule == "secret" for f in review.findings)


def test_a_changed_signature_with_untouched_callers_is_reported(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "auth.py").write_text(
        "def validate(token):\n    return token\n", encoding="utf-8"
    )
    (tmp_path / "app" / "service.py").write_text(
        "from app.auth import validate\n\n\ndef login(token):\n    return validate(token)\n",
        encoding="utf-8",
    )
    graph = build_graph(tmp_path)
    diff = textwrap.dedent("""\
        --- a/app/auth.py
        +++ b/app/auth.py
        @@ -1,2 +1,2 @@
        -def validate(token):
        +def validate(token, strict=False):
             return token
    """)
    review = review_diff(diff, graph=graph, touched_files=["app/auth.py"])
    finding = next(f for f in review.findings if f.rule == "signature-change")
    assert finding.severity == "fix"
    assert "app/service.py" in finding.message


def test_a_signature_change_with_callers_updated_is_quiet(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "auth.py").write_text(
        "def validate(token):\n    return token\n", encoding="utf-8"
    )
    (tmp_path / "app" / "service.py").write_text(
        "from app.auth import validate\n\n\ndef login(token):\n    return validate(token)\n",
        encoding="utf-8",
    )
    graph = build_graph(tmp_path)
    diff = textwrap.dedent("""\
        --- a/app/auth.py
        +++ b/app/auth.py
        @@ -1,2 +1,2 @@
        -def validate(token):
        +def validate(token, strict=False):
             return token
    """)
    review = review_diff(diff, graph=graph,
                         touched_files=["app/auth.py", "app/service.py"])
    assert not any(f.rule == "signature-change" for f in review.findings)


def test_names_touched_reads_the_diff():
    assert "login" in names_touched(DIFF)
