import pytest

from fuel_routes.services.optimizer import (
    Candidate,
    NoFeasiblePlanError,
    keep_local_cheapest,
    plan_fuel_stops,
)


def c(station_id, mile, price):
    return Candidate(station_id=station_id, mile=mile, price=price)


def plan(cands, total, **kw):
    kw.setdefault("max_range_miles", 500)
    kw.setdefault("miles_per_gallon", 10)
    kw.setdefault("first_stop_window_miles", 30)
    return plan_fuel_stops(cands, total, **kw)


def test_short_trip_buys_only_what_it_needs():
    result = plan([c(1, 0, 3.0)], 200)
    assert [s.candidate.station_id for s in result.stops] == [1]
    assert result.total_gallons == pytest.approx(20)
    assert result.total_cost == pytest.approx(60)


def test_total_gallons_always_cover_the_whole_trip():
    cands = [c(1, 5, 3.5), c(2, 300, 3.0), c(3, 650, 3.2), c(4, 900, 2.9), c(5, 1300, 3.1)]
    result = plan(cands, 1500)
    assert result.total_gallons == pytest.approx(150)


def test_buys_just_enough_to_reach_a_cheaper_station():
    # Expensive at the start, cheaper 100 miles later: buy 10 gal, then the rest at the cheap one.
    result = plan([c(1, 0, 4.0), c(2, 100, 3.0)], 400)
    assert [(s.candidate.station_id, round(s.gallons, 2)) for s in result.stops] == [
        (1, 10.0),
        (2, 30.0),
    ]
    assert result.total_cost == pytest.approx(10 * 4.0 + 30 * 3.0)


def test_fills_up_when_current_station_is_cheapest_in_range():
    # Cheap at start, expensive later: fill the tank (50 gal), top up only what is missing.
    result = plan([c(1, 0, 2.5), c(2, 450, 4.0)], 700)
    assert result.stops[0].gallons == pytest.approx(50)
    assert result.stops[1].candidate.station_id == 2
    assert result.stops[1].fuel_on_arrival_gallons == pytest.approx(5)
    assert result.stops[1].gallons == pytest.approx(25 - 5)
    assert result.total_gallons == pytest.approx(70)


def test_beats_naive_nearest_station_strategy():
    cands = [c(1, 0, 3.0), c(2, 250, 4.5), c(3, 480, 2.5), c(4, 700, 4.0)]
    result = plan(cands, 900)
    used = [s.candidate.station_id for s in result.stops]
    assert 2 not in used  # skips the expensive station in the middle
    assert 3 in used
    assert result.total_cost < 90 * 3.0  # cheaper than buying everything at the first price


def test_first_stop_is_cheapest_within_window():
    result = plan([c(1, 2, 3.9), c(2, 20, 3.1), c(3, 60, 2.0)], 300)
    assert result.stops[0].candidate.station_id == 2
    # Fuel used to reach the first stop (20 miles) is bought back there.
    assert result.total_gallons == pytest.approx(30)


def test_gap_longer_than_range_is_reported():
    with pytest.raises(NoFeasiblePlanError) as err:
        plan([c(1, 0, 3.0), c(2, 600, 3.0)], 900)
    assert err.value.at_mile == 0


def test_no_stations_is_reported():
    with pytest.raises(NoFeasiblePlanError):
        plan([], 100)


def test_zero_length_trip_has_no_stops():
    assert plan([c(1, 0, 3.0)], 0).stops == []


def test_keep_local_cheapest_drops_pricier_neighbours():
    cands = [c(1, 100, 3.10), c(2, 108, 3.05), c(3, 200, 3.20)]
    kept = keep_local_cheapest(cands, 25)
    assert [k.station_id for k in kept] == [2, 3]


def test_cluster_filter_avoids_tiny_purchases():
    cands = [c(1, 0, 3.50), c(2, 280, 3.36), c(3, 289, 3.28)]
    without = plan(cands, 600)
    with_filter = plan(cands, 600, cluster_window_miles=25)
    assert min(s.gallons for s in without.stops) < 1  # 0.9 gal hop from station 2 to 3
    assert len(with_filter.stops) < len(without.stops)
    assert min(s.gallons for s in with_filter.stops) > 1


def test_cluster_filter_falls_back_when_it_breaks_feasibility():
    # Station 2 is needed to bridge the gap, even though station 3 is cheaper nearby.
    cands = [c(1, 0, 3.0), c(2, 495, 3.5), c(3, 515, 3.0)]
    result = plan(cands, 900, cluster_window_miles=25)
    assert 2 in [s.candidate.station_id for s in result.stops]
