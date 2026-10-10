#!/usr/bin/env python3
"""Case navigation with causal task state alongside the existing 2D viewer."""
import argparse
import html
import json
from pathlib import Path

CASES=[('R2防守',2,11408,12192),('R4配合',4,26688,27392),('Spinx等待',5,32088,34552)]


def build(root):
    root=Path(root)
    rows=[json.loads(line) for line in (root/'mouz/decisions_combined.jsonl').read_text().splitlines()]
    data=[]
    for row in rows:
        a=row['meta']['process_task']
        data.append({'tick':row['tick'],'target':row['target_player_id'],'task':a['task'],
                     'process':a['derived_process'],'defer':a['deferred_reason'],
                     'codes':row['reason_codes'],'support':a['max_support_tick']})
    stats={ident:json.loads((root/ident/'metrics.json').read_text()) for ident in ['mouz','liquid']}
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    buttons=''.join(f'<button data-tick="{lo}">{html.escape(name)}</button>' for name,r,lo,hi in CASES)
    table='<table><tr><th>比赛/版本</th><th>漏镜</th><th>完整动作留镜</th><th>切镜</th><th>普通短镜</th></tr>'
    labels={'baseline':'原版','control':'共同2秒下限','combined':'过程任务候选'}
    for ident, tracks in stats.items():
        for key,m in tracks.items():
            table+=f'<tr><td>{ident} / {labels[key]}</td><td>{m["miss"]}</td><td>{m["full_action_hold"]}</td><td>{m["switches"]}</td><td>{m["ordinary_short_shots"]}</td></tr>'
    table+='</table>'
    page=r'''<!doctype html><html lang="zh"><meta charset="utf-8"><title>AgentOB · 因果过程任务三个案例</title>
<style>body{margin:20px;background:#141619;color:#e1e6ea;font:15px system-ui}h1{font-size:24px}p{line-height:1.65}button,select{background:#29313c;color:white;border:1px solid #566477;border-radius:5px;padding:9px;margin:4px}main{display:grid;grid-template-columns:minmax(680px,1fr) 340px;gap:16px}iframe{width:100%;height:820px;border:1px solid #455160}aside{padding:15px;background:#202630;border-radius:6px}aside p{white-space:pre-wrap}table{border-collapse:collapse;margin-top:20px}td,th{border:1px solid #455160;padding:8px}@media(max-width:1000px){main{display:block}aside{margin-top:12px}}small{color:#b3bfcd}</style>
<h1>过程状态补好了；这轮尚未改善三个指定镜头</h1>
<p>当前与过去信息（H=0）。对照与候选共用2秒普通停留下限，原版保留回退。任务识别、任务获得镜头、画面质量分别检查。</p>
<nav>BUTTONS <select id="track"><option value="combined">过程任务候选</option><option value="control">共同下限对照</option><option value="baseline">原版Rule</option></select> <a style="color:#8fc5ff" href="liquid/review/director.html">Liquid整场反例检查</a></nav>
<main><iframe id="screen" src="mouz/review/director.html?tick=11408"></iframe><aside><h2 id="stamp">等待播放台</h2><small>这里显示候选在同一tick的任务审计；切换对照轨时，右侧仍用于解释候选为何提出或放弃请求。</small><h3>正在请求交代什么</h3><p id="task"></p><h3>当前已知过程</h3><p id="process"></p><h3>为何没有执行</h3><p id="defer"></p><p id="support"></p><small>近邻与持械只支持假设，墙体/第一人称可见性未知。任务累计展示2秒也未证明观感合格。</small></aside></main>
METRICS
<p>注意：下限相对原版减少普通快闪，但本次两场漏镜增加；不能称全面变好。任务相对同下限对照的覆盖指标不变，MOUZ多1次切镜。报告与逐事件差异保留，默认导播未替换。</p>
<script id="audit-data" type="application/json">PAYLOAD</script><script>
const rows=JSON.parse(document.getElementById('audit-data').textContent),frame=document.getElementById('screen'),track=document.getElementById('track');
const WORD={defense_context:'补充防守方背景',support_handoff:'交代投闪后的潜在受益者',waiting_alternative:'等待期间的竞争过程',pending:'待展示',showing:'正在展示',fulfilled:'展示量完成（观感未评）',expired:'过期未完成',cancelled_actor_unavailable:'参与者失效',protected_rule_or_camera_recovery:'原有事件优先级保护了当前选择，任务不能替换它',shared_hard_floor:'共同停留下限暂时阻止切镜'};
function setTrack(){try{const select=frame.contentDocument.getElementById('policy');if(select){select.value=track.value;select.dispatchEvent(new Event('change'));}}catch(e){document.getElementById('stamp').textContent='页面连接失败：'+e.message;}}
track.onchange=setTrack;frame.onload=setTrack;
for(const b of document.querySelectorAll('button[data-tick]'))b.onclick=()=>{frame.src='mouz/review/director.html?tick='+b.dataset.tick;};
function at(t){let a=0,b=rows.length-1,result=null;while(a<=b){let m=(a+b)>>1;if(rows[m].tick<=t){result=rows[m];a=m+1;}else b=m-1;}return result;}
function render(){try{let body=frame.contentDocument?.body;if(!body?.dataset.tick)return;const tick=+body.dataset.tick,row=at(tick);if(!row)return;document.getElementById('stamp').textContent='R'+body.dataset.round+' · '+(tick/64).toFixed(2)+'s · '+body.dataset.target;
if(row.support>row.tick){document.getElementById('task').textContent='依据超出当前tick，隐藏';return;}
const t=row.task;document.getElementById('task').textContent=t?`${WORD[t.kind]||t.kind}\n目标：${t.target}\n状态：${WORD[t.status]||t.status}\n实际展示：${(t.shown_ticks/64).toFixed(2)} / 2秒\n任务建立：${(t.entered_tick/64).toFixed(2)}s`:'尚无足够事实建立展示任务';
document.getElementById('process').textContent=row.process.map(p=>{if(p.kind==='waiting_unknown')return `${p.actor}：${(p.no_observed_progress_ticks/64).toFixed(2)}秒无本版定义的进展，等待价值未知`;if(p.kind==='potential_support_setup')return `${p.actor}持闪：潜在协同者${p.potential_beneficiary}，意图未确认`;if(p.kind==='observed_support_handoff')return `${p.actor}已投闪：潜在受益者${p.potential_beneficiary}${p.request_blocked_by_pending_task?'；已有任务占用位置':''}`;return '候选存在歧义，暂不唯一指定';}).join('\n');
document.getElementById('defer').textContent=(WORD[row.defer]||row.defer||'本次未记录专门延后理由')+'\n实际规则：'+row.codes.join('、');document.getElementById('support').textContent='解释依据最晚tick '+row.support+' ≤ 决策tick '+row.tick;
}catch(e){document.getElementById('stamp').textContent='读取失败：'+e.message;}}
setInterval(render,250);
</script></html>'''
    page=page.replace('BUTTONS',buttons).replace('METRICS',table).replace('PAYLOAD',payload)
    (root/'index.html').write_text(page,encoding='utf-8')
    return root/'index.html'


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);args=p.parse_args();print(build(args.root))
