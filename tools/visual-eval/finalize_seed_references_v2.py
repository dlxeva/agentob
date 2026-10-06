#!/usr/bin/env python3
"""Finalize six source-bound local references without fabricating human gold.

Completeness means every protocol field has evidence or a specific unknown.
It does not mean a case has been visually watched or editorially accepted.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import polars as pl

ROOT=Path(__file__).resolve().parents[2]


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);sys.modules[name]=value;spec.loader.exec_module(value)
    return value


support=module('seed_v2_casebook_support',ROOT/'tools/visual-eval/build_directing_casebook.py')
context=module('seed_v2_context_support',ROOT/'tools/visual-eval/annotate_case_context.py')
OLD=ROOT/'data/derived/directing-standard-v1/seed-review-v1'
CONTEXT=ROOT/'data/derived/directing-standard-v1/context-reference-v1'
STRICT=ROOT/'data/derived/delayed-process-study-20261005/verified-mouz-live-handoff-v2'
OUT=ROOT/'data/derived/directing-standard-v1/seed-reference-v2'
IDS=('READ-R1','READ-R2','DEF-R2','COOP-R4','WAIT-R5','METRIC-R11')
MAP={'READ-R1':'READ-R1','READ-R2':'READ-R2','DEF-R2':'READ-R2','COOP-R4':'COOP-R4','WAIT-R5':'WAIT-R5','METRIC-R11':'METRIC-R11'}
DIMS=('validity_and_causality','readability','key_process','necessary_context','handoff_and_exit','attention_tradeoff')
ACCEPT_FIELDS=('required_information_units','acceptable_path_families','phase_windows_and_target_sets','handoff_relations_and_continuity_constraints',
               'timing_tolerance_and_evidence','clear_failure_boundaries','reasonable_tradeoffs','unresolved_questions')
MISSING={
 'validity_and_causality':'尚未逐字段重审原Rule特征生成与候选生成的可用时间，源日志/输出身份检查不能单独证明完整因果链；严格候选只在已记录授权support边界上判断。',
 'readability':'未逐例在正常播放速度看完整窗口；人物辨识和上下文切换所需时长未被标定，0.5秒拒绝只构成局部判据。',
 'key_process':'未观察主镜呈现的完整行动过程及观众可理解性；身份在参与者上不证明过程交代完整。',
 'necessary_context':'缺少逐段观看后的信息单元覆盖记录，以及防守视线/遮挡和观众是否已经获得前情的证据。',
 'handoff_and_exit':'除R4指定关系的轨迹匹配外，尚无逐个交接的观看记录、进入/退出信息依据和紧急短镜例外裁决。',
 'attention_tradeoff':'缺少同一当刻竞争故事的独立观看价值判断和产品取舍；事件多或未来杀伤不构成自动胜出理由。'}


def checked(f):return support.checked(f)


def ref(source,locator):
    return {**source,'locator':locator}


def unknown(reason,source_refs=()):
    return {'value':None,'status':'unknown','reason':reason,'evidence_refs':list(source_refs)}


def make_phase(identifier,goal,targets,refs,*,start=None,end=None,why=None,scope='retrospective_expected_representation_not_H0_instruction'):
    return {'phase_id':identifier,'goal':goal,'target_set':targets,
            'start_tick':start,'end_tick':end,'time_status':'source_anchored'if start is not None and end is not None else'unknown',
            'time_role':'recorded_source_anchor_extent_not_editorial_tolerance'if start is not None and end is not None else'editorial_phase_timing_unresolved',
            'time_unknown_reason':why if start is None or end is None else'Exact first visual preparation/contact can still differ from recorded anchors',
            'evidence_refs':refs,'use_scope':scope}


def path(identifier,description,phases,conditions,refs,*,unknown_reason=None):
    return {'family_id':identifier,'description':description,'phase_ids':phases,'conditions':conditions,
            'entry_basis':'Use contemporaneous or explicitly authorized-window evidence; never choose a future killer solely from the outcome',
            'exit_basis':'New information justifies the handoff/exit; exact editorial timing remains provisional unless a local criterion is specified',
            'evidence_refs':refs,'acceptance':None,'status':'proposed_unjudged','unjudged_reason':unknown_reason or'尚无该路径的逐例正常速度观看与产品接受记录',
            'human_acceptance':None}


def information(identifier,description,refs,*,missing=None):
    return {'information_unit_id':identifier,'description':description,'evidence_refs':refs,
            'source_status':'source_fact_available'if not missing else'partially_unknown','missing_source_fact':missing,
            'required_scope':'local_reference_information_goal_not_unique_camera_or_gold'}


def actual_segments(rows,a,b,r,end,tr,source):
    rows=[x for x in rows if x.get('round')==r]
    changes=[x for i,x in enumerate(rows)if i==0 or x['target_player_id']!=rows[i-1]['target_player_id']]
    result=[]
    for i,row in enumerate(changes):
        stop=changes[i+1]['tick']if i+1<len(changes)else end
        if row['tick']>=b or stop<=a:continue
        result.append({'start_tick':max(a,row['tick']),'end_tick':min(b,stop),'original_start_tick':row['tick'],'original_end_tick':stop,
                       'target_player_id':row['target_player_id'],'full_shot_dwell_seconds':(stop-row['tick'])/tr,
                       'entry_action':row.get('action'),'entry_reason_codes':row.get('reason_codes'),
                       'entry_blocked_by':row.get('blocked_by'),'source':ref(source,f"row tick={row['tick']} round={r}")})
    return result


def target_at(rows,r,tick):
    row=next((x for x in reversed(rows)if x.get('round')==r and x['tick']<=tick),None)
    return row['target_player_id']if row else None


def short_shots(segments,raw,tr):
    result=[]
    for s in segments:
        if s['target_player_id']is None or s['full_shot_dwell_seconds']>0.5:continue
        deaths=[e for e in raw if e.get('event_name')=='player_death'and e.get('user_name')==s['target_player_id']
                and s['original_start_tick']<=e['tick']<=s['original_end_tick']]
        result.append({**s,'classification':'death_boundary_unjudged'if deaths else'ordinary_no_recorded_death_boundary',
                       'death_events':deaths,'criterion':'User rejects ordinary shots lasting <=0.5s; emergency exceptions are unresolved'})
    return result


def judgment(verdict,reason,evidence,*,status='provisional',missing=(),basis='Assistant source-forensics',variants=None):
    return {'verdict':verdict,'problem_degree':'local_constraint_failure'if verdict=='problem'else('not_scored'if verdict=='unknown'else'local_scope_only'),
            'reason':reason,'evidence_refs':evidence,'judgment_source':basis,'reference_status':status,
            'not_judged':list(missing),'variant_judgments':variants or{},'human_acceptance':None,'human_gold':False}


def validate_card(card):
    """Fail closed on empty sections, missing evidence and implicit future gold."""
    errors=[]
    validation=card.get('evidence',{}).get('source_validation',{})
    if not all(validation.get(k)is True for k in('input_hashes_verified','raw_fact_rows_checked','actual_logs_read')):
        errors.append('source verification flags missing or false')
    if not card.get('evidence',{}).get('source_fact_units'):errors.append('no source fact units')
    acc=card.get('acceptability',{})
    for k in ACCEPT_FIELDS:
        if not acc.get(k):errors.append(f'empty acceptability.{k}')
    for u in acc.get('required_information_units',[]):
        if not u.get('description')or not u.get('evidence_refs'):errors.append('required information unit lacks source evidence')
        if u.get('source_status')=='partially_unknown'and not u.get('missing_source_fact'):errors.append('unknown information unit lacks specific missing fact')
    for p in acc.get('acceptable_path_families',[]):
        if not p.get('conditions')or not p.get('evidence_refs')or not p.get('phase_ids'):errors.append('path lacks conditions/phases/source')
        if p.get('acceptance')is not None or p.get('human_acceptance')is not None:errors.append('fake human/path acceptance')
        known_phases={x.get('phase_id')for x in acc.get('phase_windows_and_target_sets',[])}
        if not set(p.get('phase_ids',[])).issubset(known_phases):errors.append('path references absent phase')
    for p in acc.get('phase_windows_and_target_sets',[]):
        if p.get('start_tick')is None or p.get('end_tick')is None:
            if not p.get('time_unknown_reason'):errors.append('unknown phase timing lacks reason')
        elif p['start_tick']>p['end_tick']:errors.append('invalid phase bounds')
        if p.get('target_set')is None and not p.get('target_unknown_reason'):errors.append('unknown target set lacks reason')
        if not p.get('evidence_refs'):errors.append('phase lacks source')
    for k in DIMS:
        j=card.get('presentation_review',{}).get('judgments',{}).get(k)
        if not j or j.get('verdict')not in{'accept','problem','unknown','not_applicable'}or not j.get('reason')or not j.get('evidence_refs'):
            errors.append(f'incomplete dimension {k}')
        elif j['verdict']=='unknown'and not j.get('not_judged'):errors.append(f'unknown dimension lacks missing facts {k}')
        elif j.get('human_acceptance')is not None or j.get('human_gold')is not False:errors.append(f'fake human dimension {k}')
    for u in card.get('evidence',{}).get('source_fact_units',[]):
        if not u.get('source',{}).get('sha256'):errors.append('fact lacks source hash')
        if u['max_support_tick']>card['causal_review']['cutoff_tick']and u['permissions']['h0']:errors.append('future fact mislabeled causal H0')
    pres=card.get('presentation_review',{})
    if pres.get('normal_speed_watch',{}).get('status')!='not_performed':errors.append('fabricated normal speed watch')
    if card.get('quality_annotation_complete')is not False or card.get('is_gold_standard')is not False:errors.append('unknown counted as completed gold')
    return {'protocol_fields_complete':not errors,'errors':errors,
            'quality_annotation_complete':False,'human_gold':False,'visual_quality_annotation_complete':False,
            'acceptability_fields':{k:'filled_or_explicit_unknown'if acc.get(k)else'missing'for k in ACCEPT_FIELDS},
            'judgment_dimensions':{k:'filled_or_explicit_unknown'if pres.get('judgments',{}).get(k)else'missing'for k in DIMS}}


def profiles(name,units,now,user_refs,hard_ref,log_refs,comparison):
    def select(kinds,players=None):
        found=[u for u in units if u['kind']in kinds and(players is None or any(p in u['players']for p in players))]
        return [ref(u['source'],u['unit_id'])for u in found]
    snaps=select({'publish_snapshot','context_start_snapshot'})
    user=user_refs or snaps
    actions=select({'player_hurt','player_death'});utility=select({'utility_first_projectile_sample','weapon_fire'})
    a=now['tick'];phases=[];paths=[];required=[];fail=[];trades=[];unresolved=[];relations=[]
    if name in{'READ-R1','READ-R2'}:
        required=[information('identity_and_position','让观众辨认当前人物及与局部过程相关的位置关系',snaps+user),
                  information('continuous_local_process','同一故事的接续应有可读停留，不以姓名回跳代替局势交代',[hard_ref]+log_refs)]
        phases=[make_phase('establish_local_context','交代人物与当前故事',[q['player']for q in now['players']if q['alive']],snaps,why='User未定该段精确进入/退出；原日志段界不是金标时间')]
        paths=[path('sustain_one_legitimate_participant','持续交代当刻有依据的一方',['establish_local_context'],['人物与同一故事关系有源依据','不得普通<=0.5秒切入后即离开'],snaps+[hard_ref]),
               path('readable_related_handoff','在关系明确时切到另一方',['establish_local_context'],['出现当刻或许可窗内可说明的关系/局势变化','新镜头保留足够读取时间；精确时长未定'],user+log_refs)]
        fail=[{'boundary':'ordinary_flash','rule':'普通镜头停留<=0.5秒即切走违反User局部硬约束；死亡/失效紧急例外尚未批准','evidence_refs':[hard_ref]},
              {'boundary':'immediate_return_without_information','rule':'回跳不能只靠换人本身交代新信息；是否有效须另看实际信息单元','evidence_refs':log_refs}]
        trades=[{'description':'宁可损失某些最佳选镜，也不要普通快闪；这不批准任意2秒阈值或所有漏镜','evidence_refs':[hard_ref],'decision':'User directional constraint, exact parameter pending'}]
        if name=='READ-R2':
            duel=select({'player_hurt','player_death'},{'torzsi','soulfly'})
            required.append(information('torzsi_soulfly_process','回顾12062/12068/12075伤害至12081击杀时，单独核对torzsi–soulfly过程是否得到交代',duel))
            phases.append(make_phase('duel_recorded_execution','记录动作锚点覆盖，不能倒推H0应选谁',['torzsi','soulfly'],duel,start=12062,end=12081))
            paths.append(path('steady_duel_side','可持续交代交战任一方',['duel_recorded_execution'],['该交战在当刻已发生或被该延迟档授权','不要求总是跟击杀者；不证明真实第一可见时刻'],duel))
            trades.append({'description':'原版12081在torzsi，dwell候选在Brollan；消除快闪伴随具体身份覆盖损失，不能合成为整体更好','evidence_refs':duel+log_refs,'actual_loss':comparison['r2_loss'],'decision':'separate dimensions; no total score'})
    elif name=='DEF-R2':
        defenders=[q['player']for q in now['players']if q['alive']and q['side']=='CT']
        required=[information('attack_and_defense_relationship','交代进攻推进与存活防守者的位置/人数/应对关系',snaps+user),
                  information('utility_and_defender_response','进攻道具后可交代防守承受/应对；真实视野与架枪空间不能由近距代替',utility+user,missing='未认证防守方实际视线、遮挡、动作空间及应对画面')]
        phases=[make_phase('defense_setup','防守人数/部署与进攻关系',defenders,snaps+user,why='防守交代没有唯一tick窗；User口述未给精确边界'),
                make_phase('utility_response','有依据地交代防守应对',defenders,utility+user,why='记录投掷锚点不等于首次视野失效/应对开始')]
        paths=[path('attack_then_defense_response','先交代进攻，再有依据地给防守',['defense_setup','utility_response'],['防守者与该处进攻/道具有已知关联','应对信息可见且尚未交代；不能固定T/CT轮换'],user+snaps+utility),
               path('stay_attack_with_context_available','维持进攻主体，但说明防守关系',['defense_setup'],['2D展示能使防守关系可理解','持续镜头仍有新增或有效期待'],snaps+user,unknown_reason='尚无观众是否已获得必要防守信息的逐段记录')]
        fail=[{'boundary':'false_defense_visibility','rule':'不得把XY接近或未来击杀当成已知防守视野/必然机会','evidence_refs':snaps+utility},
              {'boundary':'forced_side_alternation','rule':'固定T/CT交替不是本例标准，必须说明新增信息','evidence_refs':user}]
        trades=[{'description':'保持进攻过程连贯与补充防守局势均可成立；没有一个已批准防守目标或固定切换时刻','evidence_refs':user+snaps,'decision':'unjudged'}]
    elif name=='COOP-R4':
        flash=select({'weapon_fire','utility_first_projectile_sample'},{'Wicadia'});duel=select({'player_hurt','player_death'},{'XANTARES','Brollan'})
        required=[information('helper_preparation','交代Wicadia准备/投掷来源；持闪姿势与瞄向尚未实看',user+flash,missing='未逐例观看持闪/瞄准画面，原始weapon_fire不证明准备姿势'),
                  information('throw_anchor','raw weapon_flashbang27083与实体首样本27089分别说明',flash),
                  information('executor_process','交代XANTARES接敌及27241击杀/闪助攻记录，助攻不证明预谋',duel+user)]
        phases=[make_phase('helper_preparation','Wicadia准备/投出',['Wicadia'],user+flash,why='准备意图/持闪第一可见时刻未认证；26768是实际候选入镜而非金标准备起点'),
                make_phase('throw_handoff','投出后转入接敵者',['Wicadia','XANTARES'],flash+log_refs,start=27083,end=27089),
                make_phase('executor_recorded_action','XANTARES执行',['XANTARES','Brollan'],duel,start=27229,end=27241)]
        paths=[path('user_helper_to_executor','Wicadia准备/投出→XANTARES执行',['helper_preparation','throw_handoff','executor_recorded_action'],['明确投掷者与接敵者关系','许可窗口能支持关联；H0不能用未来闪助攻','实际主镜持续到可理解阶段，精确容差未定'],user+flash+duel),
               path('other_information_equivalent_relation','其他能表达协作关系的路径',['helper_preparation','executor_recorded_action'],['同样说明投掷来源、投出动作与接敵者','不能只捕获死者/击杀结果便宣称表达了配合'],user+flash+duel)]
        fail=[{'boundary':'cooperation_by_outcome_only','rule':'只凭27241闪助攻或捕获击杀不能证明准备→投出→执行关系已被观众理解','evidence_refs':duel+user},
              {'boundary':'claimed_path_without_actual_handoff','rule':'若声称符合User指定路径，实际主镜必须出现Wicadia到XANTARES交接；原版/dwell实际先切Brollan','evidence_refs':log_refs+user}]
        trades=[{'description':'严格v2 H5/H10/H30匹配Wicadia26768→XANTARES27088→Spinx27241；这是指定路径的源轨迹匹配，非真人接受或整体质量金标','evidence_refs':log_refs+flash+duel,'path_match':comparison['r4_match'],'decision':'local_reference_match_only'}]
        relations=[{'from':'Wicadia','to':'XANTARES','relation':'helper/recorded flash assist to executor; verified assist relation, tactical intent unknown',
                    'handoff_tick_candidate':27088,'raw_throw_tick':27083,'projectile_first_sample_tick':27089,
                    'continuity':'strict candidate Wicadia26768–27088, XANTARES27088–27241; 5.0s and2.390625s are actual holds, not required gold durations',
                    'evidence_refs':log_refs+flash+duel,'minimum_permission_for_outcome_association':'must authorize raw flashassist/death27241; not H0 at preceding P'}]
    elif name=='WAIT-R5':
        competition=select({'weapon_fire','utility_first_projectile_sample'},{'XANTARES','MAJ3R','soulfly','Brollan'})
        required=[information('current_expectation','解释Spinx等待时的当刻期待、支持与退出条件',snaps+user,missing='几何距离不能证明接敵即将发生；没有完整等待期观看信息变化记录'),
                  information('competing_processes','等待期记录了其他人物投掷/开枪，不能称全段毫无事情',competition),
                  information('renewal_or_exit','比较支持是否更新、竞争活动是否值得接入，而非只数38.5秒',user+log_refs,missing='竞争过程当刻可读价值与等待失效时间未判')]
        phases=[make_phase('observed_spinx_hold','审查长等待支持及竞争活动',['Spinx'],user+log_refs,start=32088,end=34552),
                make_phase('conditional_alternative','有依据时交代竞争故事',['XANTARES','MAJ3R','soulfly','Brollan'],competition,why='活动存在不证明应该入镜；没有已接受的替代时刻/对象')]
        paths=[path('justified_wait','保留有当刻依据的等待',['observed_spinx_hold'],['期待仍有具体源支持','局势/信息持续更新；不能用后续结果倒证等待合理'],user+snaps+log_refs),
               path('evidence_led_competing_story','接入有新信息的竞争活动',['conditional_alternative'],['另一个过程有当刻或许可窗内的价值','交接解释关系且新镜头可读'],competition+user,unknown_reason='尚未判定各投掷/开火动作的视线、竞争重要性与叙事关系')]
        fail=[{'boundary':'duration_only_rejection','rule':'不能仅因38.5秒、没有击杀或后续落空判坏；本例无最大镜长金标','evidence_refs':log_refs+user},
              {'boundary':'no_activity_false_claim','rule':'不得称长等待窗没有其他事情：有XANTARES32130/34301等和其他投掷源锚点','evidence_refs':competition}]
        trades=[{'description':'等待连贯与补充其他活动均是待审路径；duration-based强制退出未获批准。原版/dwell主等待不变','evidence_refs':user+log_refs,'decision':'unjudged; max_hold_seconds=None'}]
    else:
        required=[information('process_not_proxy_name','评价行动信息单元与连续过程，不以predict/react标签变动替代观看收益',actions+log_refs),
                  information('multiple_duels','75266/75320/75451/75506事件属于需区分的交战参与者与接续事实',actions)]
        phases=[make_phase('multiple_recorded_processes','分别交代参与者及相关过程',sorted({p for u in units if u['kind']in{'player_hurt','player_death'}for p in u['players']}),actions,why='没有已接受的故事分组/先后关系，死亡tick不是唯一入镜时间')]
        paths=[path('sustain_relevant_process','跟随当刻有依据的参与者或过程',['multiple_recorded_processes'],['不把事后predict命名当进入依据','比较双方实际过程覆盖与交接'],actions+log_refs),
               path('explicit_related_handoff','在独立动作/局势变化时交接',['multiple_recorded_processes'],['说明新过程与旧过程的关系或竞争','不能按未来杀人顺序自动给镜头'],actions+log_refs)]
        fail=[{'boundary':'borrow_old_metric','rule':'旧51/131仅属于旧Rule-vs-model比较；不能复制为Rule-vs-dwell或strict候选结果','evidence_refs':log_refs},
              {'boundary':'proxy_equals_quality','rule':'代理分类变化或身份覆盖数字不能单独判定观看质量','evidence_refs':actions+log_refs}]
        trades=[{'description':'原版/dwell在75451分别malbsMd/hallzerk；这是实际身份差异，不能据此推出画面质量总判。旧51/131未迁移也未重算成新指标','evidence_refs':actions+log_refs,'decision':'known identity difference, editorial value unknown'}]
    if not relations:
        relations=[{'from':None,'to':None,'relation':'any related handoff must explain new information; no compulsory named chain in this card',
                    'continuity':'ordinary <=0.5s flash rejected; emergency exceptions and exact readable floor unresolved',
                    'time_unknown_reason':'User未给本例唯一交接/退出时间，未做独立正常速度逐段观看','evidence_refs':user+log_refs+[hard_ref]}]
    unresolved=[{'question':MISSING[d],'missing_evidence_type':d,'status':'unknown','evidence_refs':user+snaps+log_refs}for d in DIMS]
    timing={'ordinary_shot_rejection_seconds_lte':0.5,'threshold_source':'User verbatim; qualitative readability rejection',
            'evidence_refs':[hard_ref],'candidate_min_dwell_seconds':2.0,'candidate_status':'experiment_not_user_approved_exact_threshold',
            'precise_handoff_tolerance_seconds':None,'precise_tolerance_unknown_reason':'投出的一瞬间是User定性表达，尚无逐帧可见时刻和精确容差校准',
            'death_invalid_pov_exception_status':'unresolved_not_user_approved','max_hold_seconds':None,
            'max_hold_unknown_reason':'未建立按时长强制退出金标；WAIT需要当刻期待/信息更新/竞争故事证据'}
    return dict(required_information_units=required,acceptable_path_families=paths,phase_windows_and_target_sets=phases,
                handoff_relations_and_continuity_constraints=relations,timing_tolerance_and_evidence=timing,
                clear_failure_boundaries=fail,reasonable_tradeoffs=trades,unresolved_questions=unresolved)


def safe_out(out):
    p=out.absolute()
    if any(x.is_symlink()for x in[p,*p.parents]):raise ValueError('Symlink output denied')
    p=p.resolve()
    if p.exists()or not p.is_relative_to((ROOT/'data/derived/directing-standard-v1').resolve()):raise ValueError('Fresh seed output required')
    return p


def build(out=OUT):
    out=safe_out(out);sources=[]
    def bind(path,expected=None):
        f=checked(expected)if expected else support.fingerprint(path);sources.append(f);return f
    old_manifest=json.loads((OLD/'manifest.json').read_text());bind(OLD/'manifest.json')
    old={}
    for f in old_manifest['cases']:
        bind(Path(f['path']),f);c=json.loads(Path(f['path']).read_text());old[c['case_id']]=c
    if set(old)!=set(IDS):raise ValueError('Exactly original six seed IDs required')
    evidence_path=Path(old_manifest['source_evidence']['path']);bind(evidence_path,old_manifest['source_evidence']);evidence=json.loads(evidence_path.read_text())
    for f in evidence['policy_source_files']:bind(Path(f['path']),f)
    cm=json.loads((CONTEXT/'manifest.json').read_text());bind(CONTEXT/'manifest.json')
    for f in cm['outputs']:bind(Path(f['path']),f)
    contexts={name:json.loads((CONTEXT/'cases'/f'{name}.json').read_text())for name in set(MAP.values())}
    if len({x['independent_story_id']for x in contexts.values()})!=5:raise ValueError('Six seeds must map to exactly five independent stories')
    probe=json.loads((STRICT/'probe-receipt.json').read_text());probe_ref=bind(STRICT/'probe-receipt.json')
    rr=json.loads((STRICT/'review/review-receipt.json').read_text());bind(STRICT/'review/review-receipt.json')
    for f in rr['inputs']:bind(Path(f['path']),f)
    for f in rr['outputs']:bind(STRICT/'review'/f['name'],{**f,'path':str(STRICT/'review'/f['name'])})
    strict_study=json.loads((STRICT/'study.json').read_text());strict_rows={};strict_sources={}
    for h in(0,5,10,30):
        p=STRICT/f'decisions_h{h}.jsonl';strict_sources[f'strict_h{h}']=bind(p)
        rows=[json.loads(line)for line in p.read_text().splitlines()if line];strict_rows[f'strict_h{h}']=rows
        expected=strict_study['tracks'][f'h{h}']['rows']
        if [(x['tick'],x['round'],x['target_player_id'],x['action'])for x in rows]!=[(x['tick'],x['round'],x['target_player_id'],x['action'])for x in expected]:raise ValueError('Strict logs disagree with UI source track')
        for row in rows:
            lk=row['meta']['lookahead'];cap=lk['authorized_cutoff_tick']
            if any(lk.get(k) is not None and lk[k]>cap for k in('max_support_tick','max_event_support_tick','planning_cutoff_tick')):raise ValueError('Strict support exceeded authorized future cap')
        if probe['execution_audits'][f'h{h}']['boundary_violations']!=0:raise ValueError('Strict source reported future boundary failure')
    hard_doc=ROOT/'docs/playback-context-v1/hard-min-dwell-probe.md';hard_source=bind(hard_doc)
    hard_line=next((i,line[2:])for i,line in enumerate(hard_doc.read_text().splitlines(),1)if line.startswith('> 关于这个切进'))
    hard_quote={'kind':'static_User_quote_snapshot','verbatim':hard_line[1],'source':hard_source,'line':hard_line[0],
                'evidence_role':'prior human preference, not new watch/acceptance','not_human_quality_annotation':True}
    bind(context.USER_JOURNAL);bind(Path(__file__));bind(Path(context.__file__));bind(Path(support.__file__));bind(ROOT/'tests/test_finalize_seed_references.py')
    caches={};raws={};rows_cache={};cards=[]
    for name in IDS:
        src=old[name];ctx=contexts[MAP[name]];key=src['provenance']['cache_key']
        if key not in caches:
            caches[key]=support.load_cache(ROOT/'data/derived/director-library'/key);cache=caches[key];sources.extend(cache['sources'])
            f=next(f for f in cache['status']['stages']['parse']['files']if Path(f['path']).name=='events.parquet');bind(Path(f['path']),f)
            raws[key]=pl.read_parquet(f['path']).to_dicts()
        cache=caches[key];seed=next(s for s in evidence['seeds']if s['case_id']==name)
        a,b,r,tr=seed['window_start_tick'],seed['window_end_tick'],seed['round'],seed['tick_rate']
        worldsrc=next(f for f in cache['sources']if Path(f['path']).name=='comparison-world.json')
        units=copy.deepcopy([u for u in ctx['source_information_units']if a-5*tr<=u['max_support_tick']<=b])
        now=context.frame_at(cache['world'],r,a)
        if now is None:raise ValueError('Missing source publish context')
        unit=context.fact('publish_snapshot',now['tick'],[q['player']for q in now['players']],now,worldsrc)
        unit.update(unit_id=f'{name}-P-snapshot',permissions=context.permissions(unit,a,cache['bounds'][r][1],tr),knowledge_role='causal_at_publish')
        units=[u for u in units if u['kind']!='publish_snapshot']+[unit]
        for u in units:
            u['permissions']=context.permissions(u,a,cache['bounds'][r][1],tr)
            u['knowledge_role']='causal_at_publish'if u['permissions']['h0']else('authorized_future_fact'if any(u['permissions'].values())else'posthoc_only_after_30s')
            if u['kind']in{'weapon_fire','player_hurt','player_death','round_end'}:
                matches=[e for e in raws[key]if e['tick']==u['max_support_tick']and e.get('event_name')==u['kind']
                         and all(e.get(k)==u['payload'].get(k)for k in('attacker_name','user_name','weapon')if k in u['payload'])]
                if not matches:raise ValueError('Context raw fact not found in actual parquet')
        variants={};tracks={};log_refs=[]
        for v in('original','hard_min_2s'):
            source=seed['actual_camera_segments'][v][0]['source'];bind(Path(source['path']),source)
            if source['path']not in rows_cache:rows_cache[source['path']]=[json.loads(line)for line in Path(source['path']).read_text().splitlines()if line]
            rows=rows_cache[source['path']]
            # Stored original replay rows omit round; map using the source world, not a raw nullable event field.
            associated=[]
            for row in rows:
                row=dict(row)
                if row.get('round')is None:
                    match=[n for n,(lo,hi)in cache['bounds'].items()if lo<=row['tick']<=hi]
                    if len(match)!=1:continue
                    row['round']=match[0]
                associated.append(row)
            tracks[v]=associated;variants[v]=actual_segments(associated,a,b,r,cache['bounds'][r][1],tr,source);log_refs.append(ref(source,f'round={r} story {a}–{b}'))
        if name!='METRIC-R11':
            if cache['sha']!=probe['source_sha']:raise ValueError('Strict candidate demo differs')
            for v,rows in strict_rows.items():
                tracks[v]=rows;variants[v]=actual_segments(rows,a,b,r,cache['bounds'][r][1],tr,strict_sources[v]);log_refs.append(ref(strict_sources[v],f'round={r} story {a}–{b}'))
        comparison={}
        if name in{'READ-R2','DEF-R2'}:
            comparison['r2_loss']={'death_tick':12081,'attacker':'torzsi','victim':'soulfly',
                                   'original_target':target_at(tracks['original'],r,12081),'dwell_target':target_at(tracks['hard_min_2s'],r,12081),
                                   'evidence_role':'posthoc_identity_coverage_only_not_H0_instruction'}
            if comparison['r2_loss']['original_target']!='torzsi'or comparison['r2_loss']['dwell_target']!='Brollan':raise ValueError('R2 coverage-loss source drift')
        if name=='COOP-R4':
            comparison['r4_match']={v:[(x['original_start_tick'],x['original_end_tick'],x['target_player_id'])for x in variants[v]]for v in tracks}
            for v in('strict_h5','strict_h10','strict_h30'):
                values=comparison['r4_match'][v]
                if not any(x==(26768,27088,'Wicadia')for x in values)or not any(x==(27088,27241,'XANTARES')for x in values):raise ValueError('Strict R4 handoff does not match asserted local reference')
        user=ctx['user_evidence'];user_refs=[ref(q['source'],f"User quote line{q['line_start']}")for q in user['verbatim_and_source']]
        hard_ref=ref(hard_source,f'User quote line{hard_line[0]}')
        card=copy.deepcopy(src);card.update(template_version='2-local-reference',status='local_reference_protocol_complete_quality_unjudged',
                                           is_completed_annotation=False,quality_annotation_complete=False,is_gold_standard=False)
        card['provenance'].update(window_start_tick=a,window_end_tick=b,context_start_tick=max(cache['bounds'][r][0],a-5*tr),
                                  inherited_v1_window={'start':src['provenance']['window_start_tick'],'end':src['provenance']['window_end_tick']},
                                  sample_usage=['calibration','local_regression_reference'],known_prior_exposure=['User review and repeated debugging; not blind or new holdout'])
        card['provenance']['playback_url']=card['provenance']['playback_url'].split('?')[0]+f'?tick={a}'
        card['independent_story_id']=ctx['independent_story_id'];card['canonical_story_case_id']=MAP[name]
        for u in units:
            actual=next((f for f in sources if f['path']==u['source']['path']),None)
            if actual is None or actual['sha256']!=u['source']['sha256']or actual['bytes']!=u['source']['bytes']:raise ValueError('Unit source hash not bound to checked source')
        card['evidence']={'source_fact_units':units,'verified_actual_camera_segments':variants,
                          'source_validation':{'input_hashes_verified':True,'raw_fact_rows_checked':True,'actual_logs_read':True},
                          'observation_limits':ctx['unknowns'],
                          'official_reference':unknown('没有全场官方导播切镜时间线或此窗的已核验逐镜信息，不冒充官方金标准'),
                          'original_seed_card':support.fingerprint(OLD/f'{name}.json'),
                          'context_story_reference':support.fingerprint(CONTEXT/'cases'/f'{MAP[name]}.json')}
        card['evidence']['user_observation_verbatim_and_source']=user;card['evidence']['hard_readability_User_source']=hard_quote
        card['evidence']['strict_candidate_source_status']='available_MOUZ_raw_verified_v2'if name!='METRIC-R11'else'not_available_no_Liquid_strict_v2_source'
        card['evidence']['available_at_cutoff']=[u for u in units if u['permissions']['h0']]
        card['evidence']['posthoc_outcomes']=[u for u in units if not u['permissions']['h0']]
        current=target_at(tracks['original'],r,a)
        card['causal_review']={'cutoff_tick':a,'outcome_knowledge':'known_outcome','first_record_saved_before_reveal':False,
                              'candidate_targets':[q for q in now['players']if q['alive']],
                              'current_story':{'value':current,'source':log_refs[0],'actual_context':now},
                              'hold_rationale':unknown('原winning_unit是算法原因，不等于已被验证的观看价值；见源行和局势事实',log_refs),
                              'exit_conditions':[{'condition':'出现可解释的新局势或竞争过程；死亡/失效需安全退出，但是否允许短镜仍未获User参数裁决','status':'provisional','evidence_refs':log_refs+[hard_ref]}],
                              'competing_stories':ctx['competing_story_hypotheses'],'uncertainty':list(MISSING.values()),
                              'future_use_rule':'Each fact max_support_tick determines H0/5/10/30 permissions; retrospective path phases never constitute causal H0 instructions'}
        card['acceptability']=profiles(name,units,now,user_refs,hard_ref,log_refs,comparison)
        shorts={v:short_shots(ss,raws[key],tr)for v,ss in variants.items()}
        variants_j={v:{'verdict':'problem'if any(s['classification'].startswith('ordinary')for s in ss)else('unknown'if ss else'accept'),
                       'scope':'ordinary<=0.5-second local constraint only; not whole readability','evidence_refs':log_refs+[hard_ref]}
                    for v,ss in shorts.items()}
        judgments={d:judgment('unknown',MISSING[d],log_refs+user_refs or log_refs,missing=[MISSING[d]])for d in DIMS}
        judgments['readability']=judgment('problem'if variants_j['original']['verdict']=='problem'else'unknown',
            '原镜头及候选逐段按普通<=0.5秒硬判据比较；候选符合此局部条件不证明完整画面可读。',log_refs+[hard_ref],
            status='local_reference'if name in{'READ-R1','READ-R2','WAIT-R5'}else'provisional',missing=[MISSING['readability']],
            basis='User preference + Assistant actual source-duration check; no new human acceptance',variants=variants_j)
        if name=='READ-R2':
            judgments['key_process']=judgment('problem','dwell在12081在Brollan，原版在torzsi；这是具体动作身份覆盖损失，完整观看过程仍未知。',log_refs,
                                             missing=[MISSING['key_process']],variants={'original':{'verdict':'accept','scope':'death-tick participant identity only'},'hard_min_2s':{'verdict':'problem','scope':'death-tick participant identity loss'}})
        if name=='COOP-R4':
            matches={v:any(x['target_player_id']=='Wicadia'and y['target_player_id']=='XANTARES'and x['end_tick']==y['start_tick']
                           for x,y in zip(variants[v],variants[v][1:]))for v in variants}
            judgments['handoff_and_exit']=judgment('accept','严格v2 H5/H10/H30实际匹配User指定Wicadia准备/投出→XANTARES执行方向；精确时机和视觉过程未经人评。',log_refs+user_refs,
                status='local_reference',basis='User proposed relation + Assistant strict-v2 source-path match',missing=[MISSING['key_process'],'准备持闪/投出第一可见时刻与精确容差未知'],
                variants={v:{'verdict':'accept'if matches[v]else'problem','scope':'specified relation path match only'}for v in variants})
        card['presentation_review']={'normal_speed_watch':{'status':'not_performed','speed':None,'reason':'本轮只做源日志/原事实审查，没有逐例正常速度观看；旧卡R4 speed=1不迁移为新候选观看记录'},
            'speed':unknown('未逐例正常速度观看，不报告一个虚构速度'),'ui_version':{'status':'source_bound_not_watched','sources':log_refs,'strict_ui_source':ref(probe_ref,'raw_verified_flash_handoff_v2')if name!='METRIC-R11'else None},
            'information_visible':{'source_forensics_available':['same-demo 2D positions/yaw/HP/alive/weapons, events/utility and actual camera target'],
                                   'actual_watched_information':None,'unknown_reason':'源字段可用不证明观看时可辨识或确实可见'},
            'a_b_assignment_and_order':{'status':'not_performed','reason':'本轮无A/B观看或盲分配；源策略名称已知'},
            'strategy_names_and_scores_hidden':{'value':False,'reason':'本轮不是盲评，读取已知策略源日志'},
            'first_watch_notes':{'status':'not_performed','prior_User_sources':user,'reason':'User历史观看意见和Assistant本轮源审查分别记录'},
            'replay_forensics_notes':{'status':'performed','method':'raw parquet/context facts and exact actual-camera logs; source checks before and after',
                                      'short_shots_by_variant':shorts,'comparison_facts':comparison},
            'full_map_assistance':{'source_world_used':True,'normal_speed_full_map_watch':False,'limit':'源2D地图事实辅助不当作主镜正常速度观看'},
            'judgments':judgments,'proxy_results_separate_from_judgments':{'value':True,'old_51_131':'not_reused_or_recomputed_for_new_candidates',
                                                                         'proxy_numbers_are_not_quality':True}}
        card['adjudication']={'annotator_and_evidence_role':'Assistant source-forensics + explicitly attributed prior User statements',
            'independent_reviews':[],'disagreements_and_reasons':[x['description']for x in card['acceptability']['reasonable_tradeoffs']],
            'product_owner_decision':{'value':None,'reason':'仅既有User局部偏好可引用，未获六卡或新候选整体接受'},
            'dimension_statuses':{d:j['reference_status']for d,j in judgments.items()},
            'reference_scope':'local preference criterion / specified path match plus provisional source-based process references; no overall quality gold',
            'frozen_version_and_hash':{'version':'seed-reference-v2','self_hash_location':'manifest outputs; no circular embedded self-SHA'}}
        card['protocol_completeness']=validate_card(card)
        if not card['protocol_completeness']['protocol_fields_complete']:raise ValueError(card['protocol_completeness']['errors'])
        cards.append(card)
    sources=list({f['path']:f for f in sources}.values())
    for f in sources:checked(f)
    out.mkdir(parents=True);(out/'source-snapshots').mkdir()
    (out/'source-snapshots/user-hard-readability-quote.json').write_text(json.dumps(hard_quote,ensure_ascii=False,indent=2)+'\n')
    for c in cards:(out/f"{c['case_id']}.json").write_text(json.dumps(c,ensure_ascii=False,indent=2)+'\n')
    index=['# 六卡局部参考 v2','', '协议字段完整，整体quality_annotation_complete=false；五个独立故事，六卡不是六个独立样本。','',
           '|卡|独立故事|原卡窗|六维状态|本地源卡|播放窗口|','|---|---|---|---|---|---|']
    for c in cards:
        link=c['provenance']['playback_url'].split('?')[0]+f"?tick={c['provenance']['window_start_tick']}"
        dims='; '.join(f"{d}:{j['verdict']}({j['reference_status']})"for d,j in c['presentation_review']['judgments'].items())
        index.append(f"|{c['case_id']}|{c['canonical_story_case_id']}|{c['provenance']['window_start_tick']}–{c['provenance']['window_end_tick']}|{dims}|[{c['case_id']}]({c['case_id']}.json)|[原窗口]({link})|")
    index+=['',f'[R4严格v2候选窗口](http://127.0.0.1:8796/{STRICT.relative_to(ROOT)}/review/director.html?tick=26768)；默认原Rule，须选择候选未来档。','']
    (out/'index.md').write_text('\n'.join(index))
    for f in sources:checked(f)
    report={'version':'seed-reference-v2','status':'protocol_complete_local_reference_quality_unjudged','case_count':6,'independent_story_count':5,'merge_map':MAP,
            'protocol_complete':True,'quality_annotation_complete':False,'is_human_gold':False,'normal_speed_watch_performed':False,
            'sources':sources,'builder':support.fingerprint(Path(__file__)),'source_inputs_verified_before_after':True,
            'cases':[{ 'case_id':c['case_id'],'story_id':c['independent_story_id'],'protocol':c['protocol_completeness']}for c in cards],
            'outputs':[support.fingerprint(p)for p in sorted(out.rglob('*'))if p.is_file()],
            'root_reports_used_as_evidence':False,'default_policy_changed':False}
    (out/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',type=Path,default=OUT);args=parser.parse_args()
    if not Path('/Volumes/ORICO').is_mount():raise ValueError('ORICO must be mounted')
    result=build(args.out);print(json.dumps({k:result[k]for k in('case_count','independent_story_count','protocol_complete','quality_annotation_complete')},ensure_ascii=False))
