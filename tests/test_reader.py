"""The format's reader (turn/performance/reader.py): a golden test for each rule of the design book's Part 6.

Each case is an answer as a model might write it, and the beats it must become. Every case is read twice more, fed a
character at a time and in pieces of seven, and must come out the same: the reader works on a stream."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

import bodies
from embodied.sheet import Takes
from turn.performance.reader import Adjusted, Do, Mood, Reader, Say, grammar, read, read_calls, spelling


@dataclass(frozen=True)
class Rec:
    """An action as the reader sees it: a name, its other spellings, its arguments."""

    name: str
    also: tuple[str, ...] = ()
    takes: tuple[Takes, ...] = ()


REPERTOIRE = (
    Rec("WAG", ("WAG_TAIL",)),
    Rec("SIT"),
    Rec("SHAKE_PAW", ("HANDSHAKE", "HAND_SHAKE")),
    Rec("BARK_HARDER"),
    Rec("WALK", takes=(Takes("way", "forward", one_of=("forward", "back")), Takes("steps", 1, min=1, max=5))),
    Rec("TURN", takes=(Takes("deg", 90, min=-180, max=180),)),
)

WALK_1 = {"way": "forward", "steps": 1}

GOLDEN = [
    # A name in braces is an action; everything else is spoken.
    ("Hello there.", [Say("Hello there.")]),
    ("Hi {WAG} friend.", [Say("Hi"), Do("WAG", {}, "{WAG}"), Say("friend.")]),
    # An action happens at the place it is written.
    ("{SIT}Then I wait.", [Do("SIT", {}, "{SIT}"), Say("Then I wait.")]),
    ("Sitting now {SIT}", [Say("Sitting now"), Do("SIT", {}, "{SIT}")]),
    # Names without regard to case; a space or a hyphen is an underscore.
    ("{wag}", [Do("WAG", {}, "{wag}")]),
    ("{shake paw}", [Do("SHAKE_PAW", {}, "{shake paw}")]),
    ("{Shake-Paw}", [Do("SHAKE_PAW", {}, "{Shake-Paw}")]),
    ("{ shake_paw }", [Do("SHAKE_PAW", {}, "{ shake_paw }")]),
    # Other spellings are names too.
    ("{wag tail}", [Do("WAG", {}, "{wag tail}")]),
    ("{handshake}", [Do("SHAKE_PAW", {}, "{handshake}")]),
    ("{bark harder}", [Do("BARK_HARDER", {}, "{bark harder}")]),
    # The first words that are a name; the rest are its arguments.
    ("{WALK forward 3}", [Do("WALK", {"way": "forward", "steps": 3}, "{WALK forward 3}")]),
    ("{walk back}", [Do("WALK", {"way": "back", "steps": 1}, "{walk back}")]),
    ("{WALK steps=4}", [Do("WALK", {"way": "forward", "steps": 4}, "{WALK steps=4}")]),
    ("{TURN -45}", [Do("TURN", {"deg": -45}, "{TURN -45}")]),
    ("{TURN 1.5}", [Do("TURN", {"deg": 1.5}, "{TURN 1.5}")]),
    # A missing argument takes its default; one out of range is brought to the nearest allowed.
    ("{WALK}", [Do("WALK", WALK_1, "{WALK}")]),
    ("{WALK back 9}", [Do("WALK", {"way": "back", "steps": 5}, "{WALK back 9}")]),
    ("{TURN 400}", [Do("TURN", {"deg": 180}, "{TURN 400}")]),
    ("{WALK sideways}", [Do("WALK", WALK_1, "{WALK sideways}")]),
    ("{WALK forward lots}", [Do("WALK", WALK_1, "{WALK forward lots}")]),
    ("{WALK forward 2 more}", [Do("WALK", {"way": "forward", "steps": 2}, "{WALK forward 2 more}")]),
    # An unknown name is dropped, and the words on either side close up.
    ("Good {FLY} dog.", [Say("Good dog.")]),
    ("Good {} dog.", [Say("Good dog.")]),
    ("{FLY}", []),
    # A brace that never closes is words, with the brace taken out.
    ("Look {at this", [Say("Look at this")]),
    ("Look {at {WAG} that", [Say("Look at"), Do("WAG", {}, "{WAG}"), Say("that")]),
    # A closing brace with none open is taken out.
    ("a stray } brace", [Say("a stray brace")]),
    # A SAY ends at the end of a sentence.
    ("One. Two! Three? Four", [Say("One."), Say("Two!"), Say("Three?"), Say("Four")]),
    ('He said "yes." Then left.', [Say('He said "yes."'), Say("Then left.")]),
    ("  spaced   out \n words  ", [Say("spaced out words")]),
    # RoverByteOS's forms still read.
    ('Old ["sit"] and <"curious"> forms.', [Say("Old"), Do("SIT", {}, '["sit"]'), Say("and"), Mood("curious"), Say("forms.")]),
    ('["wag tail"]', [Do("WAG", {}, '["wag tail"]')]),
    ('Not ["fly"] at all.', [Say("Not at all.")]),
    # Both forms in one answer.
    ('{SIT} ["wag"]', [Do("SIT", {}, "{SIT}"), Do("WAG", {}, '["wag"]')]),
]

DROPPED = {
    "Good {FLY} dog.": ["{FLY}"],
    "Good {} dog.": ["{}"],
    "{FLY}": ["{FLY}"],
    'Not ["fly"] at all.': ['["fly"]'],
}

ADJUSTED = {
    "{WALK back 9}": [Adjusted("WALK", "steps", "9", 5)],
    "{TURN 400}": [Adjusted("TURN", "deg", "400", 180)],
    "{WALK sideways}": [Adjusted("WALK", "way", "sideways", "forward")],
    "{WALK forward lots}": [Adjusted("WALK", "steps", "lots", 1)],
    "{WALK forward 2 more}": [Adjusted("WALK", "", "more", None)],
}


def fed(answer: str, size: int) -> list:
    reader = Reader(REPERTOIRE)
    beats = []
    for i in range(0, len(answer), size):
        beats += reader.feed(answer[i : i + size])
    return beats + reader.finish()


@pytest.mark.parametrize("answer, beats", GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden(answer, beats):
    got, reader = read(answer, REPERTOIRE)
    assert got == beats
    assert reader.dropped == DROPPED.get(answer, [])
    assert reader.adjusted == ADJUSTED.get(answer, [])
    assert fed(answer, 1) == beats and fed(answer, 7) == beats


@pytest.mark.parametrize("answer, beats", GOLDEN, ids=[g[0] for g in GOLDEN])
def test_nothing_in_braces_ever_reaches_the_voice(answer, beats):
    for beat in read(answer, REPERTOIRE)[0]:
        if isinstance(beat, Say):
            assert "{" not in beat.text and "}" not in beat.text


def test_each_beat_is_handed_back_the_moment_it_is_whole():
    reader = Reader(REPERTOIRE)
    assert reader.feed("First sentence") == []
    assert reader.feed(". ") == [Say("First sentence.")]
    assert reader.feed("Now {W") == []
    assert reader.feed("AG}") == [Say("Now"), Do("WAG", {}, "{WAG}")]
    assert reader.feed(" and more") == []
    assert reader.finish() == [Say("and more")]


def test_a_tool_call_is_a_beat_at_the_place_it_was_made():
    beats, reader = read_calls(
        ["Let me sit ", ("sit", {}), "down now. ", ("walk", {"steps": 9}), ("fly", {}), "Done."],
        REPERTOIRE,
    )
    assert beats == [
        Say("Let me sit"),
        Do("SIT", {}, "sit({})"),
        Say("down now."),
        Do("WALK", {"way": "forward", "steps": 5}, "walk({'steps': 9})"),
        Say("Done."),
    ]
    assert reader.dropped == ["fly({})"]
    assert reader.adjusted == [Adjusted("WALK", "steps", "9", 5)]


def test_an_argument_a_call_does_not_take_is_let_go():
    beats, reader = read_calls([("turn", {"deg": "30", "speed": 2})], REPERTOIRE)
    assert beats == [Do("TURN", {"deg": 30}, "turn({'deg': '30', 'speed': 2})")]
    assert reader.adjusted == [Adjusted("TURN", "speed", "2", None)]


def test_a_name_is_matched_as_it_is_spelled():
    assert spelling("shake paw") == spelling("Shake-Paw") == spelling(" shake__paw ") == "SHAKE_PAW"


def test_the_grammar_offers_only_the_names_it_is_given():
    g = grammar(REPERTOIRE)
    assert 'a-walk ::= "WALK" (" " ("forward" | "back"))? (" " int)?' in g
    assert 'a-turn ::= "TURN" (" " int)?' in g
    for rec in REPERTOIRE:
        assert f'"{rec.name}"' in g
    assert "WAG_TAIL" not in g and "HANDSHAKE" not in g  # a small model writes each name one way
    assert 'words  ::= [^{}]+' in g
    small = grammar([REPERTOIRE[0], REPERTOIRE[1]])
    assert '"SHAKE_PAW"' not in small and '"WAG"' in small


def test_it_reads_a_bodys_own_actions():
    """The reader takes the sheet's own records; nothing here names a kind of body."""
    found = bodies.without_hardware()
    assert found
    sheet = found[0].sheet
    action = sheet.actions[0]
    beats, reader = read(f"Watch. {{{action.name.lower().replace('_', ' ')}}} There.", sheet.actions)
    assert [type(b) for b in beats] == [Say, Do, Say] and beats[1].name == action.name
    assert reader.dropped == []


def test_a_mood_it_is_handed_may_be_written_in_braces():
    from turn.performance.reader import Mood, Reader

    class Rec:
        def __init__(self, name):
            self.name, self.also, self.takes = name, (), ()

    reader = Reader([Rec("WAG")], moods=["CURIOUS", "calm"])
    beats = reader.feed("{Curious} Oh? {calm} {WAG} {sleepy} ") + reader.finish()
    assert beats[0] == Mood("curious") and Mood("calm") in beats
    assert reader.dropped == ["{sleepy}"]
    assert Reader([Rec("CALM")], moods=["CALM"]).feed("{calm}")[0].name == "CALM"  # an action of the name wins
