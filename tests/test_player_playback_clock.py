"""Exercise the standalone browser clock in Node without a renderer or demo."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest


CLOCK = Path(__file__).resolve().parents[1] / "player" / "playback_clock.js"
LOCAL_NODE = Path("/Users/hu/.local/bin/node")
NODE = str(LOCAL_NODE) if LOCAL_NODE.is_file() else shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node is required for the pure JS clock")


def run_js(body):
    script = "const assert = require('node:assert/strict');\n"
    script += "const Timeline = require(" + json.dumps(str(CLOCK)) + ");\n"
    script += "const rounds = [{round:1,start_tick:10,end_tick:20},"
    script += "{round:2,start_tick:100,end_tick:110},{round:3,start_tick:200,end_tick:220}];\n"
    script += "const clock = Timeline.create(rounds);\n" + body
    result = subprocess.run([NODE, "-e", script], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_pause_and_exact_round_end_do_not_jump():
    run_js("""
      assert.deepEqual(clock.advance(20,0), {tick:20,round:1,index:0,ended:false});
      assert.deepEqual(clock.advance(18,2), {tick:20,round:1,index:0,ended:false});
      assert.deepEqual(clock.advance(20,1), {tick:101,round:2,index:1,ended:false});
      assert.deepEqual(clock.advance(15,0), clock.locate(15));
    """)


def test_seek_clamps_and_gap_selects_next_start():
    run_js("""
      assert.deepEqual(clock.locate(-100), {tick:10,round:1,index:0,ended:false});
      assert.deepEqual(clock.locate(20), {tick:20,round:1,index:0,ended:false});
      assert.deepEqual(clock.locate(20.5), {tick:100,round:2,index:1,ended:false});
      assert.deepEqual(clock.locate(150), {tick:200,round:3,index:2,ended:false});
      assert.deepEqual(clock.advance(50,0), clock.locate(100));
      assert.deepEqual(clock.advance(50,2), clock.locate(102));
      assert.deepEqual(clock.locate(1000), {tick:220,round:3,index:2,ended:true});
    """)


def test_remaining_time_crosses_one_and_multiple_rounds():
    run_js("""
      assert.deepEqual(clock.advance(18,4), clock.locate(102));
      assert.deepEqual(clock.advance(18,12), clock.locate(110));
      assert.deepEqual(clock.advance(18,15), clock.locate(203));
      assert.deepEqual(clock.advance(18,32), clock.locate(220));
      assert.deepEqual(clock.advance(18,10000), clock.locate(220));
      assert.deepEqual(clock.advance(19.5,1.25), clock.locate(100.75));
    """)


def test_only_final_end_ends_playback():
    run_js("""
      assert.equal(clock.locate(110).ended,false);
      assert.equal(clock.locate(219.5).ended,false);
      assert.equal(clock.locate(220).ended,true);
      assert.deepEqual(clock.advance(220,0),clock.locate(220));
      assert.deepEqual(clock.advance(220,100),clock.locate(220));
      assert.deepEqual(clock.advance(10000,1),clock.locate(220));
    """)


def test_input_is_copied_and_not_mutated():
    run_js("""
      const original = JSON.stringify(rounds);
      clock.advance(10,30);
      assert.equal(JSON.stringify(rounds), original);
      rounds[0].end_tick = 500;
      rounds[0].round = 50;
      rounds.push({round:4,start_tick:300,end_tick:400});
      assert.deepEqual(clock.locate(20), {tick:20,round:1,index:0,ended:false});
      assert.equal(clock.locate(1000).tick,220);
      const frozen = Object.freeze([Object.freeze({round:1,start_tick:0,end_tick:1})]);
      assert.equal(Timeline.create(frozen).advance(0,1).ended,true);
    """)


def test_point_intervals_and_zero_tick_are_valid():
    run_js("""
      const points = Timeline.create([{round:1,start_tick:0,end_tick:0},
                                    {round:2,start_tick:2,end_tick:2},
                                    {round:3,start_tick:4,end_tick:8}]);
      assert.deepEqual(points.advance(0,0), {tick:0,round:1,index:0,ended:false});
      assert.deepEqual(points.advance(0,1), {tick:5,round:3,index:2,ended:false});
      assert.equal(points.advance(0,4).ended,true);
    """)


@pytest.mark.parametrize("expression", [
    "[]", "null", "{}", "[null]", "[[]]", "new Array(1)",
    "[{round:1,start_tick:0}]",
    "[{round:'1',start_tick:0,end_tick:1}]",
    "[{round:true,start_tick:0,end_tick:1}]",
    "[{round:NaN,start_tick:0,end_tick:1}]",
    "[{round:1,start_tick:Infinity,end_tick:1}]",
    "[{round:1,start_tick:0,end_tick:-Infinity}]",
    "[{round:1,start_tick:2,end_tick:1}]",
    "[{round:2,start_tick:0,end_tick:1},{round:1,start_tick:2,end_tick:3}]",
    "[{round:1,start_tick:0,end_tick:1},{round:1,start_tick:2,end_tick:3}]",
    "[{round:1,start_tick:0,end_tick:2},{round:2,start_tick:1,end_tick:3}]",
    "[{round:1,start_tick:0,end_tick:2},{round:2,start_tick:2,end_tick:3}]",
])
def test_rejects_invalid_rounds(expression):
    run_js(f"assert.throws(() => Timeline.create({expression}));")


def test_rejects_invalid_tick_and_delta():
    run_js("""
      for (const value of [NaN,Infinity,-Infinity,'12',null,undefined,true]) {
        assert.throws(() => clock.locate(value), TypeError);
        assert.throws(() => clock.advance(value,0), TypeError);
        assert.throws(() => clock.advance(10,value), TypeError);
      }
      assert.throws(() => clock.advance(10,-1), RangeError);
    """)


def test_browser_global_export():
    run_js("""
      const fs = require('node:fs');
      const vm = require('node:vm');
      const context = vm.createContext({});
      vm.runInContext(fs.readFileSync(""" + json.dumps(str(CLOCK)) + """,'utf8'), context);
      assert.equal(typeof context.AgentOBTimeline.create,'function');
      assert.equal(context.AgentOBTimeline.create(rounds).advance(18,4).tick,102);
    """)
