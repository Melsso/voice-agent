from voice.sentences import SentenceChunker, split_sentences


def test_short_sentences_are_merged_with_the_next_one() -> None:
    chunker = SentenceChunker()
    assert chunker.feed("Hello there. ") == []
    assert chunker.feed("This is the second sentence. ") == [
        "Hello there. This is the second sentence."
    ]
    assert chunker.flush() is None


def test_text_deltas_are_cut_at_sentence_boundaries() -> None:
    chunker = SentenceChunker()
    assert chunker.feed("This is a fairly long first sentence") == []
    assert chunker.feed(". And another") == ["This is a fairly long first sentence."]
    assert chunker.flush() == "And another"
    assert chunker.flush() is None


def test_a_newline_ends_a_sentence() -> None:
    chunker = SentenceChunker()
    assert chunker.feed("A line that is long enough here\nnext") == [
        "A line that is long enough here"
    ]
    assert chunker.flush() == "next"


def test_split_sentences_returns_everything_including_the_tail() -> None:
    text = "One short. Two short. Three is a rather long closing sentence here."
    assert split_sentences(text) == [
        "One short. Two short.",
        "Three is a rather long closing sentence here.",
    ]
    assert split_sentences("Hi.") == ["Hi."]
    assert split_sentences("   ") == []