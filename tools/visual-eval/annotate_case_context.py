#!/usr/bin/env python3
"""Extract per-case 2D context references, with explicit observation permissions.

This supplies evidence/questions and proposed paths, not human quality labels.
It never modifies the original 36-case pool or source cache.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import math
from pathlib import Path
import sys

import polars as pl

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("context_casebook_support",ROOT/'tools/visual-eval/build_directing_casebook.py')
support=importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name]=support
SPEC.loader.exec_module(support)
DEFAULT_BOOK=ROOT/'data/derived/directing-standard-v1/casebook-worker-final'
DEFAULT_OUT=ROOT/'data/derived/directing-standard-v1/context-reference-v1'
CATEGORIES=support.CATEGORIES
USER_JOURNAL=ROOT/'docs/visual-eval-v0/user-playback-review-20261005.md'


def user_evidence(card):
    headings={'READ-R1':'## R1 · 用户原话','READ-R2':'## R2 · 用户原话','DEF-R2':'## R2 · 用户原话',
              'COOP-R4':'## R4与版本管理 · 用户原话','WAIT-R5':'## R5 · Spinx等待镜头偏长'}
    sections={headings[s['case_id']]for s in card['seed_case_aliases']if s['case_id']in headings}
    quotes=[]
    if sections:
        rows=USER_JOURNAL.read_text().splitlines();section=None
        for i,line in enumerate(rows,1):
            if line.startswith('## '):section=line
            if section in sections and line.startswith('User: '):
                quotes.append({'verbatim':line[len('User: '):],'source':support.fingerprint(USER_JOURNAL),'line_start':i,'line_end':i,
                               'scope':'original user observation; exact ticks/policy selection not independently confirmed'})
    return {'verbatim_and_source':quotes,'prior_user_journal':str(USER_JOURNAL)if quotes else None,
            'rule':'User statements are original source quotes, not Assistant hypotheses; no User quote is invented for unreviewed or proxy-metric cards'}


def fact(kind,tick,players,payload,source,*,start_tick=None):
    return {"kind":kind,"start_tick":tick if start_tick is None else start_tick,"max_support_tick":tick,
            "players":players,"payload":payload,"source":source,"evidence_role":"source_observation",
            "quality_judgment":None}


def permissions(unit,p,end,tr):
    t=unit['max_support_tick']
    return {f"h{h}":t<=min(p+h*tr,end) for h in (0,5,10,30)}


def safe_output(book,out):
    lexical=out.absolute()
    if any(part.is_symlink() for part in [lexical,*lexical.parents]):
        raise ValueError('Output symlink paths are not allowed')
    out=out.resolve();allowed=(ROOT/'data/derived').resolve()
    if out.exists()or not out.is_relative_to(allowed)or out.is_relative_to(book.resolve()):
        raise ValueError('Fresh derived output outside original casebook required')
    return out


def frame_at(world,r,tick):
    found=next((f for f in reversed(world['frames']) if f[0]==r and f[1][0]<=tick),None)
    if found is None:return None
    players=[]
    for i,p in enumerate(world['players']):
        vals=found[1][1+i*7:1+(i+1)*7]
        if len(vals)!=7:raise ValueError("Incomplete source frame")
        players.append({"player":p['name'],"x":vals[0],"y":vals[1],"health":vals[2],"alive":bool(vals[3]),
                        "yaw":vals[4],"weapon":world['weapons'][vals[5]],"side":"T" if vals[6] else "CT"})
    return {'tick':found[1][0],'round':r,'players':players}


def raw_event_unit(event,source):
    kind=event.get('event_name') or event.get('type')
    players=list(dict.fromkeys(p for p in (event.get('attacker_name'),event.get('user_name'),event.get('assister_name')) if p))
    payload={k:v for k,v in event.items() if v is not None and k not in {'event_name','type'}}
    return fact(kind,event['tick'],players,payload,source)


def firearm(event):
    name=str(event.get('weapon')or'').lower()
    return (event.get('event_name')or event.get('type'))=='weapon_fire' and bool(name) and not any(k in name for k in ('knife','bayonet','grenade','flash','molotov','incendiary','c4'))


def four_gap_clues(cache,card,events,world_source,event_source):
    p=card['provenance'];a,b,r,tr=p['window_start_tick'],p['window_end_tick'],p['round'],p['tick_rate']
    world=cache['world'];raw_frames=[f for f in world['frames'] if f[0]==r and a<=f[1][0]<=b]
    snapshots=[frame_at(world,r,f[1][0])for f in raw_frames]
    found={k:[]for k in ('BREAK','RESET','SPACE','SAVE')}
    for snap in snapshots:
        for player in snap['players']:
            if not player['alive'] or not any(k in player['weapon'].lower()for k in ('awp','ssg')):continue
            enemies=[q for q in snap['players']if q['alive'] and q['side']!=player['side']]
            if not enemies:continue
            enemy=min(enemies,key=lambda q:math.hypot(q['x']-player['x'],q['y']-player['y']))
            dist=math.hypot(enemy['x']-player['x'],enemy['y']-player['y'])
            if dist<700:
                found['BREAK'].append(fact('sniper_close_geometry_context',snap['tick'],[player['player'],enemy['player']],
                    {'weapon':player['weapon'],'distance_source_units':round(dist,2),'meaning_limit':'close XY geometry; visibility and weapon advantage remain unknown'},world_source));break
        if found['BREAK']:break
    for e in events:
        if not firearm(e)or not e.get('user_name')or not a<=e['tick']<=b:continue
        before=frame_at(world,r,e['tick']);after=next((s for s in snapshots if s['tick']>=e['tick']+3*tr),None)
        if before is None or after is None:continue
        pre=next((q for q in before['players']if q['player']==e['user_name']),None);post=next((q for q in after['players']if q['player']==e['user_name']),None)
        if pre is None or post is None or not pre['alive']or not post['alive']:continue
        distance=math.hypot(post['x']-pre['x'],post['y']-pre['y'])
        if distance>320:
            found['RESET'].append(fact('fire_followed_by_displacement',after['tick'],[e['user_name']],
                {'weapon_fire_tick':e['tick'],'weapon':e.get('weapon'),'before':pre,'after':post,'distance_source_units':round(distance,2),
                 'event_source':event_source,'meaning_limit':'shot then movement; missed shot/intentional recovery not established'},world_source,start_tick=e['tick']));break
    if snapshots:
        first,last=snapshots[0],snapshots[-1]
        for before,after in zip(first['players'],last['players']):
            if before['player']!=after['player']:raise ValueError('World player order drift')
            name=before['player'];distance=math.hypot(after['x']-before['x'],after['y']-before['y'])
            hurts=[e for e in events if (e.get('event_name')or e.get('type'))=='player_hurt' and a<=e['tick']<=b and name in(e.get('attacker_name'),e.get('user_name'))]
            if before['alive']and after['alive']and distance>500 and not hurts:
                found['SPACE'].append(fact('movement_without_recorded_hurt_involvement',b,[name],
                    {'start':before,'end':after,'distance_source_units':round(distance,2),'recorded_hurt_involvement_count':0,
                     'end_position_sample_tick':last['tick'],'hurt_search_end_tick':b,
                     'event_source':event_source,'meaning_limit':'movement observed; territorial control/counterfactual enemy response unknown'},world_source,start_tick=first['tick']));break
    for e in events:
        if (e.get('event_name')or e.get('type'))!='round_end'or e.get('winner')not in('T','CT')or not a<=e['tick']<=b:continue
        snap=frame_at(world,r,e['tick'])
        if snap:
            losing=[q for q in snap['players']if q['alive'] and q['side']!=e['winner']]
            if losing:found['SAVE'].append(fact('losing_side_survivors_at_result',e['tick'],[q['player']for q in losing],
                {'winner':e['winner'],'reason':e.get('reason'),'sample_tick':snap['tick'],'survivors':losing,
                 'meaning_limit':'survival at known result; saving intent/hunt motive/future buy value unknown','world_source':world_source},event_source))
    return found


def annotate(card,cache,event_rows,event_source):
    card=copy.deepcopy(card);p=card['provenance'];a,b,r,tr=p['window_start_tick'],p['window_end_tick'],p['round'],p['tick_rate']
    context=p['context_start_tick'];world=cache['world'];world_source=next(f for f in cache['sources']if Path(f['path']).name=='comparison-world.json')
    raw=[e for e in event_rows if context<=e['tick']<=b]
    # Explicit round association: raw combat-event round is often null.
    for e in raw:
        matches=[number for number,(lo,hi)in cache['bounds'].items()if lo<=e['tick']<=hi]
        if matches!=[r]:raise ValueError('Event lies outside the case source round')
    now=frame_at(world,r,a);before=frame_at(world,r,context)
    units=[]
    if before:units.append(fact('context_start_snapshot',before['tick'],[q['player']for q in before['players']],before,world_source))
    if now:units.append(fact('publish_snapshot',now['tick'],[q['player']for q in now['players']],now,world_source))
    freeze=world.get('grenades',{}).get('freeze',{})
    ft=freeze.get('snapshot_tick',{}).get(str(r));equipment=freeze.get('loadout',{}).get(str(r))
    if ft is not None and equipment is not None and ft<=a:
        units.append(fact('round_start_equipment',ft,list(equipment),{'equipment':equipment,'snapshot_not_current_inventory':True},world_source))
    kinds={'weapon_fire','player_hurt','player_death','bomb_planted','bomb_defused','bomb_exploded','round_start','round_end','round_freeze_end'}
    units.extend(raw_event_unit(e,event_source)for e in raw if(e.get('event_name')or e.get('type'))in kinds)
    for k,kind in [('throws','utility_first_projectile_sample'),('c4_events','c4_event')]:
        rows=world.get('grenades',{}).get(k,[])
        if k=='c4_events':
            recent=[e for e in rows if e.get('round')==r and e['tick']<=a]
            if recent:
                e=recent[-1];units.append(fact('latest_observed_c4_event',e['tick'],[e.get('player')]if e.get('player')else[],e,world_source))
        for e in rows:
            if e.get('round')==r and context<=e['tick']<=b:
                actors=[e.get('owner')or e.get('player')];units.append(fact(kind,e['tick'],[v for v in actors if v],e,world_source))
    clues=four_gap_clues(cache,card,raw,world_source,event_source)
    units.extend(f for values in clues.values()for f in values)
    units.sort(key=lambda u:(u['max_support_tick'],u['kind']))
    round_end=cache['bounds'][r][1]
    for i,u in enumerate(units):
        u['unit_id']=f"{card['case_id']}-F{i+1:03d}"
        u['permissions']=permissions(u,a,round_end,tr)
        u['knowledge_role']='causal_at_publish'if u['max_support_tick']<=a else('authorized_future_fact'if any(u['permissions'].values())else'posthoc_only_after_30s')
    refs={kind:[u for u in units if u['kind']==kind]for kind in {u['kind']for u in units}}
    causal=[u for u in units if u['permissions']['h0']]
    current_row=next((row for row in reversed(cache['comparison']['tracks']['rule']['rows'])if row['round']==r and row['tick']<=a),None)
    current=current_row['target_player_id']if current_row else None
    alive=[q for q in(now or{}).get('players',[])if q['alive']]
    questions=[];paths=[];stories=[]
    def question(category,text,evidence,unknown):
        questions.append({'category':category,'question':text,'fact_unit_ids':[u['unit_id']for u in evidence],
                          'answer_status':'source_facts_ready_editorial_answer_pending','not_answered_by_2d_alone':unknown})
    segments=card['evidence']['verified_actual_camera_segments']['rule']
    question('READ',f"当前规则镜头从{current or'空镜头'}开始，窗口内{len(segments)}个实际相机时段；哪些交接来得及理解人物和位置？",[],['未逐例视觉检查，准确体验阈值与紧急例外仍待产品取舍'])
    if current:
        paths.append({'family':'continue_current_story','players':[current],'minimum_permission':'h0','evidence_unit_ids':[u['unit_id']for u in refs.get('publish_snapshot',[])],
                      'proposal':f'保留当前{current}，在出现新的可见局势依据时讨论退出；不因后续击杀者身份自动换人。',
                      'status':'proposed_unjudged','acceptance':None})
    for e in refs.get('player_hurt',[])+refs.get('player_death',[]):
        who='、'.join(e['players']);h=next((k for k,v in e['permissions'].items()if v),None)
        question('ACTION',f"{who}在tick{e['max_support_tick']}的已记录交战，原镜头覆盖了哪些过程，哪些参与者或时段没有被交代？",[e],['2D身份覆盖可查；真实第一可见时刻和瞄准画面清晰度未知'])
        if h:
            paths.append({'family':'participant_process','players':e['players'][:2],'minimum_permission':h,'evidence_unit_ids':[e['unit_id']],
                          'proposal':'在该许可窗口中讨论围绕交战双方的持续镜头或有理由的交接；后续结果不能证明0秒选择正确。',
                          'status':'proposed_unjudged','acceptance':None})
            stories.append({'story_type':'recorded_combat','players':e['players'],'support_tick':e['max_support_tick'],'minimum_permission':h,'fact_unit_ids':[e['unit_id']]})
    utilities=refs.get('utility_first_projectile_sample',[])
    if utilities:
        q=utilities[0];question('SUPPORT',f"{q['players'][0]if q['players']else'未知投掷者'}的{q['payload'].get('kind')}实体首次记录在tick{q['max_support_tick']}，这段是否需要交代投掷者与接敌者的关系？",utilities,['投掷实体首样本与weapon_fire是不同锚点；配合意图、实际遮挡与有效视野未知'])
        for u in utilities[:3]:
            h=next((k for k,v in u['permissions'].items()if v),None)
            if h:stories.append({'story_type':'observed_utility_activity','players':u['players'],'support_tick':u['max_support_tick'],'minimum_permission':h,'fact_unit_ids':[u['unit_id']]})
    bombs=[u for u in units if u['kind']in{'c4_event','bomb_planted','bomb_defused','bomb_exploded','latest_observed_c4_event'}]
    if bombs:question('OBJECTIVE',f"C4相关事实最后锚点为tick{bombs[-1]['max_support_tick']}，哪些投放、争夺或处理进度应进入镜头说明？",bombs,['是否安全下包、真实可见性、进攻方计划尚未认证'])
    if refs.get('round_start_equipment'):question('ECON','这回合的开局武器/护甲/余额有哪些差异；这些差异是否改变本窗口值得交代的机会？',refs['round_start_equipment'],['开局快照不等于当前完整库存；武器当前经济价值和夺枪意图未知'])
    for category,values in clues.items():
        if not values:continue
        matches=[u for u in units if u['kind']==values[0]['kind']]
        who='、'.join(matches[0]['players'])
        text={'BREAK':f'{who}出现狙击武器与近距XY几何；原先架线条件是否仍成立，是否值得交代其应对？',
              'RESET':f'{who}开火后出现位移；这是重新接敌、换位还是撤离，应怎样解释镜头接续？',
              'SPACE':f'{who}移动且没有记录到该人伤害参与；这段移动是否交代新的位置关系或对手反应？',
              'SAVE':f'{who}在已知回合结果边界仍存活；是否有保留装备、追击或等待的故事值得交代？'}[category]
        question(category,text,matches,[matches[0]['payload']['meaning_limit']])
        for u in matches:
            h=next((k for k,v in u['permissions'].items()if v),None)
            if h:paths.append({'family':f'{category.lower()}_context_explanation','players':u['players'],'minimum_permission':h,
                              'evidence_unit_ids':[u['unit_id']],'proposal':'可讨论持续交代该人物局势或与另一人物有依据的交接；事实线索不是必须切镜的理由。',
                              'status':'proposed_unjudged','acceptance':None})
    long=[s for s in segments if s['original_end_tick']-s['original_start_tick']>=8*tr]
    if long:question('WAIT',f"窗口涉及{long[0]['target_player_id']}至少{(long[0]['original_end_tick']-long[0]['original_start_tick'])/tr:.2f}秒原始长镜头；当刻期待与退出依据是什么？",[],['长镜头时长本身不能判坏，镜头后果也不能证明等待合理'])
    if len(stories)>1:question('MULTI',f"本窗口有{len(stories)}条带不同人物/时间锚点的活动线索；哪些属于同一过程，哪些值得竞争注意力？",[],['时间接近不证明空间独立或同时交战；尚未做故事分组/独立人评'])
    question('PLAN',f"P={a}时T/CT存活为{sum(q['side']=='T'for q in alive)}/{sum(q['side']=='CT'for q in alive)}，当前{current or'未知'}镜头需要交代哪些位置或协同信息？",refs.get('publish_snapshot',[]),['战术计划和真实意图未知；原导播选择不自动成为合理答案'])
    return {'case_id':card['case_id'],'independent_story_id':card['independent_story_id'],'seed_case_aliases':card['seed_case_aliases'],
            'status':'source_context_reference_editorial_unjudged','is_gold_standard':False,'human_quality_annotation':None,
            'provenance':p,'publish_tick':a,'permissions_rule':'unit.max_support_tick <= min(P+H*tick_rate, same-round end); known posthoc facts never justify H0',
            'source_information_units':units,'before_publish_context_unit_ids':[u['unit_id']for u in causal],
            'actual_camera_segments':copy.deepcopy(card['evidence']['verified_actual_camera_segments']),
            'causal_context_summary':{'actual_current_rule_target':current,'alive_players_at_publish':alive,'recent_recorded_events':[u['unit_id']for u in causal if u['kind']not in{'round_start_equipment','context_start_snapshot','publish_snapshot'}]},
            'answerable_2d_questions':questions,'competing_story_hypotheses':stories,'path_families':paths,
            'four_category_gaps':{k:{'status':'specific_source_clue_unjudged'if v else'no_matching_source_clue_in_this_window','unit_ids':[u['unit_id']for u in units if v and u['kind']==v[0]['kind']],
                                   'actual_category_membership':None}for k,v in clues.items()},
            'user_evidence':user_evidence(card),
            'assistant_observation_role':'mechanical source verification and proposed 2D questions; no visual quality verdict',
            'unknowns':['No per-case screen inspection performed in this extraction','Exact line of sight, sight blockage, scope and ammo/reload are not established',
                        'Tactical intent, failed-shot cause, territory ownership and future economic utility are unjudged',
                        'Acceptable timing/paths and editorial tradeoffs require review; no weighted quality score or forced unique answer'],
            'completion':{'source_binding':True,'temporal_permissions':True,'publish_context':now is not None,'recorded_action_units':True,
                          'individual_questions':bool(questions),'editorial_path_acceptance':False,'visual_quality_review':False,'human_gold':False}}


def describe_fact(unit):
    p=unit['payload'];kind=unit['kind']
    if kind in {'context_start_snapshot','publish_snapshot'}:
        return '; '.join(f"{q['player']} {q['side']} {'alive'if q['alive']else'dead'} HP{q['health']} {q['weapon']} XY({q['x']},{q['y']})"for q in p['players'])
    if kind=='player_hurt':return f"{p.get('attacker_name')} → {p.get('user_name')}，{p.get('weapon')} 伤害{p.get('dmg_health')}，剩余HP{p.get('health')}"
    if kind=='player_death':return f"{p.get('attacker_name')} → {p.get('user_name')}，{p.get('weapon')}；助攻{p.get('assister_name')}，闪光助攻{p.get('assistedflash')}"
    if kind=='weapon_fire':return f"{p.get('user_name')} 使用{p.get('weapon')}（原始weapon_fire锚点）"
    if kind=='round_start_equipment':return '；'.join(f"{name}: {'/'.join(v.get('weapons',[]))}，余额{v.get('balance')}，护甲{v.get('armor')}"for name,v in p['equipment'].items())
    if kind=='utility_first_projectile_sample':return f"{p.get('owner')} {p.get('kind')}，实体{p.get('entity_id',p.get('entity'))}，XY({p.get('x')},{p.get('y')})；实体首次样本，不等同开火tick"
    if 'meaning_limit'in p:return json.dumps(p,ensure_ascii=False,separators=(',',':'))
    return json.dumps(p,ensure_ascii=False,separators=(',',':'))


def markdown(reference):
    p=reference['provenance'];lines=[f"# {reference['case_id']} · {p['match']} R{p['round']}",f"\nP={reference['publish_tick']}；故事窗 {p['window_start_tick']}–{p['window_end_tick']} tick。状态：事实参考，叙事未判。",'\n## 当刻前情',f"\n规则当刻镜头：{reference['causal_context_summary']['actual_current_rule_target']}。",'\n## 本例问题']
    snapshot=reference['causal_context_summary']['alive_players_at_publish']
    lines.insert(5,'\n当刻存活：'+ '；'.join(f"{q['player']}({q['side']},HP{q['health']},{q['weapon']},XY{q['x']}/{q['y']})"for q in snapshot)+'。')
    lines.insert(2,f"\n[原回放]({p['playback_url']})；原卡别名：{', '.join(s['case_id']for s in reference['seed_case_aliases'])or'无'}。")
    for q in reference['answerable_2d_questions']:lines.append(f"\n- **{q['category']}**：{q['question']} 依据：{', '.join(q['fact_unit_ids'])or'实际相机时段/当刻上下文'}。未判：{'；'.join(q['not_answered_by_2d_alone'])}")
    lines.append('\n## 原镜头轨迹（不是合理答案）')
    for s in reference['actual_camera_segments']['rule']:
        lines.append(f"\n- {s['start_tick']}–{s['end_tick']} {s['target_player_id']}；完整原段{s['original_start_tick']}–{s['original_end_tick']}，{(s['original_end_tick']-s['original_start_tick'])/p['tick_rate']:.2f}秒。")
    lines.append('\n## 带许可边界的事实')
    for u in reference['source_information_units']:
        permitted=','.join(k for k,v in u['permissions'].items()if v)or'仅事后'
        lines.append(f"\n- {u['unit_id']} · tick{u['max_support_tick']} · {u['kind']} · {'/'.join(u['players'])or'局势'} · {permitted}。{describe_fact(u)}。")
    lines.append('\n## 待审路径族与活动线索')
    for path in reference['path_families']:
        lines.append(f"\n- {path['family']}：{'/'.join(path['players'])}，最低许可{path['minimum_permission']}；{path['proposal']} 接受状态未判。")
    lines.append(f"\n竞争活动线索{len(reference['competing_story_hypotheses'])}条，详见JSON；未认证为独立故事。User原意见来源：{reference['user_evidence']['prior_user_journal']or'无原User来源'}；本文件其余均为Assistant机械提取/待审问题。")
    for quote in reference['user_evidence']['verbatim_and_source']:
        lines.append(f"\n> User原话（源行{quote['line_start']}）：{quote['verbatim']}")
    lines.extend(['\n## 未知',*['\n- '+x for x in reference['unknowns']]])
    return '\n'.join(lines)+'\n'


def build(book: Path,out: Path):
    out=safe_output(book,out)
    payload=json.loads((book/'casebook.json').read_text());manifest=json.loads((book/'manifest.json').read_text())
    for f in manifest['outputs']:support.checked(f)
    sources=[support.fingerprint(book/'casebook.json'),support.fingerprint(book/'manifest.json'),support.fingerprint(USER_JOURNAL),
             support.fingerprint(Path(__file__)),support.fingerprint(Path(support.__file__))]
    caches={};events={};event_sources={}
    for card in payload['cases']:
        original=book/'cases'/f"{card['case_id']}.json"
        if json.loads(original.read_text())!=card:raise ValueError('Original individual case differs from casebook payload')
        sources.append(support.fingerprint(original))
        key=card['provenance']['cache_key']
        if key not in caches:
            caches[key]=support.load_cache(ROOT/'data/derived/director-library'/key)
            source=next(f for f in caches[key]['status']['stages']['parse']['files']if Path(f['path']).name=='events.parquet')
            event_sources[key]=support.checked(source);events[key]=pl.read_parquet(source['path']).to_dicts()
        if card['provenance']['demo_sha256']!=caches[key]['sha']:raise ValueError('Case demo binding differs')
    references=[annotate(card,caches[card['provenance']['cache_key']],events[card['provenance']['cache_key']],event_sources[card['provenance']['cache_key']])for card in payload['cases']]
    if len(references)!=36 or len({r['independent_story_id']for r in references})!=36:raise ValueError('Expected original 36 independent stories')
    for cache in caches.values():sources.extend(cache['sources'])
    sources.extend(event_sources.values());sources=list({f['path']:f for f in sources}.values())
    for f in sources:support.checked(f)
    out.mkdir(parents=True);(out/'cases').mkdir()
    for r in references:
        (out/'cases'/f"{r['case_id']}.json").write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
        (out/'cases'/f"{r['case_id']}.md").write_text(markdown(r))
    matrix=[{'case_id':r['case_id'],'match':r['provenance']['match'],'round':r['provenance']['round'],'fact_units':len(r['source_information_units']),
             'causal_at_P_units':sum(u['permissions']['h0']for u in r['source_information_units']),'questions':len(r['answerable_2d_questions']),
             'gap_categories_with_clue':[k for k,v in r['four_category_gaps'].items()if v['unit_ids']],'completion':r['completion']}for r in references]
    report={'kind':'source_checked_case_context_reference','status':'36_context_references_editorial_unjudged','case_count':36,'is_gold_standard':False,
            'matrix':matrix,'gap_clue_counts':{k:sum(bool(r['four_category_gaps'][k]['unit_ids'])for r in references)for k in('BREAK','RESET','SPACE','SAVE')},
            'sources':sources,'builder':support.fingerprint(Path(__file__)),'source_casebook':str(book.resolve()),
            'claims_not_made':['No human quality annotation','No verified visual judgment','No causal decision correctness inferred from future outcome'],
            'outputs':[support.fingerprint(p)for p in sorted(out.rglob('*'))if p.is_file()]}
    (out/'completion-matrix.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    index=['# 36故事上下文参考 v1','\n逐例事实和问题已补齐；合理路径仍是待审方案，视觉判断与真人金标未完成。','\n|案例|比赛/回合|事实数|四类线索|参考|','|---|---|---:|---|---|']
    for row in matrix:index.append(f"|{row['case_id']}|{row['match']} R{row['round']}|{row['fact_units']}|{','.join(row['gap_categories_with_clue'])or'无匹配线索'}|[逐例参考](cases/{row['case_id']}.md) / [事实JSON](cases/{row['case_id']}.json)|")
    (out/'index.md').write_text('\n'.join(index)+'\n')
    for f in sources:support.checked(f)
    receipt={'builder':report['builder'],'sources':sources,'source_inputs_verified_after_write':True,
             'outputs':[support.fingerprint(p)for p in sorted(out.rglob('*'))if p.is_file()]}
    (out/'manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--book',type=Path,default=DEFAULT_BOOK);parser.add_argument('--out',type=Path,default=DEFAULT_OUT);args=parser.parse_args()
    if not Path('/Volumes/ORICO').is_mount():raise ValueError('ORICO must be mounted')
    result=build(args.book,args.out);print(json.dumps({'case_count':result['case_count'],'gap_clue_counts':result['gap_clue_counts']},ensure_ascii=False))
