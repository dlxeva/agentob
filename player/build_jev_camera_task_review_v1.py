"""Clip-only Jev trial viewer using the existing, same-demo 2D player."""
from __future__ import annotations

import argparse
import copy
import html
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def view_row(row):
    """A local carry-forward is not a model ABSTAIN answer."""
    value = {k: row[k] for k in ('window','arm','tick','action','target_player_id','guard_reason','inference','request_id')}
    labels = {'keep_current':'保持当前镜头','same_player_task':'继续当前过程',
              'task_selected':'切到候选过程','model_abstained':'Jev弃权，继续当前镜头',
              'invalid_current_recovery':'当前对象无法继续，立即恢复','minimum_dwell':'尚未达到最短停留'}
    value['guard_text'] = labels.get(row['guard_reason'], row['guard_reason'])
    if row['arm'] == 'rule':
        value['stage'] = '本tick的规则计算记录'
    elif row['inference']:
        value['stage'] = '本tick的Jev调用记录'
    else:
        value['stage'] = '本tick未调用Jev'
        if row['guard_reason'] == 'model_abstained':
            value['guard_text'] = '接续上次镜头'
    return value


def build(out, review_name='review'):
    spec = importlib.util.spec_from_file_location('jev_clip_review_inputs', ROOT / 'tools/visual-eval/run_jev_camera_task_probe_v1.py')
    probe = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = probe
    spec.loader.exec_module(probe)
    manifest = json.loads((out / 'manifest.json').read_text())
    result_path = out / 'results.json' if (out / 'results.json').exists() else out / 'results-partial.json'
    results = json.loads(result_path.read_text())
    probe.verify_manifest(manifest)
    if results['status'] not in ('descriptive_exposed_clip_result','partial_descriptive_completed_clips'):
        raise ValueError('Audited complete-clip results required')
    partial = results['status'] == 'partial_descriptive_completed_clips'
    if partial:
        manifest['windows'] = [w for w in manifest['windows'] if w['id'] in results['completed_windows']]
    if Path(review_name).name != review_name:
        raise ValueError('Review name must be a directory name')
    review = out / review_name
    if review.exists():
        raise ValueError('Fresh review directory required')
    review.mkdir()
    decisions = probe.read_lines(out / 'decisions.jsonl')
    support = probe.source_support()
    for match in sorted({w['match'] for w in manifest['windows']}):
        source = support.load_primary(match)
        world = copy.deepcopy(source['world'])
        clip_windows = [w for w in manifest['windows'] if w['match'] == match]
        clip_rounds = {w['round'] for w in clip_windows}
        # Retain original samples surrounding each endpoint, without creating
        # new positions. The host permits only registered window playback.
        world['frames'] = [[r,f] for r,f in world['frames'] if any(w['round']==r and
                            w['start_tick']-16 <= f[0] <= w['end_tick']+16 for w in clip_windows)]
        world['meta']['rounds'] = [r for r in world['meta']['rounds'] if r in clip_rounds]
        names = [p['name'] for p in world['players']]
        windows = {w['id'] for w in manifest['windows'] if w['match'] == match}
        tracks = {}
        for arm in probe.ARMS:
            rows = [{k: r[k] for k in ('tick', 'round', 'action', 'target_player_id')}
                    for r in decisions if r['window'] in windows and r['arm'] == arm]
            rows.sort(key=lambda r: r['tick'])
            changes = []
            for i, row in enumerate(rows):
                row['player_index'] = names.index(row['target_player_id'])
                row.update(winning_unit='', reason_codes=[], blocked_by=[])
                if i == 0 or row['round'] != rows[i-1]['round'] or row['target_player_id'] != rows[i-1]['target_player_id']:
                    changes.append([row['tick'], row['player_index']])
            tracks[arm] = {'label': arm, 'pov': changes, 'rows': rows, 'fbs': [],
                           'switches': [c + ['', '', []] for c in changes], 'summaries': {},
                           'source': '公开比赛同源局部研究；没有全场策略成绩'}
        world['directorTracks'] = tracks
        world_path = review / (match + '-world.json')
        probe.dump(world_path, world)
        subprocess.run([sys.executable, str(ROOT / 'player/build.py'), '--demo', f'match={world_path}',
                        '-o', str(review / (match + '-player.html'))], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    data = {'windows': manifest['windows'], 'arms': list(probe.ARMS),
            'decisions': [view_row(r) for r in decisions], 'results': results}
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    page = r'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Jev · 镜头任务对照</title>
<style>body{margin:20px;background:#141411;color:#eee;font:15px system-ui}select,button,input{font:inherit;background:#292923;color:#eee;padding:7px;border:1px solid #666}p{color:#bbb;line-height:1.5}.cols{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}iframe{border:1px solid #555;width:100%;height:460px}pre{white-space:pre-wrap;font:13px system-ui;color:#ccc}#timeline{width:65%}#error{color:#ff927b}details{margin-top:20px}h3{font-size:15px}@media(max-width:900px){.cols{grid-template-columns:1fr}}</style>
<h1>Jev · 镜头任务试验</h1><p>__SCOPE__ 三组都只用当前信息、普通镜头最少停留2秒。这里同步播放真实调用形成的离线记录，当前播放不会发起Jev请求。窗口内独立接续，未改变默认导播。</p>
<select id="clip"></select> <button id="play" disabled>播放</button> <button id="back">退2秒</button> <select id="view"><option value="follow">跟随镜头</option><option value="wide">全图</option></select> <span id="clock"></span><p><input id="timeline" type="range" step="1"></p><p id="error"></p>
<div class="cols"><section><h3>Rule＋共同停留守卫</h3><iframe id="f0"></iframe><pre id="r0"></pre></section><section><h3>旧Jev：主事件内选人</h3><iframe id="f1"></iframe><pre id="r1"></pre></section><section><h3>新Jev：选过程、保持或弃权</h3><iframe id="f2"></iframe><pre id="r2"></pre></section></div>
<details><summary>片段结果（事后参与者覆盖，非画面金标准）</summary><pre id="stats"></pre></details>
<p>相同底座、相同demo。2D参与者覆盖不证明第一人称看清了动作。调用耗时不驱动离线播放时钟，不能据此宣称在线可用。</p><a href="../results.json">逐事件结果</a> · <a href="../manifest.json">冻结协议与来源</a>
<script id="data" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);let w,tick,ready=0,playing=false,last=null,raf=null;
const labels={mouz_r2_defense:'防守交代',mouz_r4_flash:'闪光配合',mouz_r5_wait:'长时间等待'};
const frames=D.arms.map((a,i)=>$('f'+i));D.windows.forEach((x,i)=>{const o=document.createElement('option');o.value=i;o.textContent='R'+x.round+' · '+(labels[x.id]||x.id)+' · '+(x.start_tick/64).toFixed(1)+'秒';$('clip').append(o)});
function stop(){playing=false;last=null;if(raf!==null)cancelAnimationFrame(raf);raf=null;$('play').textContent='播放'}
function fail(e){stop();$('error').textContent='回放停止：'+e.message;$('play').disabled=true}
function rowAt(arm){const rows=D.decisions.filter(r=>r.window===w.id&&r.arm===arm);return rows.filter(r=>r.tick<=tick).at(-1)}
function paint(){if(ready!==3)return;try{D.arms.forEach((a,i)=>{const api=frames[i].contentWindow.AgentOBPlayback;api.seek(tick);const s=api.state(),r=rowAt(a);if(s.tick!==tick||s.round!==w.round||s.track!==a||s.target!==r.target_player_id||s.view!==$('view').value||s.view==='follow'&&s.cameraPlayer!==r.target_player_id)throw new Error('同源镜头/播放时钟未对齐');$('r'+i).textContent=r.target_player_id+' · '+(r.action==='SWITCH'?'切镜':'保持')+'\n'+r.guard_text+' · '+r.stage});$('clock').textContent='R'+w.round+' · '+(tick/64).toFixed(2)+'秒';$('timeline').value=tick;document.body.dataset.tick=tick;document.body.dataset.window=w.id;document.body.dataset.synced='true'}catch(e){fail(e)}}
function choose(index){stop();w=D.windows[index];tick=w.start_tick;ready=0;$('error').textContent='';$('play').disabled=true;$('timeline').min=w.start_tick;$('timeline').max=w.end_tick;
const result=D.results.windows.find(x=>x.window===w.id);$('stats').textContent=JSON.stringify(result,null,2);
frames.forEach((f,i)=>{f.onload=()=>{try{const api=f.contentWindow.AgentOBPlayback;if(!api)throw new Error('播放器尚未就绪');api.setTrack(D.arms[i]);api.setView($('view').value);ready++;if(ready===3){$('play').disabled=false;paint()}}catch(e){fail(e)}};f.src=w.match+'-player.html?embed=1&track='+D.arms[i]})}
function step(now){raf=null;if(!playing)return;if(last!==null)tick=Math.min(w.end_tick,tick+(now-last)/1000*64);last=now;paint();if(tick>=w.end_tick)stop();else if(playing)raf=requestAnimationFrame(step)}
$('play').onclick=()=>{if(playing)stop();else{if(tick>=w.end_tick)tick=w.start_tick;playing=true;last=null;$('play').textContent='暂停';raf=requestAnimationFrame(step)}};$('clip').onchange=e=>choose(+e.target.value);$('timeline').oninput=e=>{stop();tick=+e.target.value;paint()};$('back').onclick=()=>{stop();tick=Math.max(w.start_tick,tick-128);paint()};$('view').onchange=()=>{stop();if(ready===3){frames.forEach(f=>f.contentWindow.AgentOBPlayback.setView($('view').value));paint()}};choose(0);
</script></html>'''.replace('__DATA__', payload).replace('href="../results.json"', f'href="../{result_path.name}"').replace('__SCOPE__',
    '原计划6段：只展示完整执行的3段（同一场MOUZ比赛）。第4段HTTP400后停止，后续未完成；不能当成整轮已完成。' if partial else '6段已曝光的校准片段。')
    (review / 'index.html').write_text(page)
    probe.dump(review / 'review-receipt.json', {'status':'clip_research_not_default',
               'manifest':probe.file_fact(out / 'manifest.json'), 'results':probe.file_fact(result_path),
               'builder':probe.file_fact(Path(__file__)), 'output':probe.file_fact(review / 'index.html'),
               'human_review':'pending', 'clock':'host owns all three embedded player clocks'})
    return review / 'index.html'


if __name__ == '__main__':
    p = argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--review-name',default='review');args=p.parse_args()
    print(build(args.out,args.review_name))
