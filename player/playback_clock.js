/* Playback time on extracted round intervals; gaps contain no rendered frames. */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.AgentOBTimeline = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function finiteNumber(value, name) {
    if (typeof value !== "number" || !Number.isFinite(value)) {
      throw new TypeError(name + " must be a finite number");
    }
  }

  function create(rounds) {
    if (!Array.isArray(rounds) || rounds.length === 0) {
      throw new TypeError("rounds must be a nonempty array");
    }
    // Retain only copied scalar values, so later caller edits cannot alter time.
    var intervals = Array.from(rounds, function (value, index) {
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        throw new TypeError("rounds[" + index + "] must be an object");
      }
      var interval = {
        round: value.round,
        start_tick: value.start_tick,
        end_tick: value.end_tick
      };
      finiteNumber(interval.round, "round");
      finiteNumber(interval.start_tick, "start_tick");
      finiteNumber(interval.end_tick, "end_tick");
      if (interval.start_tick > interval.end_tick) {
        throw new RangeError("round start_tick must not exceed end_tick");
      }
      return interval;
    });
    for (var i = 1; i < intervals.length; i += 1) {
      if (intervals[i].round <= intervals[i - 1].round ||
          intervals[i].start_tick <= intervals[i - 1].end_tick) {
        throw new RangeError("rounds must increase and their intervals must not overlap");
      }
    }

    function result(tick, index) {
      return {
        tick: tick,
        round: intervals[index].round,
        index: index,
        ended: index === intervals.length - 1 && tick === intervals[index].end_tick
      };
    }

    function locate(t) {
      finiteNumber(t, "tick");
      // Find the first interval ending at or after t. A gap seeks forward.
      var low = 0;
      var high = intervals.length - 1;
      while (low < high) {
        var middle = Math.floor((low + high) / 2);
        if (intervals[middle].end_tick < t) low = middle + 1;
        else high = middle;
      }
      var interval = intervals[low];
      return result(Math.max(interval.start_tick, Math.min(t, interval.end_tick)), low);
    }

    function advance(t, deltaTicks) {
      finiteNumber(deltaTicks, "deltaTicks");
      if (deltaTicks < 0) throw new RangeError("deltaTicks must not be negative");
      var position = locate(t);
      if (deltaTicks === 0 || position.ended) return position;
      var index = position.index;
      var tick = position.tick;
      var remaining = deltaTicks;
      while (true) {
        var available = intervals[index].end_tick - tick;
        // Equality stays at this end, making paused/exact boundary time stable.
        if (remaining <= available) {
          return result(remaining === available ? intervals[index].end_tick : tick + remaining, index);
        }
        remaining -= available;
        if (index === intervals.length - 1) return result(intervals[index].end_tick, index);
        index += 1;
        tick = intervals[index].start_tick;
      }
    }

    return {locate: locate, advance: advance};
  }

  return {create: create};
});
