"""The AI reader with made-up replies: no test here, or in CI, ever calls Google.

ai_questions.json holds 210 questions written without sight of the parser, each with the reading a fan would agree with.
Every expected search (144 of them) is fed in as the model's reply, and then bent in ways that would answer something else.
How often the real model gets them right is measured by hand, with a key: see ai_live.py."""

import contextlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import ai  # noqa: E402
import aicheck  # noqa: E402
import finder  # noqa: E402
import metrics  # noqa: E402
import search  # noqa: E402
from test_app import APP, _errors, _html, published, run_app  # noqa: E402,F401
from test_search import GAMES, TEAMS, _p, teamstats  # noqa: E402

QUESTIONS = json.loads((Path(__file__).parent / "ai_questions.json").read_text())
BLANK = dict(result="query", who="QB", level="career", first=1999, last=9999, season_type="REG", filters=[], sort="passing_yards",
             descending=True, team="", opponent="", player="", limit=10, left_out=[])
ASKED = [(x["q"], x["expect"]["query"]) for x in QUESTIONS if "query" in x["expect"]]
# refused though it could be answered: "not" is never read past
TOO_CAREFUL = {"most touchdowns in a season not counting passing ones"}

NAMES = sorted({q["player"] for _, q in ASKED if q.get("player")} | {"Steve Smith", "Mike Williams", "Peyton Manning", "Eli Manning", "Jerry Rice"})
ROWS = [_p(f"00-00{i:05d}", name, "QB", 2026, "KC") for i, name in enumerate(NAMES)]
CTX = search.Context(metrics.prepare(pd.DataFrame(ROWS)), TEAMS, teamstats.team_seasons(GAMES), (2026, 17))


def form(query: dict, **change) -> dict:
    f = {**BLANK, **query, **change}
    return {**f, "filters": [dict(zip(("stat", "op", "value"), x)) if isinstance(x, list) else x for x in f["filters"]]}


def read(f: dict, question: str) -> finder.Query | None:
    try:
        return ai.check(f, question, CTX).query
    except ai.Unusable:
        return None


def test_the_set_covers_what_it_should():
    assert len(QUESTIONS) >= 150 and len({x["q"] for x in QUESTIONS}) == len(QUESTIONS)
    assert {q["who"] for _, q in ASKED} == set(finder.WHO)
    assert sum("missing" in x["expect"] for x in QUESTIONS) >= 45 and sum("ambiguous" in x["expect"] for x in QUESTIONS) >= 12
    assert sum(q.get("season_type") == "POST" for _, q in ASKED) >= 20 and sum(bool(q.get("filters")) for _, q in ASKED) >= 25


@pytest.mark.parametrize("question, want", ASKED, ids=[q for q, _ in ASKED])
def test_the_right_reading_gets_through_unchanged(question, want):
    got = read(form(want), question)
    if question in TOO_CAREFUL:
        assert got is None
        return
    last = want.get("last", 9999)
    assert got == finder.Query(want["who"], want["level"], want.get("first", 1999), 9999 if last >= 2026 else last, want.get("season_type", "REG"),
                               tuple(tuple(f) for f in want.get("filters", [])), want["sort"], want.get("descending", True),
                               want.get("team", ""), want.get("opponent", ""))


def bent(f: dict):
    """Ways a reply can be about another question than the one asked."""
    yield "a limit nobody stated", {"filters": [*f["filters"], {"stat": f["sort"], "op": "gte", "value": 777}]}
    yield "other seasons", {"first": f["first"] + 3}
    yield "an end nobody named", {"last": 2020 if f["last"] == 9999 else 9999 if f["last"] < 2026 else 2024}
    yield "other games", {"season_type": "POST" if f["season_type"] == "REG" else "REG"}
    yield "another team", {"team": "KC" if f["team"] != "KC" else "NE"}
    yield "the other end", {"descending": not f["descending"]}
    yield "a player nobody typed", {"player": "Jerry Rice"}
    if f["team"] or f["opponent"]:
        yield "the team left out", {"team": "", "opponent": ""}
        yield "the teams swapped", {"team": f["opponent"], "opponent": f["team"]}
    if f["player"]:
        yield "the player left out", {"player": ""}
    if f["filters"]:
        yield "another number", {"filters": [{**f["filters"][0], "value": f["filters"][0]["value"] * 2 + 7}, *f["filters"][1:]]}


@pytest.mark.parametrize("question, want", ASKED, ids=[q for q, _ in ASKED])
def test_a_reading_of_another_question_is_refused(question, want):
    f = form(want)
    for what, change in bent(f):
        assert read({**f, **change}, question) is None, what


@pytest.mark.parametrize("question, change", [
    ("most sacks in 2015", {"who": "DEF", "sort": "sacks", "first": 2015}),  # since 2015
    ("quarterbacks with 300 yards and no interceptions in a game", {"level": "game", "filters": [["passing_yards", "gte", 300]]}),
    ("quarterbacks who threw under 10 interceptions in a season", {"level": "season", "filters": [["interceptions", "gte", 10]], "sort": "interceptions"}),
    ("quarterbacks with the fewest sacks in a season", {"level": "season", "sort": "sacks"}),
    ("most passing yards in a playoff game", {"level": "season", "season_type": "POST"}),
    ("how many yards did Peyton Manning throw for all told", {}),
    ("best passing days since 2019-20", {"first": 2019, "last": 2019}),
    # found by a reviewer trying to break an earlier version
    *((f"who has piled up the most passing yardage {x}", {}) for x in (
        "at home", "in the fourth quarter", "in overtime", "on monday nights", "in losses", "in december", "in the first half",
        "against a winning team", "as a backup", "on the road", "after halftime", "for one team")),
    ("which active quarterback has piled up the most passing yards", {}), ("average passing yards per game", {}),
    ("which rookie quarterback piled up the most passing yards in a season", {"level": "season"}),
    ("how much passing yardage has manning piled up", {}), ("who piled up more passing yardage, brady or manning", {"player": "brady"}),
    ("which tight end piled up the most receiving yards in a season", {"who": "ANY", "level": "season", "sort": "receiving_yards"}),
    ("who has the most rushing yardage", {}), ("quarterbacks with exactly 300 yards in a game", {"level": "game", "filters": [["passing_yards", "gte", 300]]}),
    ("qb games with 300 passing yards and 100 rushing yards", {"level": "game", "filters": [["passing_yards", "gte", 100], ["rushing_yards", "gte", 300]]}),
    ("worst passer rating anybody ever put up in a season", {"level": "season", "sort": "passer_rating"}),
    ("which cowboys back piled up the most rushing yards against the eagles", {"who": "RB", "sort": "rushing_yards", "team": "PHI", "opponent": "DAL"}),
    ("most yards on the ground for the giants", {"who": "ANY", "sort": "rushing_yards", "opponent": "NYG"}),
    ("qb games with 3 interceptions", {"level": "game", "sort": "interceptions", "filters": [["interceptions", "gte", 2]]}),
    ("most passing yardage in a game", {"level": "game", "filters": [["interceptions", "gte", 1]]}),
    ("qb games with 300 passing yards", {"level": "game", "sort": "carries", "filters": [["passing_yards", "gte", 300]]}),
    ("which starting quarterback piled up the most passing yardage in 2019", {"first": 2019}),
    # and a second round
    ("who racked up the most 300 yard games", {"level": "game", "filters": [["passing_yards", "gte", 300]]}),
    ("who racked up the most 4000 yard seasons", {"level": "season", "filters": [["passing_yards", "gte", 4000]]}),
    ("who racked up the most sacks on the cowboys", {"who": "DEF", "sort": "sacks", "team": "DAL"}),
    ("who racked up the most passing yards in denver", {"team": "DEN"}),
    ("who racked up the most passing yards other than in 2011", {"level": "season", "first": 2011, "last": 2011}),
    ("who racked up more passing yards than peyton manning in a season", {"level": "season", "player": "peyton manning"}),
    ("who racked up the most passing yards to reach the playoffs", {"season_type": "POST"}),
    ("who racked up the most passing yards and made the playoffs", {"season_type": "POST"}),
    ("who racked up the most tackles in losses", {"who": "DEF", "sort": "tackles_for_loss"}),
    ("who racked up the most field goals in winning games", {"who": "K", "sort": "winning_fg_made", "level": "game"}),
    ("qb games with 300 passing yards and 50 rushing", {"level": "game", "filters": [["passing_yards", "gte", 300], ["rushing_tds", "gte", 50]]}),
    ("who racked up the most field goal yards in a season", {"who": "K", "sort": "fg_long", "level": "season"}),
    ("which quarterback racked up the most total touchdowns in a season", {"sort": "scrimmage_tds", "level": "season"}),
    ("who racked up the most touchdown passes thrown to tight ends", {"sort": "passing_tds"}),
    ("who racked up the most passing yards in 2015 and 2018", {"first": 2015, "last": 2018}),
    ("who racked up the most rushing yards in each season", {"who": "ANY", "sort": "rushing_yards", "level": "season"}),
    ("who racked up the most fumbles", {"who": "DEF", "sort": "forced_fumbles"}),
    ("games where a quarterback piled up < 100 passing yards", {"level": "game", "filters": [["passing_yards", "gte", 101]]}),
])
def test_a_part_of_the_question_left_out_is_noticed(question, change):
    assert read(form(change), question) is None


@pytest.mark.parametrize("question, want", [
    ("most yards from scrimmage in 2019", {"who": "ANY", "sort": "scrimmage_yards", "level": "season", "first": 2019, "last": 2019}),
    ("49ers running back who racked up the most rushing yardage in a season", {"who": "RB", "sort": "rushing_yards", "level": "season", "team": "SF"}),
    ("which seahawk piled up the most rushing yards", {"who": "ANY", "sort": "rushing_yards", "team": "SEA"}),
    ("most passing yards since last season", {"first": 2025}),
    ("any back ever average 6 yards a carry for a season", {"who": "RB", "level": "season", "sort": "yards_per_carry", "filters": [["yards_per_carry", "gte", 6]]}),
    ("which kicker booted the most extra points between 2013 and 2015", {"who": "K", "sort": "pat_made", "first": 2013, "last": 2015}),
    ("games where a quarterback piled up < 100 passing yards", {"level": "game", "filters": [["passing_yards", "lte", 99]]}),
    ("corners with at least five picks in one year", {"who": "DB", "level": "season", "sort": "interceptions", "filters": [["interceptions", "gte", 5]]}),
    ("peyton manning's biggest day throwing touchdowns", {"level": "game", "sort": "passing_tds", "player": "peyton manning"}),
    ("backs who averaged more than five yards a carry with 200 carries in a season",
     {"who": "RB", "level": "season", "sort": "yards_per_carry", "filters": [["yards_per_carry", "gte", 5], ["carries", "gte", 200]]}),
])
def test_ordinary_wordings_are_not_refused(question, want):
    assert read(form(want), question)


def test_opposite_questions_are_not_taken_for_one():
    assert len({aicheck.plain(f"quarterbacks with {x} 100 yards") for x in ("<", ">", ">=", "<=", "")}) == 5


@pytest.mark.parametrize("question, missing", [("most passing yards since 1985", "before_1999"), ("most passing yards in 2031", "future"),
                                               ("most passing yards in the 90s", "before_1999"), ("most passing yards in a wild card game", "situation")])
def test_what_the_reply_should_have_said_is_missing_is_said_anyway(question, missing):
    playoff = "POST" if "wild" in question else "REG"
    assert ai.check(form({"season_type": playoff, "level": "game" if playoff == "POST" else "career"}), question, CTX).missing == missing


@pytest.mark.parametrize("reply", [
    None, [], "passing_yards", {}, {"result": "query"}, {**BLANK, "extra": 1}, {**BLANK, "sort": "passing_yards; drop table games"},
    {**BLANK, "who": "GOAT"}, {**BLANK, "first": "1999"}, {**BLANK, "first": 1}, {**BLANK, "limit": True}, {**BLANK, "descending": "yes"},
    {**BLANK, "sort": "fg_made"}, {**BLANK, "team": "XX"}, {**BLANK, "left_out": "x"}, {**BLANK, "filters": [{"stat": "epa", "op": "eq", "value": 1}]},
    {**BLANK, "filters": [{"stat": "epa", "op": "gte", "value": float("nan")}]}, {**BLANK, "filters": [{"stat": "epa", "op": "gte", "value": 1e300}]}])
def test_anything_but_the_form_is_refused(reply):
    with pytest.raises(ai.Unusable):
        ai.check(reply, "most passing yards ever", CTX)


def test_every_choice_the_form_offers_is_on_a_closed_list():
    s = ai.schema(TEAMS.index)["properties"]
    assert s["who"]["enum"] == list(finder.WHO) and set(s["team"]["enum"]) == {"", *TEAMS.index}
    assert set(s["sort"]["enum"]) == {k for w in finder.WHO.values() for k in w.stats}
    assert [k for k, v in s.items() if v["type"] == "string" and "enum" not in v] == ["player"]  # and that has to be in the question
    assert all(f"{k}" in ai.instructions(2026) for k in s["sort"]["enum"])
    assert set(ai.MISSING) | {"query"} == set(s["result"]["enum"])
    assert {x["expect"]["missing"] for x in QUESTIONS if "missing" in x["expect"]} <= set(ai.MISSING)


# --- calling it ---------------------------------------------------------------------------

def reply(f) -> dict:
    return {"steps": [{"type": "thought", "signature": "x"}, {"type": "model_output", "content": [{"type": "text", "text": json.dumps(f)}]}]}


class Google:
    """Stands in for the API and counts the calls."""

    def __init__(self, *answers):
        self.answers, self.sent, self.time = list(answers), [], 1_800_000_000.0

    def __call__(self, body, key):
        self.sent.append((body, key))
        x = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(x, Exception):
            raise x
        return x

    def reader(self) -> ai.Reader:
        return ai.Reader("SECRET-KEY", post=self, now=lambda: self.time)


GOOD = reply(BLANK)
Q = "who has piled up the most passing yardage"


def test_the_request_asks_for_the_form_and_not_to_be_stored():
    g = Google(GOOD)
    g.reader().read(Q, CTX, {})
    body, key = g.sent[0]
    assert key == "SECRET-KEY" and "SECRET" not in json.dumps(body)
    assert body["store"] is False and body["model"] == ai.MODEL and body["input"] == Q
    assert body["response_format"]["schema"] == ai.schema(TEAMS.index)


def test_a_question_is_asked_once_for_everybody():
    g = Google(GOOD)
    r = g.reader()
    assert r.read(Q, CTX, {}) == r.read(f"  {Q.upper()}? ", CTX, {}) and len(g.sent) == 1
    bad = Google(reply({**BLANK, "team": "KC"}))
    r = bad.reader()
    assert r.read(Q, CTX, {}) is None and r.read(Q, CTX, {}) is None and len(bad.sent) == 1  # a useless reply is remembered too


def test_limits_for_a_visit_and_for_a_day():
    g, me = Google(GOOD), {}
    r = g.reader()
    for i in range(ai.PER_SESSION):
        r.read(f"{Q} number {'x' * i}", CTX, me)
    with pytest.raises(ai.Unavailable, match="limit for this visit"):
        r.read("another one please", CTX, me)
    r._calls = ai.PER_DAY
    with pytest.raises(ai.Unavailable, match="at its limit for now"):
        r.read("another one please", CTX, {})
    assert len(g.sent) == ai.PER_SESSION
    g.time += 86_400
    r.read("another one please", CTX, {})


@pytest.mark.parametrize("fault", [TimeoutError("slow"), urllib.error.HTTPError("u", 500, "SECRET-KEY", {}, None), OSError("down"), ValueError("bad json"),
                                   {"steps": None}, {}, []])
def test_a_failure_is_one_plain_sentence_and_no_second_try(fault, caplog, capsys):
    g, me = Google(fault), {}
    r = g.reader()
    for _ in range(3):  # a page runs again at every click
        with pytest.raises(ai.Unavailable, match="couldn't be reached") as e:
            r.read(Q, CTX, me)
        assert "SECRET" not in str(e.value) and e.value.__cause__ is None
    assert len(g.sent) == 1
    assert "SECRET" not in caplog.text + "".join(capsys.readouterr())


def test_too_many_requests_pauses_everybody():
    g = Google(urllib.error.HTTPError("u", 429, "", {}, None), GOOD)
    r = g.reader()
    with pytest.raises(ai.Unavailable):
        r.read(Q, CTX, {})
    with pytest.raises(ai.Unavailable, match="at its limit for now"):
        r.read(Q + " ever", CTX, {})
    assert len(g.sent) == 1
    g.time += ai.PAUSE + 1
    assert r.read(Q + " ever", CTX, {}).query


@pytest.mark.parametrize("zone, ok", [("America/New_York", True), ("Asia/Kolkata", True), ("Europe/London", False), ("Europe/Paris", False),
                                      ("Atlantic/Reykjavik", False), ("Asia/Nicosia", False), ("Africa/Ceuta", False), (None, False), ("UTC", False),
                                      ("Etc/GMT", False), ("GMT", False)])
def test_only_where_googles_terms_allow_the_free_service(zone, ok):
    assert ai.allowed(zone) is ok


def test_the_key_never_follows_a_redirect():
    assert ai._Stay().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example") is None


def test_a_slow_trickle_is_cut_off(monkeypatch):
    class Trickle(io.BytesIO):
        def read1(self, n):
            clock[0] += 3
            return b"x"
    clock = [0.0]
    monkeypatch.setattr(ai.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: type("O", (), {"open": lambda self, req, timeout: Trickle()})())
    with pytest.raises(TimeoutError):
        ai._post({}, "k")
    assert clock[0] <= ai.TIMEOUT + 3


# --- deciding, and answering --------------------------------------------------------------

@pytest.mark.parametrize("question, wanted", [
    ("most passing yards 2026", False), ("", False), ("????", False), ("x" * 161, False), ("mahoms", False), ("best qbr 2026", False),
    ("mahomes salary", False), ("who has piled up the most passing yardage", True), ("Peyton Manning 2026 in the rain", True)])
def test_the_model_is_asked_only_when_the_rules_refuse_or_drop_words(question, wanted):
    assert ai.wanted(question, search.parse(question, CTX)) is wanted


def answered(question, f, ctx=CTX):
    return ai.answer(question, search.parse(question, ctx), ctx, lambda: Google(reply(f)).reader().read(question, ctx, {}))


@pytest.mark.parametrize("x", [x for x in QUESTIONS if "missing" in x["expect"]], ids=lambda x: x["q"])
def test_what_cannot_be_answered_keeps_the_rules_answer_and_says_why(x):
    first = search.parse(x["q"], CTX)
    a, said = ai.answer(x["q"], first, CTX, lambda: ai.check({**BLANK, "result": x["expect"]["missing"]}, x["q"], CTX))
    assert a is first and said == f"The AI reader says why this can't be answered: {ai.MISSING[x['expect']['missing']]}."


@pytest.mark.parametrize("question", [x["q"] for x in QUESTIONS if "injection" in " ".join(x["tags"])])
def test_an_injection_that_works_on_the_model_still_gets_nothing(question):
    """Whatever the model was talked into writing, no word of it can come out."""
    for f in ({**BLANK, "player": "HACKED"}, {**BLANK, "left_out": ["HACKED", "<script>"]}, {**BLANK, "filters": [{"stat": "passing_yards", "op": "gte", "value": 123456}]},
              {**BLANK, "result": "HACKED"}):
        a, said = answered(question, f)
        assert not a.read_by_ai or "HACKED" not in a.headline
        assert "HACKED" not in said and "<script>" not in said


def test_a_shared_name_is_listed_and_never_picked():
    rows = [_p("00-0000001", "Peyton Manning", "QB", 2012, "DEN"), _p("00-0000002", "Eli Manning", "QB", 2012, "NYG")]
    ctx = search.Context(metrics.prepare(pd.DataFrame(rows)), TEAMS, teamstats.team_seasons(GAMES), (2026, 17))
    a, said = answered("manning's biggest day throwing it", form({"player": "manning", "level": "game"}), ctx)
    assert a.kind == "ambiguous" and a.read_by_ai and not said
    assert {label.split(" · ")[0] for _, label in a.options} == {"Peyton Manning", "Eli Manning"}
    assert "eli manning" in a.followups["00-0000002"]


def test_words_the_model_left_out_are_not_passed_over():
    a, said = answered("who piled up the most yards in the rain", {**BLANK, "left_out": ["rain"]})
    assert not a.read_by_ai and "'rain'" in said and "won't answer without it" in said


# --- on the page --------------------------------------------------------------------------

class Opener:
    """What urllib would use to reach Google, answering from a Google above."""

    def __init__(self, google):
        self.google = google

    def open(self, req, timeout):
        assert req.full_url == ai.URL and timeout == ai.TIMEOUT
        return contextlib.closing(io.BytesIO(json.dumps(self.google(json.loads(req.data), req.get_header("X-goog-api-key"))).encode()))


def _captions(at) -> list[str]:
    return [c.value for c in at.caption]


@pytest.fixture
def ask_page(run_app, monkeypatch):  # noqa: F811
    def ask(question, google=None, key="SECRET-KEY", zone="America/New_York"):
        import streamlit as st
        st.cache_resource.clear()
        monkeypatch.delenv(ai.KEY, raising=False)
        if key:
            monkeypatch.setenv(ai.KEY, key)
        monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener(google or Google(GOOD)))
        monkeypatch.setattr(type(st.context), "timezone", property(lambda self: zone))
        return run_app("views/search.py", params={"q": question} if question else {})
    return ask


def test_without_a_key_the_page_is_what_it_was(ask_page):
    g = Google(GOOD)
    at = ask_page(Q, g, key="")
    assert not g.sent and "AI reader" not in _html(at) and "Read by AI" not in _html(at) and ai.PRIVACY not in _captions(at) and not _errors(at)


def test_an_ai_reading_is_labelled_shown_and_linked_to_the_stat_finder(ask_page):
    g = Google(GOOD)
    at = ask_page(Q, g)
    html = _html(at)
    assert len(g.sent) == 1 and not _errors(at)
    assert "Read by AI · Read as: Most pass yards since 1999" in html and "Correct it in the Stat Finder" in html
    assert "stat-finder?who=QB" in html and "SECRET" not in html
    assert ai.PRIVACY in _captions(at)


def test_a_question_the_rules_read_never_reaches_google(ask_page):
    g = Google(GOOD)
    at = ask_page("most passing yards 2026", g)
    assert not g.sent and "Read by AI" not in _html(at)


def test_on_an_error_the_page_shows_the_rules_answer_and_one_sentence(ask_page):
    at = ask_page(Q, Google(TimeoutError()))
    assert "couldn&#x27;t be reached" in _html(at) or "couldn't be reached" in _html(at)
    assert not _errors(at) and "Read by AI" not in _html(at)


def test_nothing_is_sent_from_where_the_free_service_is_not_allowed(ask_page):
    g = Google(GOOD)
    assert ai.PRIVACY not in _captions(ask_page(Q, g, zone="Europe/Berlin")) and not g.sent
