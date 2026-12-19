"""Temporal regressions in the real renderer, without starting a browser."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

TEMPLATE = Path(__file__).resolve().parents[1] / 'player/index.template.html'
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required for the renderer checks')


def run(script):
    result = subprocess.run([NODE, '-e', 'const assert=require("node:assert/strict");\n'+script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def bomb_function():
    text = TEMPLATE.read_text()
    return text[text.index('  function c4StateAt('):text.index('  function drawBombIcon(')]


def test_bomb_rewind_round_boundary_and_no_future_equipment_carrier():
    setup = '''
    const D={meta:{rounds:[1,2]},roundBounds:{1:[8,96],2:[104,200]}};
    let cur=1;
    const FREEZE={causal_carrier:true,end_tick:{1:20,2:120},loadout:{1:{future:{weapons:['C4 Explosive']}}}};
    const C4E=[{tick:12,round:1,type:'pickup',player:'a'},
      {tick:15,round:1,type:'dropped',x:10,y:20},
      {tick:16,round:1,type:'pickup',player:'b'},
      {tick:100,round:1,type:'planted',x:30,y:40},
      {tick:120,round:2,type:'pickup',player:'c'}];
    '''
    run(setup+bomb_function()+'''
      assert.equal(c4StateAt(10).carrier,null);
      assert.equal(c4StateAt(12).carrier,'a');
      assert.equal(c4StateAt(15).carrier,null);
      assert.equal(c4StateAt(15).dropped.x,10);
      assert.equal(c4StateAt(16).carrier,'b');
      assert.equal(c4StateAt(16).dropped,null);
      assert.equal(c4StateAt(12).carrier,'a');
      cur=2;
      assert.equal(c4StateAt(104).planted,null);
      assert.equal(c4StateAt(104).carrier,null);
      assert.equal(c4StateAt(120).carrier,'c');
    ''')


def test_fire_renderer_uses_matched_entity_expiry_and_recorded_end():
    text=TEMPLATE.read_text()
    block=text[text.index('  const fireEnds ='):text.index('  const smokes =')]
    run('''const TICK_RATE=64; const G={effects:[
      {tick:10,kind:'fire_start',entity_id:1,round:1,x:0,y:0},
      {tick:11,kind:'fire_start',entity_id:2,round:1,x:100,y:100,end_tick:25},
      {tick:20,kind:'fire_end',entity_id:2,round:1,x:100,y:100},
      {tick:30,kind:'fire_end',entity_id:1,round:1,x:0,y:0}]};
    '''+block+"assert.deepEqual(fires.map(e=>e.end),[30,25]);")
