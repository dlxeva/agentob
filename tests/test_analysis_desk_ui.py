"""Regression checks against the actual analysis UI and build validation."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
pytestmark=pytest.mark.skipif(not NODE,reason='Node is required for the analysis UI helpers')
TEMPLATE=ROOT/'player/index.template.html'
sys.path.insert(0,str(ROOT/'player'))
SPEC=importlib.util.spec_from_file_location('analysis_build',ROOT/'player/build.py')
build=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


def js(body):
    text=TEMPLATE.read_text()
    helpers=text[text.index('  // Analysis helpers:'):text.index('  // End analysis helpers.')]
    result=subprocess.run([NODE,'-e',
                          'const assert=require("node:assert/strict");\n'+helpers+body],
                          capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_kill_navigation_advances_even_when_prerolls_share_the_same_position():
    js('''
      const kills=[{tick:100},{tick:110},{tick:300}];
      const first=analysisKillIndex(kills,0,1,null);
      assert.equal(first,0);
      assert.equal(analysisKillIndex(kills,0,1,{index:first,position:0}),1);
      assert.equal(analysisKillIndex(kills,0,1,{index:1,position:0}),2);
      assert.equal(analysisKillIndex(kills,0,-1,{index:1,position:0}),0);
      assert.equal(analysisKillIndex(kills,20,1,{index:1,position:0}),0);
    ''')


def test_score_only_counts_completed_rounds_and_keeps_teams_through_side_swap():
    js('''
      const d={meta:{rounds:[1,2]},players:[{name:'a',team:'CT'},{name:'b',team:'T'}],
        frames:[],roundBounds:{},teamByRound:{1:{a:'CT',b:'T'},2:{a:'T',b:'CT'}},
        stats:{rounds:[{r:1,end_tick:60,winner:'T'},{r:2,end_tick:120,winner:'CT'}]}};
      const sides=analysisSides(d);
      assert.deepEqual(analysisScore(d,sides,59),{CT:0,T:0});
      assert.deepEqual(analysisScore(d,sides,60),{CT:0,T:1});
      assert.deepEqual(analysisScore(d,sides,120),{CT:0,T:2});
      assert.equal(sides[2].a,'T');
      d.stats.rounds[1].winner=null;
      assert.deepEqual(analysisScore(d,sides,60),{CT:0,T:1});
      assert.equal(analysisScore(d,sides,120),null);
      delete d.stats.rounds[0].end_tick;
      assert.equal(analysisScore(d,sides,30),null);
    ''')


def test_frame_sides_fill_legacy_missing_team_fields_and_csv_preserves_names():
    js('''
      const d={meta:{rounds:[1,2]},players:[{name:'a'}],teamNames:{0:'CT',1:'T'},
        roundBounds:{1:[0,99],2:[100,199]},frames:[
          [0,10,20,90,1,0,0,0],[100,10,20,90,1,0,0,1]]};
      const sides=analysisSides(d);
      assert.equal(sides[1].a,'CT');assert.equal(sides[2].a,'T');
      assert.equal(csvCell('a,b'),'"a,b"');
      assert.equal(csvCell('a"b'),'"a""b"');
      assert.equal(csvCell(null),'');
    ''')


def source_pair(tmp_path):
    sources={}
    for key in ('ticks','events','loadout','demo'):
        p=tmp_path/key;p.write_text(key)
        sources[key]={'path':str(p),'bytes':p.stat().st_size,
                      'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'available':True}
    data={'meta':{'rounds':[1],'sources':sources},'stats':{'rounds':[{'r':1,'kills':7}]}}
    summary={'sources':{k:dict(v) for k,v in sources.items()},'rounds':[{'round':1,'kills':7}]}
    return data,summary


def test_build_accepts_matching_summary_and_refuses_foreign_or_changed_sources(tmp_path):
    data,summary=source_pair(tmp_path)
    build.verify_summary_binding(data,summary)
    summary['sources']['events']['sha256']='0'*64
    with pytest.raises(SystemExit,match='来源不一致'):
        build.verify_summary_binding(data,summary)
    summary['sources']['events']=dict(data['meta']['sources']['events'])
    (tmp_path/'loadout').write_text('changed')
    with pytest.raises(SystemExit,match='来源.*已改变'):
        build.verify_summary_binding(data,summary)


def test_build_refuses_missing_sources_or_different_round_statistics(tmp_path):
    data,summary=source_pair(tmp_path)
    summary['rounds'][0]['kills']=8
    with pytest.raises(SystemExit,match='击杀口径不一致'):
        build.verify_summary_binding(data,summary)
    summary['rounds'][0]['kills']=7
    summary['sources']['demo']['available']=False
    with pytest.raises(SystemExit,match='来源未核对'):
        build.verify_summary_binding(data,summary)
