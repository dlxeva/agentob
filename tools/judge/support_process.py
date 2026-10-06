"""Posthoc sequence audit for a specified flash-helper → executor path family.

Matching this family is not a universal quality score: defender-side and other
stories may be reasonable. Raw flash assistance must independently support the
relationship before the sequence is counted as verified flash cooperation.
"""
from bisect import bisect_right


def audit_flash_handoff(rows, *, flash_tick, death_tick, helper, executor,
                        raw_assistedflash, tick_rate=64):
    if type(flash_tick) is not int or type(death_tick) is not int or not 0 <= flash_tick < death_tick:
        raise ValueError('ordered flash and death ticks required')
    ticks=[r['tick'] for r in rows]
    if not ticks or any(a>=b for a,b in zip(ticks,ticks[1:])):
        raise ValueError('nonempty strictly ordered decisions required')
    before=bisect_right(ticks,flash_tick)-1
    after=bisect_right(ticks,flash_tick)
    peak=bisect_right(ticks,death_tick-1)-1
    result={'kind':'specified_flash_helper_executor_family','raw_relation_verified':raw_assistedflash is True,
            'helper':helper,'executor':executor,'flash_tick':flash_tick,'death_tick':death_tick,
            'matched':None,'human_quality_verified':False,'alternative_paths_may_be_reasonable':True}
    if before<0 or after>=len(rows) or peak<after:
        return {**result,'unknown_reason':'insufficient decision coverage for phases'}
    round_id=rows[before]['round']
    if any(r['round']!=round_id for r in rows[before:peak+1]):
        return {**result,'unknown_reason':'story crosses decision round boundary'}
    if raw_assistedflash is not True:
        return {**result,'unknown_reason':'raw death does not establish flash assistance'}
    helper_at_throw=rows[before]['target_player_id']==helper
    first_executor=rows[after]['target_player_id']==executor
    held_executor=first_executor and all(r['target_player_id']==executor for r in rows[after:peak+1])
    helper_start=before
    while helper_start>0 and rows[helper_start-1]['round']==round_id and rows[helper_start-1]['target_player_id']==helper:
        helper_start-=1
    prepare_ticks=flash_tick-rows[helper_start]['tick'] if helper_at_throw else 0
    preparation=helper_at_throw and prepare_ticks>0
    return {**result,'matched':bool(preparation and first_executor and held_executor),
            'helper_visible_preparation':preparation,'helper_at_raw_throw':helper_at_throw,
            'executor_at_first_published_decision_after_throw':first_executor,
            'executor_held_until_death_before_recovery':held_executor,
            'helper_prepare_ticks':prepare_ticks,'helper_prepare_seconds':prepare_ticks/tick_rate,
            'first_decision_after_throw_tick':rows[after]['tick'],
            'handoff_grid_lag_seconds':(rows[after]['tick']-flash_tick)/tick_rate,
            'executor_expression_ticks':death_tick-rows[after]['tick'] if first_executor else 0,
            'reference_scope':'camera-identity sequence only; first-person visibility and intent remain unknown'}
