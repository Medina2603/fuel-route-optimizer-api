"""Cheapest fuel plan along a route (the classic "gas station problem").

Input: stations reduced to (mile marker along the route, price), the route
length, the tank range and the fuel economy. Output: where to stop and how many
gallons to buy at each stop. Pure Python, no Django, so it is easy to test.

Greedy rule, applied at every stop (optimal for a fixed route, see Khuller,
Malekian & Mestre, "To fill or not to fill", 2007):

* If a cheaper station (or the destination) is within one tank, buy just
  enough fuel to reach the first such station, and go there.
* Otherwise, fill the tank here, because this is the cheapest fuel in reach,
  and drive to the cheapest station within one tank.

Starting fuel: the truck starts with an empty tank, so the total cost covers
every mile of the trip. It is assumed to have just enough reserve to reach a
station near the start: the cheapest station within the first
`first_stop_window_miles` (or the first station on the route, if that one is
farther). The fuel used to get there is bought back at that first stop.
"""

from dataclasses import dataclass, field


class NoFeasiblePlanError(Exception):
    """The route cannot be driven with the given range and stations."""

    def __init__(self, message: str, at_mile: float | None = None):
        super().__init__(message)
        self.at_mile = at_mile


@dataclass(frozen=True)
class Candidate:
    station_id: int
    mile: float  # distance from the start, along the route
    price: float  # USD per gallon


@dataclass
class FuelStop:
    candidate: Candidate
    gallons: float
    cost: float
    fuel_on_arrival_gallons: float


@dataclass
class FuelPlan:
    stops: list[FuelStop] = field(default_factory=list)

    @property
    def total_gallons(self) -> float:
        return sum(s.gallons for s in self.stops)

    @property
    def total_cost(self) -> float:
        return sum(s.cost for s in self.stops)


def keep_local_cheapest(candidates: list[Candidate], window_miles: float) -> list[Candidate]:
    """Drop a station when a cheaper one is within `window_miles` along the route.

    Without this, the greedy rule happily stops to buy 0.2 gallons just to reach
    a station two miles ahead that is one cent cheaper. Real drivers would not,
    and every stop costs time. The price given up is at most the price spread
    inside the window.
    """
    if window_miles <= 0:
        return list(candidates)
    ordered = sorted(candidates, key=lambda c: c.mile)
    kept = []
    lo = 0
    for c in ordered:
        while ordered[lo].mile < c.mile - window_miles:
            lo += 1
        hi_ok = all(
            other.price >= c.price for other in ordered[lo:] if other.mile <= c.mile + window_miles
        )
        if hi_ok:
            kept.append(c)
    return kept


def plan_fuel_stops(
    candidates: list[Candidate],
    total_miles: float,
    max_range_miles: float = 500.0,
    miles_per_gallon: float = 10.0,
    first_stop_window_miles: float = 30.0,
    cluster_window_miles: float = 0.0,
) -> FuelPlan:
    """Cheapest plan. With `cluster_window_miles`, stations that have a cheaper
    neighbour within that distance are ignored, unless that makes the trip
    impossible, in which case every station is used."""
    if cluster_window_miles > 0:
        try:
            return _greedy(
                keep_local_cheapest(candidates, cluster_window_miles),
                total_miles,
                max_range_miles,
                miles_per_gallon,
                first_stop_window_miles,
            )
        except NoFeasiblePlanError:
            pass
    return _greedy(
        candidates, total_miles, max_range_miles, miles_per_gallon, first_stop_window_miles
    )


def _greedy(
    candidates: list[Candidate],
    total_miles: float,
    max_range_miles: float,
    miles_per_gallon: float,
    first_stop_window_miles: float,
) -> FuelPlan:
    if max_range_miles <= 0 or miles_per_gallon <= 0:
        raise ValueError("Range and fuel economy must be positive.")
    if total_miles <= 0:
        return FuelPlan()

    # Sorted by position; at the same position the cheaper station comes first.
    stations = sorted(
        (c for c in candidates if 0 <= c.mile <= total_miles), key=lambda c: (c.mile, c.price)
    )
    if not stations:
        raise NoFeasiblePlanError("No fuel station found along the route.", at_mile=0.0)

    window = max(first_stop_window_miles, stations[0].mile)
    if window > max_range_miles:
        raise NoFeasiblePlanError(
            f"The first fuel station is {stations[0].mile:.0f} miles from the start, "
            f"beyond the {max_range_miles:.0f}-mile range.",
            at_mile=0.0,
        )
    first = min(
        (i for i, s in enumerate(stations) if s.mile <= window),
        key=lambda i: (stations[i].price, stations[i].mile),
    )

    plan = FuelPlan()
    # Fuel is tracked in miles of driving (gallons * mpg) to keep the arithmetic simple.
    current = first
    fuel = 0.0
    payback_miles = stations[first].mile  # fuel used to reach the first stop, paid there

    while True:
        here = stations[current]
        reach = here.mile + max_range_miles

        cheaper = next(
            (
                j
                for j in range(current + 1, len(stations))
                if stations[j].mile <= reach and stations[j].price < here.price
            ),
            None,
        )
        # Fuel at the destination costs nothing more, so it always counts as "cheaper".
        next_cheaper_mile = stations[cheaper].mile if cheaper is not None else None
        if total_miles <= reach and (next_cheaper_mile is None or total_miles < next_cheaper_mile):
            next_cheaper_mile = total_miles
            cheaper = None

        if next_cheaper_mile is not None:
            buy = max(0.0, (next_cheaper_mile - here.mile) - fuel)
            next_index, fuel_after = cheaper, fuel + buy - (next_cheaper_mile - here.mile)
        else:
            in_reach = [j for j in range(current + 1, len(stations)) if stations[j].mile <= reach]
            if not in_reach:
                raise NoFeasiblePlanError(
                    f"No fuel station within {max_range_miles:.0f} miles after mile "
                    f"{here.mile:.0f}; the route cannot be completed with this range.",
                    at_mile=here.mile,
                )
            # Cheapest in reach; on a tie, the farthest one (fewer stops).
            next_index = min(in_reach, key=lambda j: (stations[j].price, -stations[j].mile))
            buy = max_range_miles - fuel
            fuel_after = max_range_miles - (stations[next_index].mile - here.mile)

        gallons = (buy + payback_miles) / miles_per_gallon
        if gallons > 0:
            plan.stops.append(
                FuelStop(
                    candidate=here,
                    gallons=gallons,
                    cost=gallons * here.price,
                    fuel_on_arrival_gallons=fuel / miles_per_gallon,
                )
            )
        payback_miles = 0.0

        if next_index is None:  # destination reached
            return plan
        current, fuel = next_index, max(0.0, fuel_after)
