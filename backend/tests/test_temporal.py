from datetime import UTC, date, datetime, time

import pytest


@pytest.mark.parametrize(
    ("phrase", "day"),
    [
        ("tomorrow", 8),
        ("next Friday", 11),
        ("in two weeks", 21),
        ("завтра", 8),
        ("через две недели", 21),
    ],
)
def test_relative_phrases_use_the_madrid_day_and_keep_provenance(phrase: str, day: int) -> None:
    from app.domains.temporal import resolve

    now = datetime(2026, 12, 6, 23, 30, tzinfo=UTC)
    result = resolve(phrase, now=now)
    assert result.local_date == date(2026, 12, day)
    assert result.original == phrase
    assert result.timezone == "Europe/Madrid"
    assert result.anchor == now
    assert result.instant is None


def test_vague_period_and_date_range_do_not_become_instants() -> None:
    from app.domains.temporal import resolve

    now = datetime(2026, 12, 7, tzinfo=UTC)
    result = resolve("before summer", now=now)
    assert (result.kind, result.local_date, result.end_date) == (
        "vague",
        date(2026, 12, 7),
        date(2027, 6, 1),
    )
    assert result.instant is None
    assert result.confidence < 1
    window = resolve("from tomorrow to next Friday", now=now)
    assert (window.local_date, window.end_date) == (date(2026, 12, 8), date(2026, 12, 12))


@pytest.mark.parametrize(
    ("phrase", "problem", "utc_options"),
    [
        ("2027-03-28 at 02:30", "nonexistent_time", ()),
        ("2027-10-31 at 02:30", "ambiguous_time", (0, 1)),
        ("03/04/2027", "ambiguous_date", ()),
    ],
)
def test_unsafe_calendar_times_are_not_guessed(
    phrase: str,
    problem: str,
    utc_options: tuple[int, ...],
) -> None:
    from app.domains.temporal import resolve

    result = resolve(phrase, now=datetime(2027, 3, 1, tzinfo=UTC))
    assert result.problem == problem
    assert result.instant is None
    assert tuple(value.hour for value in result.alternatives) == utc_options


def test_recurring_local_time_keeps_utc_offset_changes_and_exceptions() -> None:
    from app.domains.temporal import Series, occurrences

    series = Series(
        start=date(2027, 3, 21),
        at=time(9),
        frequency="weekly",
        exceptions=frozenset({date(2027, 3, 28)}),
    )
    results = occurrences(series, start=date(2027, 3, 21), end=date(2027, 4, 5))
    assert [item.instant for item in results] == [
        datetime(2027, 3, 21, 8, tzinfo=UTC),
        datetime(2027, 4, 4, 7, tzinfo=UTC),
    ]


def test_bare_weekday_on_that_day_does_not_guess_between_this_week_and_next() -> None:
    from app.domains.temporal import resolve

    now = datetime(2026, 12, 11, 9, tzinfo=UTC)
    assert resolve("Friday at 15:00", now=now).problem == "ambiguous_date"
    assert resolve("next Friday at 15:00", now=now).instant == datetime(
        2026, 12, 18, 14, tzinfo=UTC
    )


@pytest.mark.parametrize(("offset", "hour"), [("+02:00", 0), ("+01:00", 1), ("+03:00", None)])
def test_explicit_offset_can_disambiguate_overlap_but_cannot_invent_an_instant(
    offset: str,
    hour: int | None,
) -> None:
    from app.domains.temporal import resolve

    result = resolve(f"2027-10-31 at 02:30 UTC{offset}", now=datetime(2027, 3, 1, tzinfo=UTC))
    expected = None if hour is None else datetime(2027, 10, 31, hour, 30, tzinfo=UTC)
    assert result.instant == expected
