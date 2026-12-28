"""What the members of a household do for each other: who could give whom a lift, what that takes, and what it does to their days.

A lift is a real one here. Someone of the home with a licence drives it, with a car that is there at that time. They are on the road
anyway and make a stop for it, or they leave home for it and come back. The driver gets where they were going later, and the stay
there gets shorter.

It works on plain arrays, home after home (Homes), so that the survey and a run are looked at by the same rules. Times are minutes
from midnight. Zones are positions in the skims, -1 where the survey does not know. `minutes` holds the time by car between two
zones, a matrix for each of PERIODS."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from numba import njit

NOTHING, CAR, STATION, BIKE = range(4)  # what a tour takes from home; to a station it takes a car too
PERIODS = ("EA", "AM", "MD", "PM", "EV")
STARTS = (360, 540, 900, 1140)  # when the second to the last of them begin
WAIT = 45  # minutes: how far a driver's and a passenger's plans may be apart for them to go together
CLOSE = 15  # and how close two tours leave, or are back, that go together from the start
SEATS = 5
LEAST = 0.5  # of the time a stay was to take, what is left of it at least
HOME, LIFT = -1, -2  # what a trip leads to, besides the rows of activities: home, or a stop to let someone in or out


class Homes(NamedTuple):
    """The day of every home. Its tours are rows next to each other, and so are their trips. Behind them is room for those that
    lifts add."""

    # of a home
    zone: np.ndarray
    cars: np.ndarray
    drivers: np.ndarray  # a bit for each member who has a licence
    tours_from: np.ndarray
    tours_to: np.ndarray  # where its next new tour goes
    trips_from: np.ndarray
    trips_to: np.ndarray
    # of a tour
    who: np.ndarray  # a bit for each member on it
    driver: np.ndarray  # who of them drives, -1 for nobody
    way: np.ndarray  # what it takes from home
    leaves: np.ndarray
    returns: np.ndarray
    first: np.ndarray  # its first trip
    tour_row: np.ndarray  # which of the tours given it is, -1 for one that lifts added
    # of a trip
    tour: np.ndarray
    trip_row: np.ndarray
    start: np.ndarray
    end: np.ndarray
    go: np.ndarray
    come: np.ndarray
    before: np.ndarray  # the trip before it on its tour, -1 for none
    next: np.ndarray
    aim: np.ndarray  # the row of the activity that it leads to, or HOME or LIFT
    least: np.ndarray  # minutes that the stay after it takes at least
    riders: np.ndarray  # how many are in the car
    on: np.ndarray  # of a lift: the driver's trip at whose start they get in, -1 for no lift
    off: np.ndarray  # and the one at whose end they get out


def homes(
    zone, cars, drivers, first_tour, who, driver, way, leaves, returns, first_trip, start, end, go, come, aim, lifts
) -> Homes:
    """The days as arrays, with room for so many `lifts` in each home: each adds a tour and three trips at most.
    first_tour: where each home's tours start in the arrays of tours, and the end of the last. first_trip: the same of tours and
    trips."""
    of_home, of_tour = np.diff(first_tour), np.diff(first_trip)
    trips = first_trip[first_tour[1:]] - first_trip[first_tour[:-1]]
    begin = lambda size: np.cumsum(size) - size
    tours_from, trips_from = begin(of_home + lifts), begin(trips + 3 * lifts)
    tour_at = np.arange(len(who)) + np.repeat(begin(lifts), of_home)
    trip_at = np.arange(len(start)) + np.repeat(begin(3 * lifts), trips)
    n_tours, n_trips = len(who) + lifts.sum(), len(start) + 3 * lifts.sum()

    def spread(values, at, size, kind, empty=0):
        out = np.full(size, empty, kind)
        out[at] = values
        return out

    tour = lambda values, kind, empty=0: spread(values, tour_at, n_tours, kind, empty)
    trip = lambda values, kind, empty=0: spread(values, trip_at, n_trips, kind, empty)
    is_first, is_last = np.zeros(len(start), bool), np.zeros(len(start), bool)
    is_first[first_trip[:-1]], is_last[first_trip[1:] - 1] = True, True
    stay = np.where(is_last, 0.0, np.roll(go, -1) - come)
    size = np.array([int(x).bit_count() for x in np.asarray(who)], np.int8)
    return Homes(
        zone.astype(np.int32), cars.astype(np.int8), drivers.astype(np.int64), tours_from, tours_from + of_home, trips_from, trips_from + trips,
        tour(who, np.int64), tour(driver, np.int8, -1), tour(way, np.int8), tour(leaves, np.float32), tour(returns, np.float32),
        tour(trip_at[first_trip[:-1]], np.int64), tour(np.arange(len(who)), np.int64, -1), trip(np.repeat(tour_at, of_tour), np.int64),
        trip(np.arange(len(start)), np.int64, -1), trip(start, np.int32), trip(end, np.int32),
        trip(go, np.float32), trip(come, np.float32), trip(np.where(is_first, -1, trip_at - 1), np.int64, -1),
        trip(np.where(is_last, -1, trip_at + 1), np.int64, -1), trip(aim, np.int64, HOME), trip(np.maximum(stay, 0) * LEAST, np.float32),
        trip(np.where(np.repeat(way, of_tour) == CAR, np.repeat(size, of_tour), 0), np.int8), trip(-1, np.int64, -1), trip(-1, np.int64, -1),
    )  # fmt: skip


@njit(cache=True, nogil=True)
def period(time: float) -> int:
    k = 0
    while k < 4 and time >= STARTS[k]:
        k += 1
    return k


@njit(cache=True, nogil=True)
def people(who: int) -> int:
    n = 0
    while who:
        who &= who - 1
        n += 1
    return n


@njit(cache=True, nogil=True)
def cars_out(d, h: int, start: float, end: float, but: int) -> int:
    """How many of the home's cars are out at once, at most, between two times. but: a tour that doesn't count."""
    most = 0
    for i in range(d.tours_from[h], d.tours_to[h]):
        # the most are out when one of them leaves, or at the start
        at = max(d.leaves[i], start)
        if i == but or d.way[i] not in (CAR, STATION) or at >= end or d.returns[i] <= start:
            continue
        n = 0
        for j in range(d.tours_from[h], d.tours_to[h]):
            n += j != but and d.way[j] in (CAR, STATION) and d.leaves[j] <= at < d.returns[j]
        most = max(most, n)
    return most


@njit(cache=True, nogil=True)
def car_free(d) -> np.ndarray:
    """For each tour, whether the others of the home leave it a car for all the time that it is away."""
    free = np.zeros(d.leaves.size, np.bool_)
    for h in range(d.cars.size):
        for t in range(d.tours_from[h], d.tours_to[h]):
            free[t] = cars_out(d, h, d.leaves[t], d.returns[t], t) < d.cars[h]
    return free


@njit(cache=True, nogil=True)
def at_home(d, h: int, who: int, start: float, end: float, but: int) -> bool:
    """Whether all of `who` are at home between two times, or on tour `but`."""
    for s in range(d.tours_from[h], d.tours_to[h]):
        if s != but and d.who[s] & who and d.leaves[s] < end and d.returns[s] > start:
            return False
    return True


@njit(cache=True, nogil=True)
def fits(d, h: int, k: int, go: float, come: float) -> bool:
    """Whether those on trip k could leave and arrive at these times, by what they do before and after it."""
    t, before, then = d.tour[k], d.before[k], d.next[k]
    if before >= 0 and go < d.go[k] and go - d.come[before] < d.least[before]:
        return False
    if then >= 0 and come > d.come[k] and d.go[then] - come < d.least[k]:
        return False
    if before < 0 and go < d.go[k] and not at_home(d, h, d.who[t], go, d.go[k], t):
        return False
    return then >= 0 or come <= d.come[k] or at_home(d, h, d.who[t], d.come[k], come, t)


@njit(cache=True, nogil=True)
def moves(d, k: int, go: float, come: float) -> None:
    """Trip k leaves and arrives at these times."""
    d.go[k], d.come[k] = go, come
    if d.before[k] < 0:
        d.leaves[d.tour[k]] = go
    if d.next[k] < 0:
        d.returns[d.tour[k]] = come


@njit(cache=True, nogil=True)
def later(d, h: int, q: int, by: float, do: bool) -> bool:
    """A driver's trip q arrives `by` minutes later, and so does all that follows, up to the next stay, which gets shorter. False when
    something stands against it: a stay that would be too short, or someone or the car being needed at home. do: change the days."""
    s = d.tour[q]
    while by > 0 or d.aim[q] != LIFT:  # a driver who is early for a passenger waits
        for k in range(d.trips_from[h], d.trips_to[h]):
            if d.off[k] == q:
                if do:
                    moves(d, k, d.go[k], d.come[k] + by)
                elif not fits(d, h, k, d.go[k], d.come[k] + by):
                    return False
        then, came = d.next[q], d.come[q]
        if do:
            moves(d, q, d.go[q], came + by)
        elif then < 0 and by > 0:
            return at_home(d, h, d.who[s], came, came + by, s) and cars_out(d, h, came, came + by, s) < d.cars[h]
        if then < 0:
            return True
        if d.aim[q] != LIFT:
            return do or by <= 0 or d.go[then] - came - by >= d.least[q]
        if do:  # the next trip leaves later, with those who wait for it
            moves(d, then, d.go[then] + by, d.come[then])
            for k in range(d.trips_from[h], d.trips_to[h]):
                if d.on[k] == then:
                    moves(d, k, d.go[k] + by, d.come[k])
        q = then
    return True


@njit(cache=True, nogil=True)
def beside(d, k: int, q: int):
    """Whether those of trip k can go along on a driver's trip q, and whether they get in where it starts and out where it ends, so that
    it makes no stop for them. Home is where a tour starts and ends, so nobody gets in or out there on the way."""
    from_home, to_home = d.before[k] < 0, d.next[k] < 0
    first, last = d.before[q] < 0, d.next[q] < 0
    known = d.start[q] >= 0 and d.end[q] >= 0
    start = first if from_home else not first and d.aim[d.before[q]] == LIFT and d.start[q] == d.start[k]
    end = last if to_home else d.aim[q] == LIFT and d.end[q] == d.end[k]
    return known and (first or not from_home) and (last or not to_home), start, end


@njit(cache=True, nogil=True)
def seek(d, minutes, h: int, k: int, dear: float):
    """The lift for trip k that costs whoever gives it the fewest minutes: how many, who it is, the trip that they give it on (-1:
    they leave home for it and come back), and when they meet. `inf` and -1 when nobody can. dear: how many times the minutes count of
    someone who would leave home only for this, beside those of someone who is on the road."""
    t, o, e, go = d.tour[k], d.start[k], d.end[k], float(d.go[k])
    least, member, trip, when = np.inf, -1, -1, go
    if d.cars[h] == 0 or o < 0 or e < 0:
        return least, member, trip, when
    tau, who = minutes[period(go)], d.who[t]
    ride, size = tau[o, e], people(who)
    for s in range(d.tours_from[h], d.tours_to[h]):  # those on the road
        m, q = d.driver[s], d.first[s] if d.way[s] == CAR else -1
        if m < 0 or (who >> m) & 1:
            continue
        while q >= 0:
            can, start, end = beside(d, k, q)
            if can and d.riders[q] + size <= SEATS:
                there = 0.0 if start else tau[d.start[q], o]
                on = 0.0 if end else tau[e, d.end[q]]
                extra = max(there + ride + on - tau[d.start[q], d.end[q]], 0.0)
                meet = d.go[q] + there
                if extra < least and abs(meet - go) <= WAIT:
                    if d.before[q] < 0 and d.riders[q] == people(
                        d.who[s]
                    ):  # a driver still at home leaves when it suits both
                        early = go - there
                        if early >= d.go[q] or (
                            at_home(d, h, d.who[s], early, d.go[q], s) and cars_out(d, h, early, d.go[q], s) < d.cars[h]
                        ):
                            meet = go
                    if fits(d, h, k, meet, meet + ride) and later(d, h, q, meet + ride + on - d.come[q], False):
                        least, member, trip, when = extra, m, q, meet
            q = d.next[q]
    there = 0.0 if d.before[k] < 0 else tau[d.zone[h], o]
    back = 0.0 if d.next[k] < 0 else tau[e, d.zone[h]]
    if dear * (1 + there + ride + back) < 1 + least:
        m, meet = from_home(d, h, k, go, there, ride, back)
        if m >= 0:
            return there + ride + back, m, -1, meet
    return least, member, trip, when


@njit(cache=True, nogil=True)
def from_home(d, h: int, k: int, go: float, there: float, ride: float, back: float):
    """Who could leave home to take trip k, and when they would meet: when it wants to go, or else as near to it as can be, right after
    someone or a car is back, or in time for the next to leave. -1 for nobody."""
    who, member, best = d.who[d.tour[k]], -1, go + WAIT + 1.0
    for s in range(d.tours_from[h] - 1, d.tours_to[h]):
        for meet in (go, go) if s < d.tours_from[h] else (d.returns[s] + there, d.leaves[s] - ride - back):
            if abs(meet - go) >= abs(best - go) or cars_out(d, h, meet - there, meet + ride + back, -1) >= d.cars[h]:
                continue
            for m in range(64):
                if (
                    (d.drivers[h] >> m) & 1
                    and not (who >> m) & 1
                    and at_home(d, h, 1 << m, meet - there, meet + ride + back, -1)
                ):
                    if fits(d, h, k, meet, meet + ride):
                        member, best = m, meet
                    break
        if member >= 0 and best == go:
            break
    return member, best


@njit(cache=True, nogil=True)
def offers(d, minutes, ask, dear):
    """For each trip that `ask` is true of, the minutes that a lift would cost the member who can give it for the fewest, who that is, and
    whether they would leave home only for it. dear: by trip, as in seek()."""
    extra, member, special = np.full(d.go.size, np.inf), np.full(d.go.size, -1, np.int8), np.zeros(d.go.size, np.bool_)
    for h in range(d.cars.size):
        for k in range(d.trips_from[h], d.trips_to[h]):
            if ask[k]:
                extra[k], member[k], trip, _ = seek(d, minutes, h, k, dear[k])
                special[k] = member[k] >= 0 and trip < 0
    return extra, member, special


@njit(cache=True, nogil=True)
def with_a_child(first, child, leaves, returns) -> np.ndarray:
    """For each tour, by the tours of each home (from first[h] to first[h + 1]): whether it leaves together with one of the home's children
    who go to school (`child`), and whether it is back together with one, both within CLOSE minutes."""
    found = np.zeros((child.size, 2), np.bool_)
    for h in range(first.size - 1):
        for i in range(first[h], first[h + 1]):
            for c in range(first[h], first[h + 1]):
                if child[c] and not child[i]:
                    found[i, 0] |= abs(leaves[i] - leaves[c]) <= CLOSE
                    found[i, 1] |= abs(returns[i] - returns[c]) <= CLOSE
    return found


@njit(cache=True, nogil=True)
def errands(d, minutes, ask):
    """For each trip that `ask` is true of: when someone who is at home then would leave to give the lift, and how many minutes they and
    a car would be away. `inf` where nobody who may drive is at home."""
    start, away = np.zeros(d.go.size), np.full(d.go.size, np.inf)
    for h in range(d.cars.size):
        for k in range(d.trips_from[h], d.trips_to[h]):
            o, e, go = d.start[k], d.end[k], float(d.go[k])
            if not ask[k] or o < 0 or e < 0 or d.cars[h] == 0:
                continue
            tau, others = minutes[period(go)], d.drivers[h] & ~d.who[d.tour[k]]
            there = 0.0 if d.before[k] < 0 else tau[d.zone[h], o]
            on = tau[o, e] + (0.0 if d.next[k] < 0 else tau[e, d.zone[h]])
            for m in range(64):
                if (others >> m) & 1 and at_home(d, h, 1 << m, go - there, go + on, -1):
                    start[k], away[k] = go - there, there + on
                    break
    return start, away


@njit(cache=True, nogil=True)
def cut(d, h: int, q: int, zone: int, time: float) -> int:
    """Trip q makes a stop, to let someone in or out. Gives the trip that goes on from there."""
    n = d.trips_to[h]
    d.trips_to[h] += 1
    d.tour[n], d.start[n], d.end[n], d.go[n], d.come[n] = d.tour[q], zone, d.end[q], time, d.come[q]
    d.before[n], d.next[n], d.aim[n], d.least[n], d.riders[n] = q, d.next[q], d.aim[q], d.least[q], d.riders[q]
    if d.next[q] >= 0:
        d.before[d.next[q]] = n
    d.next[q], d.end[q], d.come[q], d.aim[q], d.least[q] = n, zone, time, LIFT, 0
    for k in range(d.trips_from[h], n):
        if d.off[k] == q:
            d.off[k] = n
    return n


@njit(cache=True, nogil=True)
def give(d, minutes, h: int, k: int, m: int, q: int, meet: float) -> None:
    """Trip k goes with member m, as seek() found."""
    tau, size = minutes[period(d.go[k])], people(d.who[d.tour[k]])
    if q < 0:  # a tour of its own: a trip from home to home, which then makes its stops
        s, q = d.tours_to[h], d.trips_to[h]
        d.tours_to[h] += 1
        d.trips_to[h] += 1
        d.who[s], d.driver[s], d.way[s], d.first[s] = 1 << m, m, CAR, q
        d.tour[q], d.start[q], d.end[q], d.before[q], d.next[q], d.aim[q], d.riders[q] = (
            s,
            d.zone[h],
            d.zone[h],
            -1,
            -1,
            HOME,
            1,
        )
        there = 0.0 if d.before[k] < 0 else tau[d.zone[h], d.start[k]]
        moves(d, q, meet - there, meet - there)
    _, start, end = beside(d, k, q)
    there = 0.0 if start else tau[d.start[q], d.start[k]]
    on = 0.0 if end else tau[d.end[k], d.end[q]]
    arrive = meet + tau[d.start[k], d.end[k]]
    if d.before[q] < 0:
        moves(d, q, meet - there, d.come[q])
    by = arrive + on - d.come[q]
    trip = q if start else cut(d, h, q, d.start[k], meet)
    last = trip if end else cut(d, h, trip, d.end[k], arrive)
    d.riders[trip] += size
    later(d, h, last, by, True)
    d.on[k], d.off[k] = trip, trip
    moves(d, k, d.go[trip], d.come[trip])


@njit(cache=True, nogil=True)
def give_lifts(d, minutes, first, ask, dear, other, lift, special, per_minute: float, per_log: float) -> np.ndarray:
    """The trips `ask` of each home (from first[h] to first[h + 1]), one after another: each takes the lift that costs the driver the
    fewest minutes (`dear` is as in seek), if that is worth more than the best other way. By trip, other: the utility of that way. lift: of
    a lift that costs nothing, and special: what it adds when the driver leaves home only for it. per_minute and per_log (of 1 + minutes):
    what the driver's minutes add. Gives those minutes, inf where nobody could."""
    cost = np.full(d.go.size, np.inf)
    for h in range(first.size - 1):
        for k in ask[first[h] : first[h + 1]]:
            cost[k], m, q, meet = seek(d, minutes, h, k, dear[k])
            worth = lift[k] + (special[k] if q < 0 else 0.0) + per_minute * cost[k] + per_log * np.log(1 + cost[k])
            if m >= 0 and worth > other[k]:
                give(d, minutes, h, k, m, q, meet)
    return cost


@njit(cache=True, nogil=True)
def on_time(d, takes) -> None:
    """The days were planned with the times by car. takes: how many minutes each trip really takes, nan for one in a car of the home. The
    first trip of an outing leaves early enough to be there when planned, and the others leave when planned and get there later, which
    makes the stay shorter, down to half. Nobody leaves before they are back from what they did before, and a car is not out for longer
    than it is free."""
    for h in range(d.cars.size):
        for s in range(d.tours_from[h], d.tours_to[h]):
            if d.way[s] == CAR:
                continue
            soonest, latest, q = 240.0, 1680.0, d.first[s]
            for o in range(d.tours_from[h], d.tours_to[h]):  # up to half way to the other outings of anyone on it
                if o != s and d.who[o] & d.who[s]:
                    if d.returns[o] <= d.leaves[s]:
                        soonest = max(soonest, (d.returns[o] + d.leaves[s]) / 2)
                    else:
                        latest = min(latest, (d.returns[s] + d.leaves[o]) / 2)
            if not np.isnan(takes[q]):
                go = max(d.come[q] - takes[q], soonest)
                if d.way[s] == STATION and go < d.go[q] and cars_out(d, h, go, d.go[q], s) >= d.cars[h]:
                    go = d.go[q]
                moves(d, q, go, d.come[q])
            while q >= 0:
                then = d.next[q]
                if not np.isnan(takes[q]):
                    come = d.go[q] + takes[q]
                    if (
                        then >= 0
                    ):  # with too short a stay, they go on later, but not so late that a lift would wait for them
                        until, rest, k = latest, 0.0, then
                        while k >= 0:
                            if np.isnan(takes[k]):
                                until = d.go[k]
                                break
                            rest, k = rest + takes[k], d.next[k]
                        d.go[then] = max(d.go[then], min(come + d.least[q], until - rest))
                    come = min(come, latest if then < 0 else d.go[then])
                    if (
                        d.way[s] == STATION
                        and then < 0
                        and come > d.come[q]
                        and cars_out(d, h, d.come[q], come, s) >= d.cars[h]
                    ):
                        come = d.come[q]
                    moves(d, q, d.go[q], come)
                q = then


@njit(cache=True, nogil=True)
def in_order(d) -> np.ndarray:
    """The rows of all trips, home after home, tour after tour, in the order in which they are made."""
    order, n = np.empty((d.trips_to - d.trips_from).sum(), np.int64), 0
    for h in range(d.cars.size):
        for t in range(d.tours_from[h], d.tours_to[h]):
            q = d.first[t]
            while q >= 0:
                order[n], n, q = q, n + 1, d.next[q]
    return order
