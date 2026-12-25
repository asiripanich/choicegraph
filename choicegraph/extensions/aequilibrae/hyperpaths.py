"""Optimal strategies on transit lines (Spiess and Florian): the lines worth boarding at each stop, for riders who
board whichever of them comes first, and what a trip on them is made of.

    network = Network(edges, zones, dest_node)          # the edges of a transit graph (transit.py) a class may use
    felt, sums = network.skims(boarding, riding)  # how long trips feel, and their waits, walks, rides, ...
    felt, riders = network.loads(trips)           # the riders on each edge

Labels. To one destination, `off[s]` is how long it still takes from getting off at stop s, `at[b]` from sitting in the
vehicle of a line where it leaves a stop, and `wait[t]` from starting to wait at stop t. Riders at t take the lines
with an `at` below `wait[t]`, each in proportion to its frequency:

    off[s]  = the least of the walk to the zone, and wait[t] + again + walk over the stops t in reach
    at[b]   = the least of ride + off[s] over the stops s from there on
    wait[t] = (1 + sum of freq[b] at[b]) / (sum of freq[b]), both sums over the lines with at[b] < wait[t]

One label a stop is enough because every line there costs the same to board: nothing for a rider's first line, and
`again` for each later one. Network checks that the edges say so, and that getting off costs nothing.

How they are found. Labels start at infinity and only fall. A round takes the stops where `off` fell and goes back along
the lines that stop there. Where that makes `at` fall it works out `wait` again, and where `wait` falls the walks to the
stop make `off` fall elsewhere, for a later round. When nothing is left to fall the labels are right, whatever the order
of the work; taking the nearest stops first (STEP) keeps most labels from falling twice. LANES destinations are done
together, in loops over a few numbers that lie side by side, which the processor does several at a time.

Then each destination's strategy is read off its labels: riders do what gives a stop its label exactly. The next
stop where they wait has a lower label, so nobody goes in circles. Of ways that are equally short riders take one: the
walk to the zone before a change of lines, one of the walks to a change, and the last such stop of a line, the same at
any number of threads.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple

import numba
import numpy as np
import polars as pl

INF = np.inf
LANES = 16  # destinations worked out together
STEP = 15.0  # felt minutes: a round takes the stops whose label is at most this far above the lowest

# What a trip is made of, in felt minutes: all its waits; its first wait and its later waits, had riders taken every line
# at those stops; its walks. The fields a caller asks for come after these.
SUMS = ("wait", "first_wait", "later_wait", "access", "transfer", "egress")
WAIT, FIRST_WAIT, LATER_WAIT, ACCESS, TRANSFER, EGRESS = range(len(SUMS))


class _Lines(NamedTuple):
    """What the kernels read of a network. Stops and zones are numbered from 0. A point is a place where riders can get
    on or off a line, numbered along each line and one line after another; a boarding is a point where they get on,
    numbered stop by stop. `x_at[i]` to `x_at[i + 1]` are the places in x of what belongs to i, and `x_edge` holds the
    rows of the edges."""

    point_at: np.ndarray  # line -> its points
    line: np.ndarray  # point -> line
    ride: np.ndarray  # point -> felt minutes from the point before it, 0 at a line's first
    off_stop: np.ndarray  # point -> the stop where riders get off, or -1
    off_edge: np.ndarray
    boarding: np.ndarray  # point -> boarding, or -1
    off_point_at: np.ndarray  # stop -> the points where riders get off there
    off_point: np.ndarray
    board_at: np.ndarray  # stop -> its boardings
    board_stop: np.ndarray
    board_point: np.ndarray
    freq: np.ndarray  # vehicles a felt minute
    all_wait: np.ndarray  # stop -> the wait of riders who take every line there
    first_edge: np.ndarray  # boarding -> the edges of riders who board their first line, and of those who changed
    again_edge: np.ndarray
    again: float  # felt minutes that each boarding after the first adds
    walk_at: np.ndarray  # stop -> the walks to it
    walk_from: np.ndarray
    walk_to: np.ndarray
    walk: np.ndarray
    walk_edge: np.ndarray
    leave_at: np.ndarray  # stop -> the walks from it
    leave: np.ndarray
    egress_at: np.ndarray  # zone -> the walks to it
    egress_from: np.ndarray
    egress: np.ndarray
    egress_edge: np.ndarray
    access_zone: np.ndarray
    access_to: np.ndarray
    access: np.ndarray
    access_edge: np.ndarray


class _Room(NamedTuple):
    """Where a thread works out LANES destinations. Arrays by stop, boarding or zone and lane hold every lane, the others
    the lane at hand. `x_for` says which destination x was last worked out for (the first lane's, when x has lanes)."""

    off: np.ndarray  # the labels: stop, lane
    at: np.ndarray  # boarding, lane
    wait: np.ndarray  # stop, lane
    best: np.ndarray  # zone, lane -> the label from the zone
    via: np.ndarray  # zone, lane -> the access walk riders take, or -1
    fell: np.ndarray  # stop -> the lowest `off` that fell and that its lines don't have yet, else inf
    fallen: np.ndarray  # those stops
    scan: np.ndarray  # the lines that stop there, and the first and the last such point of each
    scan_first: np.ndarray
    scan_last: np.ndarray
    sooner: np.ndarray  # the stops where `at` of a line fell
    is_sooner: np.ndarray
    share: np.ndarray  # boarding, lane -> the share of the riders waiting at the stop who take the line
    stay: np.ndarray  # stop, lane -> how long they wait there
    share_for: np.ndarray
    exit: np.ndarray  # boarding, lane -> the point where riders who board there get off
    exit_for: np.ndarray
    way: np.ndarray  # stop -> the walk riders who get off there take; -1 - the walk when it leads to the zone
    way_for: np.ndarray
    done_for: np.ndarray
    order: np.ndarray  # the stops where riders wait, each after those where they may wait later
    stack: np.ndarray
    made_of: np.ndarray  # stop, sum -> what the trip is made of from waiting there on
    tile: np.ndarray  # zone, sum, lane
    x: np.ndarray  # a number for each lane, three times
    y: np.ndarray
    z: np.ndarray
    waiting: np.ndarray  # stop -> the trips that wait there for their first line, and those that changed
    loads: np.ndarray  # edge -> riders (on rides, see arriving)
    arriving: np.ndarray  # point -> riders who arrive there in the vehicle


# How the kernels are compiled. They make no arrays (_nrt), and Python calls none but _solve, so only that one gets the
# code that unpacks Python's arguments, which would take longer to compile than most of the kernels.
_njit: Any = numba.njit  # its stubs lack some of these options
_entry = _njit(cache=True, nogil=True, error_model="numpy", _nrt=False, no_cfunc_wrapper=True)
_kernel = _njit(cache=True, nogil=True, error_model="numpy", _nrt=False, no_cfunc_wrapper=True, no_cpython_wrapper=True)

# The loops over lanes are written for LLVM to vectorise: `a if a < b else b` and not min, sums of comparisons and not
# `if`, and the number of lanes read from an array, because it unrolls a loop whose short length it knows.


@_kernel
def _find_labels(net: _Lines, dests: np.ndarray, room: _Room) -> None:
    """The labels to the zones `dests`, one for each lane (-1 leaves a lane empty)."""
    lanes = len(dests)
    off, at, wait, best, via, fell, fallen = room.off, room.at, room.wait, room.best, room.via, room.fell, room.fallen
    scan, scan_first, scan_last = room.scan, room.scan_first, room.scan_last
    sooner, is_sooner = room.sooner, room.is_sooner
    time, total, felt = room.x, room.y, room.z
    point_at, line, ride, off_stop, boarding = net.point_at, net.line, net.ride, net.off_stop, net.boarding
    board_at, board_stop, freq = net.board_at, net.board_stop, net.freq
    walk_at, walk_from, walk = net.walk_at, net.walk_from, net.walk
    off[:], at[:], wait[:], fell[:] = INF, INF, INF, INF
    scan_last[:], is_sooner[:] = -1, False
    n_fallen = 0
    for k in range(lanes):
        d = dests[k]
        for e in range(net.egress_at[d], net.egress_at[d + 1] if d >= 0 else 0):
            s = net.egress_from[e]
            if net.egress[e] < off[s, k]:
                off[s, k] = net.egress[e]
                if fell[s] == INF:
                    fallen[n_fallen] = s
                    n_fallen += 1
                fell[s] = min(fell[s], off[s, k])

    while n_fallen:
        # the nearest stops where `off` fell, and the lines that stop there
        nearest = INF
        for i in range(n_fallen):
            nearest = min(nearest, fell[fallen[i]])
        n_scan = later = 0
        for i in range(n_fallen):
            s = fallen[i]
            if fell[s] > nearest + STEP:
                fallen[later] = s
                later += 1
                continue
            fell[s] = INF
            for c in range(net.off_point_at[s], net.off_point_at[s + 1]):
                p = net.off_point[c]
                j = line[p]
                if scan_last[j] < 0:
                    scan[n_scan], scan_first[j], scan_last[j] = j, p, p
                    n_scan += 1
                scan_first[j], scan_last[j] = min(scan_first[j], p), max(scan_last[j], p)
        n_fallen = later

        # back along each line, with the time from the point at hand
        n_sooner = 0
        for i in range(n_scan):
            j = scan[i]
            for k in range(lanes):
                time[k] = INF
            for p in range(scan_last[j], point_at[j] - 1, -1):
                s, b, minutes = off_stop[p], boarding[p], ride[p]
                if s >= 0:
                    for k in range(lanes):
                        a = off[s, k]
                        time[k] = a if a < time[k] else time[k]
                if b >= 0:
                    falls = 0
                    for k in range(lanes):
                        falls += time[k] < at[b, k]
                    if falls:
                        for k in range(lanes):
                            a = at[b, k]
                            at[b, k] = time[k] if time[k] < a else a
                        t = board_stop[b]
                        if not is_sooner[t]:
                            is_sooner[t] = True
                            sooner[n_sooner] = t
                            n_sooner += 1
                    elif p <= scan_first[j]:
                        break  # what fell is no news to the points before
                for k in range(lanes):
                    time[k] += minutes
            scan_last[j] = -1

        # `wait` where a line got sooner, and the walks to that stop
        for i in range(n_sooner):
            t = sooner[i]
            is_sooner[t] = False
            for k in range(lanes):
                felt[k] = wait[t, k]
            falls = 1
            while falls:  # from too many lines down to those worth taking: each time the label falls, or it is right
                for k in range(lanes):
                    total[k], time[k] = 0.0, 1.0
                for b in range(board_at[t], board_at[t + 1]):
                    f = freq[b]
                    for k in range(lanes):
                        a = at[b, k]
                        total[k] += f if a < felt[k] else 0.0
                        time[k] += f * a if a < felt[k] else 0.0
                falls = 0
                for k in range(lanes):
                    a = time[k] / total[k]  # inf where no line goes
                    falls += a < felt[k]
                    felt[k] = a if a < felt[k] else felt[k]
            for k in range(lanes):
                falls += felt[k] < wait[t, k]
            if not falls:
                continue
            least = INF
            for k in range(lanes):
                wait[t, k] = felt[k]
                felt[k] += net.again
                least = felt[k] if felt[k] < least else least
            for w in range(walk_at[t], walk_at[t + 1]):
                s, minutes = walk_from[w], walk[w]
                falls = 0
                for k in range(lanes):
                    falls += felt[k] + minutes < off[s, k]
                if falls:
                    for k in range(lanes):
                        a = felt[k] + minutes
                        off[s, k] = a if a < off[s, k] else off[s, k]
                    if fell[s] == INF:
                        fallen[n_fallen] = s
                        n_fallen += 1
                    fell[s] = min(fell[s], least + minutes)

    best[:], via[:] = INF, -1
    for i in range(len(net.access)):
        o, t, minutes = net.access_zone[i], net.access_to[i], net.access[i]
        for k in range(lanes):
            a, least = minutes + wait[t, k], best[o, k]
            best[o, k] = a if a < least else least
            via[o, k] = i if a < least else via[o, k]


@_kernel
def _find_shares(net: _Lines, t: int, room: _Room) -> None:
    """How riders at stop t split between its lines, in each lane."""
    at, wait, share, stay, total, lanes = room.at, room.wait, room.share, room.stay, room.x, room.at.shape[1]
    for k in range(lanes):
        total[k] = 0.0
    for b in range(net.board_at[t], net.board_at[t + 1]):
        f = net.freq[b]
        for k in range(lanes):
            total[k] += f if at[b, k] < wait[t, k] else 0.0
    for b in range(net.board_at[t], net.board_at[t + 1]):
        f = net.freq[b]
        for k in range(lanes):
            share[b, k] = f / total[k] if at[b, k] < wait[t, k] else 0.0
    for k in range(lanes):
        stay[t, k] = 1.0 / total[k]


@_kernel
def _find_exits(net: _Lines, j: int, room: _Room) -> None:
    """Where riders get off line j, in each lane."""
    off, leaves, time, last, lanes = room.off, room.exit, room.x, room.y, room.at.shape[1]
    for k in range(lanes):
        time[k], last[k] = INF, -1.0
    for p in range(net.point_at[j + 1] - 1, net.point_at[j] - 1, -1):
        s, b, minutes, here = net.off_stop[p], net.boarding[p], net.ride[p], float(p)
        if s >= 0:
            for k in range(lanes):
                a, least = off[s, k], time[k]
                time[k] = a if a < least else least
                last[k] = here if a < least else last[k]
        if b >= 0:
            for k in range(lanes):
                leaves[b, k] = int(last[k])
        for k in range(lanes):
            time[k] += minutes


@_kernel
def _follow(net: _Lines, dests: np.ndarray, k: int, boarded: np.ndarray, passed: np.ndarray, room: _Room) -> int:
    """Read the strategy to the zone of lane k off the labels: what riders do (`share`, `exit`, `way`), the stops where
    they wait (`order`, whose length it gives) and what trips are made of from there (`made_of`, SUMS and the fields)."""
    off, wait, share, leaves, way, via = room.off, room.wait, room.share, room.exit, room.way, room.via
    done_for, order, stack, made_of = room.done_for, room.order, room.stack, room.made_of
    d, batch, n, n_sums, n_fields = dests[k], dests[0], 0, made_of.shape[1], boarded.shape[1]
    for e in range(net.egress_at[d], net.egress_at[d + 1]):
        s = net.egress_from[e]
        if off[s, k] == net.egress[e]:
            way[s], room.way_for[s] = -1 - e, d
    for o in range(len(via)):
        if via[o, k] < 0:
            continue
        stack[0], depth = net.access_to[via[o, k]], 1
        while depth:
            t, before = stack[depth - 1], depth
            if done_for[t] == d:
                depth -= 1
                continue
            if room.share_for[t] != batch:
                room.share_for[t] = batch
                _find_shares(net, t, room)
            for i in range(n_sums):
                made_of[t, i] = 0.0
            for b in range(net.board_at[t], net.board_at[t + 1]):
                part = share[b, k]
                if part == 0.0:
                    continue
                j = net.line[net.board_point[b]]
                if room.exit_for[j] != batch:
                    room.exit_for[j] = batch
                    _find_exits(net, j, room)
                p = leaves[b, k]
                s = net.off_stop[p]
                if room.way_for[s] != d:
                    room.way_for[s] = d
                    for c in range(net.leave_at[s], net.leave_at[s + 1]):
                        way[s] = net.leave[c]
                        if wait[net.walk_to[way[s]], k] + net.again + net.walk[way[s]] == off[s, k]:
                            break
                w = way[s]
                for i in range(n_fields):
                    made_of[t, len(SUMS) + i] += part * (boarded[b, i] + passed[p, i])
                if w < 0:
                    made_of[t, EGRESS] += part * net.egress[-1 - w]
                    continue
                u = net.walk_to[w]
                if done_for[u] != d:  # first that stop, then this one again
                    stack[depth] = u
                    depth += 1
                    continue
                for i in range(n_sums):
                    made_of[t, i] += part * made_of[u, i]
                made_of[t, TRANSFER] += part * net.walk[w]
                made_of[t, LATER_WAIT] += part * net.all_wait[u]
            if depth == before:
                made_of[t, WAIT] += room.stay[t, k]
                done_for[t], order[n] = d, t
                n += 1
                depth -= 1
    return n


@_kernel
def _load(net: _Lines, k: int, n: int, trips: np.ndarray, room: _Room) -> None:
    """Add the trips to the destination of lane k, whose `n` stops _follow put in `order`, to `loads` and `arriving`."""
    share, leaves, waiting, loads = room.share, room.exit, room.waiting, room.loads
    for o in range(len(trips)):
        a = room.via[o, k]
        if a >= 0 and trips[o, k] > 0:
            loads[net.access_edge[a]] += trips[o, k]
            waiting[net.access_to[a], 0] += trips[o, k]
    for i in range(n - 1, -1, -1):  # each stop before those where its riders may wait later
        t = room.order[i]
        first, changed = waiting[t, 0], waiting[t, 1]
        waiting[t] = 0.0
        for b in range(net.board_at[t], net.board_at[t + 1] if first + changed > 0 else 0):
            if share[b, k] == 0.0:
                continue
            riders, p = share[b, k] * (first + changed), leaves[b, k]
            loads[net.first_edge[b]] += share[b, k] * first
            loads[net.again_edge[b]] += share[b, k] * changed
            for q in range(net.board_point[b] + 1, p + 1):
                room.arriving[q] += riders
            loads[net.off_edge[p]] += riders
            w = room.way[net.off_stop[p]]
            if w < 0:
                loads[net.egress_edge[-1 - w]] += riders
            else:
                loads[net.walk_edge[w]] += riders
                waiting[net.walk_to[w], 1] += riders


@_entry
def _solve(
    net: _Lines,
    dests: np.ndarray,
    boarded: np.ndarray,
    passed: np.ndarray,
    trips: np.ndarray,
    felt: np.ndarray,
    sums: np.ndarray,
    room: _Room,
) -> None:
    """The strategies to the zones `dests`, one for each lane: the columns of `felt` (zones x zones) and of each of
    `sums`, and `loads` and `arriving` from `trips` (zones x lanes). No sums and no zones in trips: not worked out.
    The fields are the sums after SUMS: each is `boarded` at a boarding plus `passed` at the point where riders get
    off."""
    _find_labels(net, dests, room)
    lanes, n_sums = len(dests), len(sums)
    room.loads[:], room.arriving[:], room.waiting[:] = 0.0, 0.0, 0.0
    for k in range(lanes):
        d = dests[k]
        if d < 0:
            continue
        for o in range(len(felt)):
            felt[o, d] = room.best[o, k]
        n = _follow(net, dests, k, boarded, passed, room)
        if len(trips):
            _load(net, k, n, trips, room)
        for o in range(len(felt) if n_sums else 0):
            a = room.via[o, k]
            for i in range(n_sums):
                room.tile[o, i, k] = room.made_of[net.access_to[a], i] if a >= 0 else 0.0
            if a >= 0:
                room.tile[o, ACCESS, k] = net.access[a]
                room.tile[o, FIRST_WAIT, k] = net.all_wait[net.access_to[a]]
    for o in range(len(felt) if n_sums else 0):  # a row of the tile at a time, to write each cache line once
        for i in range(n_sums):
            for k in range(lanes):
                if dests[k] >= 0:
                    sums[i, o, dests[k]] = room.tile[o, i, k]


class Network:
    """The lines and walks of a class of riders."""

    def __init__(self, edges: pl.DataFrame, zones: np.ndarray, dest_node: int) -> None:
        """edges: the rows of a transit graph that the class may use, with the cost and the frequency (pfreq) that it
        feels. zones, dest_node: the graph's."""
        tail, head, cost, freq = (edges[c].to_numpy() for c in ("tail", "head", "cost", "pfreq"))
        kinds = ("access", "egress", "transfer", "board", "board again", "ride", "alight")
        access, egress, walk, first, again, ride, alight = (
            np.flatnonzero((edges["kind"] == k).to_numpy()) for k in kinds
        )
        penalty = float(cost[again[0]]) if len(again) else 0.0
        if cost[first].any() or (cost[again] != penalty).any() or cost[alight].any():
            raise ValueError("a rider's first line must cost 0 to board, each later one the same, and getting off 0")
        if not np.array_equal(freq[first], freq[again]):
            raise ValueError("a line must run as often for riders who changed as for those who board their first line")
        if not (cost.min(initial=0.0) >= 0 and freq[first].min(initial=1.0) > 0):
            raise ValueError("no edge may cost less than 0, and a line that riders board must run")

        # the graph's nodes: riders wait for their first line at one, for a later line at another, and get off at a third
        waits = int(zones.max()) + 1
        n_stops = (dest_node - waits) // 3
        waits_again, gets_off = waits + n_stops, waits + 2 * n_stops

        # places: where the pieces of a line start and end. Points: those where riders can get on or off
        begins = np.ones(len(ride), bool)
        begins[1:] = tail[ride][1:] != head[ride][:-1]  # the piece goes on from no other
        starts = np.arange(len(ride)) + np.cumsum(begins) - 1  # a piece goes from this place to the next
        place = np.zeros(max(tail.max(initial=0), head.max(initial=0)) + 1, np.int64)  # of a node on a line
        place[tail[ride]], place[head[ride]] = starts, starts + 1
        used = np.zeros(len(ride) + int(begins.sum()), bool)
        used[place[head[first]]] = used[place[tail[alight]]] = True
        point = np.cumsum(used) - 1  # of a place that is used
        line = np.zeros(len(used), np.int64)
        line[starts[begins]] = 1
        line = np.unique(np.cumsum(line)[used], return_inverse=True)[1]
        begin = np.flatnonzero(np.diff(line, prepend=-1))  # the first point of each line
        self._n_edges, self._ride, self._starts, self._used, self._begin = len(cost), ride, starts, used, begin

        # stops: those the lines use, in the order they pass them, so that a line's labels lie side by side
        on_point, off_point = point[place[head[first]]], point[place[tail[alight]]]
        passes = np.empty(len(line), np.int64)
        passes[on_point], passes[off_point] = tail[first] - waits, head[alight] - gets_off
        found, seen = np.unique(passes, return_index=True)
        stop = np.full(n_stops, -1)
        stop[found[np.argsort(seen)]] = np.arange(len(found))
        off_stop = stop[head[alight] - gets_off]
        by_stop, off_point_at = _group(off_stop, len(found))
        order, board_at = _group(stop[tail[first] - waits], len(found))
        first, again, on_point = first[order], again[order], on_point[order]
        self._piece = np.searchsorted(starts, place[head[first]])  # the piece riders board

        # the walks that lead to a line, or from one
        on, off = np.zeros(n_stops, bool), np.zeros(n_stops, bool)
        on[tail[first] - waits] = off[head[alight] - gets_off] = True
        access = access[on[head[access] - waits]]
        egress = egress[off[tail[egress] - gets_off]]
        egress = egress[_group(head[egress] - dest_node, len(zones))[0]]
        walk = walk[off[tail[walk] - gets_off] & on[head[walk] - waits_again]]
        order, walk_at = _group(stop[head[walk] - waits_again], len(found))
        walk = walk[order]
        walk_from = stop[tail[walk] - gets_off]
        leave, leave_at = _group(walk_from, len(found))
        zone = np.zeros(waits, np.int64)
        zone[zones] = np.arange(len(zones))

        def at_points(where: np.ndarray, values: np.ndarray) -> np.ndarray:
            out = np.full(len(line), -1)
            out[where] = values
            return out

        board_stop = stop[tail[first] - waits]
        with np.errstate(divide="ignore"):  # a stop where riders only get off
            all_wait = 1.0 / np.bincount(board_stop, freq[first], len(found))
        self._lines = _Lines(
            point_at=np.append(begin, len(line)),
            line=line,
            ride=self._since_last_point(cost[ride]),
            off_stop=at_points(off_point, off_stop),
            off_edge=at_points(off_point, alight),
            boarding=at_points(on_point, np.arange(len(first))),
            off_point_at=off_point_at,
            off_point=off_point[by_stop],
            board_at=board_at,
            board_stop=board_stop,
            board_point=on_point,
            freq=freq[first],
            all_wait=all_wait,
            first_edge=first,
            again_edge=again,
            again=penalty,
            walk_at=walk_at,
            walk_from=walk_from,
            walk_to=stop[head[walk] - waits_again],
            walk=cost[walk],
            walk_edge=walk,
            leave_at=leave_at,
            leave=leave,
            egress_at=_group(head[egress] - dest_node, len(zones))[1],
            egress_from=stop[tail[egress] - gets_off],
            egress=cost[egress],
            egress_edge=egress,
            access_zone=zone[tail[access]],
            access_to=stop[head[access] - waits],
            access=cost[access],
            access_edge=access,
        )

    def _since_last_point(self, values: np.ndarray) -> np.ndarray:
        """At each point the sum of `values`, one for each piece, over the pieces from the point before it on the line."""
        points = np.flatnonzero(self._used)
        if not len(points):
            return np.empty(0)
        at_end = np.zeros(len(self._used))
        at_end[self._starts + 1] = values
        out = np.add.reduceat(at_end[: points[-1] + 1], np.append(0, points[:-1] + 1))
        out[self._begin] = 0.0
        return out

    def skims(
        self, boarding: dict[str, np.ndarray], riding: dict[str, np.ndarray], cores: int | None = None
    ) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """How long the best strategy between every two zones feels (from the rows to the columns; inf where no line joins
        them within the walks), and what a trip on it is made of, on average over its riders (0 where there is none): SUMS,
        in felt minutes, and the fields. A field has a number for each piece of the lines, in the order of the ride edges:
        those of `boarding` count where riders board and those of `riding` on every piece they ride."""
        net, names = self._lines, (*SUMS, *boarding, *riding)
        zones, n_fields = len(net.egress_at) - 1, len(boarding) + len(riding)
        boarded, passed = np.zeros((len(net.freq), n_fields)), np.zeros((len(net.ride), n_fields))
        for i, values in enumerate(boarding.values()):
            boarded[:, i] = values[self._piece]
        for i, values in enumerate(riding.values(), len(boarding)):  # a ride is the difference between two points
            passed[:, i] = np.cumsum(self._since_last_point(values))
        passed -= passed[net.point_at[net.line]]
        boarded -= passed[net.board_point]
        felt, sums = np.empty((zones, zones)), np.empty((len(names), zones, zones))

        def solve(dests: np.ndarray, room: _Room) -> None:
            _solve(net, dests, boarded, passed, np.empty((0, 0)), felt, sums, room)

        for _ in self._each(np.arange(zones), solve, cores, len(names), 0):
            pass
        return felt, dict(zip(names, sums, strict=True))

    def loads(self, trips: np.ndarray, cores: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        """How long the best strategies feel, as skims gives it but only to the zones that trips go to (else inf), and the
        riders on each edge of the network when `trips` (zones x zones) follow them."""
        net = self._lines
        felt, none = np.full(trips.shape, INF), np.empty((0, 0))

        def solve(dests: np.ndarray, room: _Room) -> tuple[np.ndarray, np.ndarray]:
            mine = np.zeros((len(trips), LANES))
            mine[:, dests >= 0] = trips[:, dests[dests >= 0]]
            _solve(net, dests, none, none, mine, felt, np.empty((0, 0, 0)), room)
            return room.loads.copy(), room.arriving.copy()

        loads, arriving = np.zeros(self._n_edges), np.zeros(len(net.ride) + 1)
        used = np.flatnonzero(trips.any(axis=0))
        for some, there in self._each(used, solve, cores, len(SUMS), self._n_edges):
            loads += some
            arriving += there
        next_point = np.cumsum(self._used) - self._used  # place -> the first point from there on
        loads[self._ride] = arriving[next_point[self._starts + 1]]
        return felt, loads

    def _each(
        self, zones: np.ndarray, solve: Callable[[np.ndarray, _Room], Any], cores: int | None, n_sums: int, n_edges: int
    ) -> Iterator[Any]:
        """What `solve` gives for each LANES of the destinations `zones` (-1 fills the last), in their order whichever
        thread finds it, so that sums over them never depend on the threads. As many threads as this process
        may use, and no more than `cores`; each has a room of its own."""
        zones = np.append(zones, np.full(-len(zones) % LANES, -1)).reshape(-1, LANES)
        threads, may = threading.local(), numba.get_num_threads()

        def one(dests: np.ndarray) -> Any:
            if not hasattr(threads, "room"):
                threads.room = _room(self._lines, n_sums, n_edges)
            return solve(dests, threads.room)

        with ThreadPoolExecutor(min(cores or may, may)) as pool:
            yield from pool.map(one, zones)


def _room(net: _Lines, n_sums: int, n_edges: int) -> _Room:
    zones, stops, lines = len(net.egress_at) - 1, len(net.board_at) - 1, len(net.point_at) - 1
    points, boardings = len(net.ride), len(net.freq)

    def numbers(n: int) -> np.ndarray:
        return np.full(n, -1)

    return _Room(
        off=np.empty((stops, LANES)),
        at=np.empty((boardings, LANES)),
        wait=np.empty((stops, LANES)),
        best=np.empty((zones, LANES)),
        via=np.empty((zones, LANES), np.int64),
        fell=np.empty(stops),
        fallen=numbers(stops),
        scan=numbers(lines),
        scan_first=numbers(lines),
        scan_last=numbers(lines),
        sooner=numbers(stops),
        is_sooner=np.zeros(stops, bool),
        share=np.empty((boardings, LANES)),
        stay=np.empty((stops, LANES)),
        share_for=numbers(stops),
        exit=np.empty((boardings, LANES), np.int32),
        exit_for=numbers(lines),
        way=numbers(stops),
        way_for=numbers(stops),
        done_for=numbers(stops),
        order=numbers(stops),
        stack=numbers(boardings + 1),
        made_of=np.empty((stops, n_sums)),
        tile=np.empty((zones, n_sums, LANES)),
        x=np.empty(LANES),
        y=np.empty(LANES),
        z=np.empty(LANES),
        waiting=np.zeros((stops, 2)),
        loads=np.zeros(n_edges),
        arriving=np.zeros(points + 1),
    )


def _group(key: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """The rows in the order of `key` (numbers below n), and where each number's rows start in it, and one more."""
    small = key.astype(np.uint16) if n <= 1 << 16 else key  # NumPy sorts 16-bit numbers many times faster
    return np.argsort(small, kind="stable"), np.append(0, np.cumsum(np.bincount(key, minlength=n)))
