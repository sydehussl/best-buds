from datetime import date, timedelta
from itertools import accumulate

import pytest

import db
from schedule import Estimate, daily_queue, estimate_interval, plant_statuses

START = date(2026, 1, 1)


def dates(*gaps):
    return [START + timedelta(days=d) for d in accumulate(gaps, initial=0)]


@pytest.mark.parametrize(
    "watered, base, expected",
    [
        ([], 10, Estimate(10, 3, False)),
        (dates(7, 7), 10, Estimate(10, 3, False)),  # two gaps are not enough
        ([], 2, Estimate(2, 1, False)),
        (dates(7, 7, 7), 10, Estimate(7, 1, True)),  # perfectly regular still gets a day
        (dates(7, 7, 30, 7, 7), 10, Estimate(7, 1, True)),  # one holiday gap is ignored
        (dates(10, 14, 20, 24), 10, Estimate(17, 8, True)),  # irregular plant, wide window
        (dates(*[30] * 5, *[7] * 10), 10, Estimate(7, 1, True)),  # old habits are forgotten
        (dates(7, 0, 7, 7), 10, Estimate(7, 1, True)),  # watered twice in a day counts once
    ],
)
def test_estimate(watered, base, expected):
    assert estimate_interval(watered, base) == expected


def queue(conn, day):
    today = START + timedelta(days=day)
    return daily_queue(plant_statuses(conn, today), today)


def names(conn, day):
    return [item.nickname for item in queue(conn, day)]


def test_plant_enters_window_and_stays_until_watered(conn):
    fern = db.add_plant(conn, "Fern", 8)  # window opens on day 6
    db.log_event(conn, fern, "water", START)
    assert names(conn, 0) == names(conn, 5) == []
    assert names(conn, 6) == names(conn, 40) == ["Fern"]
    assert [queue(conn, d)[0].overdue for d in (10, 11)] == [False, True]

    db.log_event(conn, fern, "water", START + timedelta(days=9))
    assert names(conn, 9) == names(conn, 14) == []
    assert names(conn, 15) == ["Fern"]


def test_skip_hides_for_one_day_and_undo_restores(conn):
    fern = db.add_plant(conn, "Fern", 8)
    db.log_event(conn, fern, "water", START)
    skip = db.log_event(conn, fern, "skip", START + timedelta(days=7))
    assert names(conn, 7) == []
    assert names(conn, 8) == ["Fern"]
    db.undo_event(conn, skip)
    assert names(conn, 7) == ["Fern"]


def test_daily_plant_leaves_the_queue_once_watered(conn):
    plant = db.add_plant(conn, "Thirsty", 1)
    db.log_event(conn, plant, "water", START)
    assert names(conn, 0) == []
    assert names(conn, 1) == ["Thirsty"]


def test_archived_plants_leave_the_queue(conn):
    for nickname, base in (("On time", 10), ("Late", 5), ("Gone", 5)):
        db.log_event(conn, db.add_plant(conn, nickname, base), "water", START)
    db.add_plant(conn, "New", 7)
    conn.execute("UPDATE plants SET archived_on = '2026-01-02' WHERE nickname = 'Gone'")
    assert names(conn, 10) == ["Late", "New", "On time"]


def test_queue_groups_by_location_with_the_most_overdue_place_first(conn):
    for nickname, base, location in (
        ("A", 10, "Kitchen"),
        ("B", 8, "Bedroom"),
        ("C", 3, "Kitchen"),
        ("D", 9, None),
        ("E", 5, "Bedroom"),
    ):
        db.log_event(conn, db.add_plant(conn, nickname, base, location=location), "water", START)
    assert names(conn, 10) == ["A", "C", "B", "E", "D"]


def test_projected_date_and_window(conn):
    db.log_event(conn, db.add_plant(conn, "Fern", 8), "water", START)
    status = plant_statuses(conn, START)[0]
    assert (status.check_on, status.due_on, status.latest_on) == (
        date(2026, 1, 7),
        date(2026, 1, 9),
        date(2026, 1, 11),
    )


def test_plants_in_a_place_sort_by_botanical_name(conn):
    for nickname, genus, species, subspecies in (
        ("No name", None, None, None),
        ("Thai", "Monstera", "deliciosa", "'Thai Constellation'"),
        ("Plain", "Monstera", "deliciosa", None),
        ("Mint", "monstera", "Deliciosa", "'Mint'"),
        ("Swiss", "Monstera", "adansonii", None),
        ("Aloe", "Aloe", None, None),
        ("Vera", "Aloe", "vera", None),
    ):
        db.add_plant(conn, nickname, 7, genus=genus, species=species, subspecies=subspecies)
    assert names(conn, 0) == ["Vera", "Aloe", "Swiss", "Mint", "Thai", "Plain", "No name"]
