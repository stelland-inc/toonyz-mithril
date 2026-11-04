"""RC3 pure reference checks. No provider/network calls; no automatic semantic proof."""
from pathlib import Path
import json, hashlib, copy, math
from jsonschema import Draft202012Validator
ROOT=Path(__file__).parent
REVIEW_CHECKS=('canon','causality','disclosure','dialogue','shortform','direction_alignment')
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def schema_errors(stage,response):
    schema=json.loads((ROOT/'schemas'/f'{stage}.schema.json').read_text())
    return ['SCHEMA:'+str(e.json_path) for e in Draft202012Validator(schema).iter_errors(response)]
def wrap(payload):return {'status':'ready','payload':payload,'issues':[]}
def beats(s):return [b for sc in s['scenes'] for b in sc['beats']]
def check_script(s,source_ids,entity_ids,location_ids,event_ids,required_events=(),locks=(),allow_voiceover=False):
    errors=schema_errors('adaptation',wrap(s))
    if errors:return errors
    scene_ids=[x['scene_id'] for x in s['scenes']]; bs=beats(s); ids=[b['beat_id'] for b in bs]
    if len(scene_ids)!=len(set(scene_ids)):errors.append('DUPLICATE_SCENE')
    if len(ids)!=len(set(ids)):errors.append('DUPLICATE_BEAT')
    covered=set()
    for sc in s['scenes']:
        if sc['location_ref'] not in location_ids:errors.append('UNKNOWN_LOCATION')
        if not math.isfinite(sc['estimated_duration_sec']):errors.append('INVALID_ESTIMATE')
        for b in sc['beats']:
            if not set(b['source_refs'])<=set(source_ids):errors.append('UNKNOWN_SOURCE')
            if not set(b['actor_refs'])<=set(entity_ids):errors.append('UNKNOWN_ACTOR')
            if len(b['actor_refs'])!=len(set(b['actor_refs'])):errors.append('DUPLICATE_ACTOR')
            if not set(b['event_refs'])<=set(event_ids):errors.append('UNKNOWN_EVENT')
            covered.update(b['event_refs'])
            if b['kind']=='dialogue':
                if len(b['actor_refs'])!=1:errors.append('DIALOGUE_SPEAKER_COUNT')
                if b['delivery']=='visual':errors.append('DIALOGUE_DELIVERY')
                if b['delivery']=='voiceover' and not allow_voiceover:errors.append('VOICEOVER_DISABLED')
            elif b['delivery']!='visual':errors.append('VISUAL_DELIVERY')
    if not set(required_events)<=covered:errors.append('REQUIRED_EVENT_MISSING')
    byid={b['beat_id']:b for b in bs}
    for lock in locks:
        b=byid.get(lock['beat_id'])
        if not b or b['kind']!='dialogue' or b['text']!=lock['text'] or b['actor_refs']!=[lock['speaker_ref']]:errors.append('LOCKED_DIALOGUE_CHANGED')
    for ch in s['adaptation_changes']:
        if not set(ch['source_refs'])<=set(source_ids):errors.append('UNKNOWN_CHANGE_SOURCE')
    return sorted(set(errors))
def render_story(s,entity_names=None):
    """Readable narrative derived from canonical beats; not a second authored synopsis."""
    entity_names=entity_names or {}
    return '\n\n'.join(' '.join((f"{entity_names.get(b['actor_refs'][0],b['actor_refs'][0])}: “{b['text']}”" if b['kind']=='dialogue' else b['text']) for b in sc['beats']) for sc in s['scenes'])
def render_screenplay(s,entity_names=None):
    entity_names=entity_names or {}
    return '\n\n'.join(sc['scene_id']+' | '+sc['location_ref']+' | '+sc['time_context']+'\n'+'\n'.join(b['beat_id']+' '+b['kind']+' '+(','.join(entity_names.get(a,a) for a in b['actor_refs']))+': '+b['text'] for b in sc['beats']) for sc in s['scenes'])
def check_direction(d,s,asset_ids):
    errors=schema_errors('direction',wrap(d))
    if errors:return errors
    shots=d['shots'];ids=[x['shot_id'] for x in shots]
    if len(ids)!=len(set(ids)):errors.append('DUPLICATE_SHOT')
    actual=[b for sh in shots for b in sh['primary_beat_ids']]
    expected=[b['beat_id'] for b in beats(s)]
    if actual!=expected:errors.append('BEAT_COVERAGE_OR_ORDER')
    bmap={b['beat_id']:b for b in beats(s)}
    smap={b['beat_id']:sc['scene_id'] for sc in s['scenes'] for b in sc['beats']}
    for sh in shots:
        if sh['scene_id'] not in {sc['scene_id'] for sc in s['scenes']}:errors.append('UNKNOWN_SCENE')
        if any(smap.get(b)!=sh['scene_id'] for b in sh['primary_beat_ids']):errors.append('SHOT_SCENE_MISMATCH')
        if not set(sh['asset_ids'])<=set(asset_ids):errors.append('UNKNOWN_ASSET')
        seen=set()
        for a in sh['acting']:
            key=(a['actor_ref'],a['beat_id'])
            if key in seen:errors.append('DUPLICATE_ACTING')
            seen.add(key)
            if a['beat_id'] not in bmap or a['beat_id'] not in sh['primary_beat_ids'] or a['actor_ref'] not in bmap[a['beat_id']]['actor_refs']:errors.append('ACTING_SCOPE')
    return sorted(set(errors))
def make_context(s,d,shot_ids,brief):
    by={sh['shot_id']:sh for sh in d['shots']}
    if len(shot_ids)!=len(set(shot_ids)) or any(x not in by for x in shot_ids):raise ValueError('INVALID_JOB_SHOTS')
    selected=[by[x] for x in shot_ids]
    order=[sh['shot_id'] for sh in d['shots']]
    indexes=[order.index(x) for x in shot_ids]
    if indexes!=list(range(min(indexes),max(indexes)+1)):raise ValueError('NONCONTIGUOUS_JOB')
    bmap={b['beat_id']:b for b in beats(s)}
    return {'script_hash':digest(s),'direction_hash':digest(d),'story_view':render_story(s),'shots':copy.deepcopy(selected),'beats':[copy.deepcopy(bmap[b]) for sh in selected for b in sh['primary_beat_ids']], 'previous_state':None if indexes[0]==0 else d['shots'][indexes[0]-1]['exit_state'],'next_state':None if indexes[-1]==len(order)-1 else d['shots'][indexes[-1]+1]['entry_state'],'text_policy':copy.deepcopy(brief['text_policy']),'audio_mode':brief['audio_mode']}
def review_gate(bundle,review,required_checks=REVIEW_CHECKS):
    """Record integrity gate, not authentication or a semantic classifier."""
    if not review:return ['PD_REVIEW_MISSING']
    errors=[]
    if review.get('bundle_hash')!=digest(bundle):errors.append('STALE_REVIEW')
    if review.get('decision')!='approved':errors.append('PD_NOT_APPROVED')
    if not review.get('reviewer_id') or not review.get('evidence_ref'):errors.append('REVIEW_EVIDENCE_MISSING')
    if set(review.get('checks',{}))!=set(required_checks) or any(v!='pass' for v in review.get('checks',{}).values()):errors.append('REVIEW_CHECKS_INCOMPLETE')
    if review.get('unresolved_issues'):errors.append('UNRESOLVED_ISSUES')
    return errors

def check_presets(selections,registry,mode,allowlist,d,s):
    if mode not in ('off','test','production'):return ['PRESET_MODE']
    errors=[];seen=set();reg={p['preset_id']:p for p in registry};shots={sh['shot_id']:sh for sh in d['shots']};bmap={b['beat_id']:b for b in beats(s)}
    if mode=='off' and selections:errors.append('PRESETS_DISABLED')
    for sel in selections:
        p=reg.get(sel.get('preset_id'));sh=shots.get(sel.get('shot_id'))
        if not p or not sh:errors.append('PRESET_REF');continue
        if mode=='test' and p['preset_id'] not in allowlist:errors.append('PRESET_NOT_ALLOWLISTED')
        if mode=='production' and (p['validation_status']!='verified' or not p['production_enabled']):errors.append('PRESET_UNVERIFIED')
        if p['scope_type']=='entity_beat':
            b=bmap.get(sel.get('beat_id'));actor=sel.get('actor_ref')
            if not b or actor not in b['actor_refs'] or sel.get('beat_id') not in sh['primary_beat_ids']:errors.append('PRESET_ACTOR_SCOPE')
            key=(sel['shot_id'],sel.get('beat_id'),actor,p['field'])
        else:key=(sel['shot_id'],p['field'])
        if key in seen:errors.append('PRESET_FIELD_CONFLICT')
        seen.add(key)
    return sorted(set(errors))

def check_plan(plan,brief,s,d,measured_audio_frames):
    """Server-owned generation plan. Final editing frames are deliberately absent."""
    errors=[];profile=brief.get('provider_profile',{})
    if not profile.get('verified') or not profile.get('model_id') or not profile.get('evidence_ref'):errors.append('PROVIDER_UNVERIFIED')
    budget=brief.get('limits',{}).get('budget')
    if type(budget) not in (int,float) or not math.isfinite(budget) or budget<=0:errors.append('BUDGET_UNSET')
    if brief.get('resolution') not in profile.get('resolutions',[]):errors.append('RESOLUTION_UNSUPPORTED')
    mode=brief.get('audio_mode')
    if mode not in ('external','native','silent') or mode not in profile.get('audio_modes',[]):errors.append('AUDIO_UNSUPPORTED')
    if plan.get('script_hash')!=digest(s) or plan.get('direction_hash')!=digest(d):errors.append('STALE_PLAN')
    if brief.get('execution_route')!='single_shot_first_frame':errors.append('ROUTE_OUT_OF_SCOPE')
    if 'final_timeline' in plan:errors.append('FINAL_TIMELINE_TOO_EARLY')
    fps=brief.get('fps');target=brief.get('target_duration_sec')
    if type(fps) is not int or fps<=0 or type(target) not in (int,float) or not math.isfinite(target) or target<=0:errors.append('INVALID_TIMING_INPUT')
    jobs=plan.get('jobs',[])
    if not jobs:return errors+['NO_JOBS']
    ids=[j.get('job_id') for j in jobs]
    if any(not i for i in ids) or len(ids)!=len(set(ids)):errors.append('JOB_ID')
    if [x for j in jobs for x in j.get('shot_ids',[])]!=[x['shot_id'] for x in d['shots']]:errors.append('JOB_COVERAGE')
    sb={sh['shot_id']:sh for sh in d['shots']};bb={b['beat_id']:b for b in beats(s)}
    dialogue=[b for b in beats(s) if b['kind']=='dialogue']
    if mode=='silent' and dialogue:errors.append('SILENT_WITH_DIALOGUE')
    for j in jobs:
        if len(j.get('shot_ids',[]))!=1:errors.append('SINGLE_SHOT_ROUTE')
        duration=j.get('request_duration_sec')
        if type(duration) not in (int,float) or not math.isfinite(duration) or duration<=0 or duration not in profile.get('request_durations_sec',[]):errors.append('REQUEST_DURATION_UNSUPPORTED')
        refs=j.get('reference_ids',[]);limit=profile.get('reference_limit')
        if type(limit) is not int or limit<0 or len(refs)>limit:errors.append('REFERENCE_LIMIT')
        if len(refs)!=len(set(refs)):errors.append('DUPLICATE_REFERENCE')
        needed={a for sid in j.get('shot_ids',[]) if sid in sb for a in sb[sid]['asset_ids']}
        if not needed<=set(refs):errors.append('REQUIRED_REFERENCE_MISSING')
        bs=[bb[b] for sid in j.get('shot_ids',[]) if sid in sb for b in sb[sid]['primary_beat_ids'] if b in bb]
        spoken=[b for b in bs if b['kind']=='dialogue']
        if mode=='external':
            lengths=[measured_audio_frames.get(b['beat_id']) for b in spoken]
            if any(type(v) is not int or v<=0 for v in lengths):errors.append('AUDIO_MEASUREMENT_MISSING')
            elif type(duration) in (int,float) and type(fps) is int and sum(lengths)>duration*fps:errors.append('SPEECH_DOES_NOT_FIT')
    durations=[j.get('request_duration_sec') for j in jobs]
    if type(target) in (int,float) and all(type(v) in (int,float) and math.isfinite(v) for v in durations) and sum(durations)<target:errors.append('GENERATED_DURATION_INSUFFICIENT')
    # Native mode intentionally has no pre-generation measured-audio dependency.
    return sorted(set(errors))

def check_final(t,s,target_frames,measured_audio_frames,allowed_overlays,measured_media_frames):
    errors=[]
    if t.get('script_hash')!=digest(s):errors.append('STALE_FINAL')
    cursor=0;clips=t.get('clips',[])
    if not clips:errors.append('NO_CLIPS')
    for c in clips:
        a,b=c.get('start_frame'),c.get('end_frame')
        if type(a) is not int or type(b) is not int or a!=cursor or b<=a:errors.append('CLIP_RANGE')
        cursor=b
        src_a,src_b=c.get('source_in_frame'),c.get('source_out_frame')
        available=measured_media_frames.get(c.get('media_id'))
        if type(available) is not int or available<=0:errors.append('MEDIA_MEASUREMENT_MISSING')
        elif type(src_a) is not int or type(src_b) is not int or src_a<0 or src_b>available or src_b<=src_a:errors.append('SOURCE_TRIM_RANGE')
        elif type(a) is int and type(b) is int and src_b-src_a!=b-a:errors.append('UNDECLARED_RETIMING')
    if cursor!=target_frames:errors.append('FINAL_DURATION')
    expected=[b['beat_id'] for b in beats(s) if b['kind']=='dialogue'];placed=t.get('dialogue',[])
    if [x.get('beat_id') for x in placed]!=expected:errors.append('FINAL_DIALOGUE_ORDER')
    previous=-1
    for x in placed:
        a,b=x.get('start_frame'),x.get('end_frame');m=measured_audio_frames.get(x.get('beat_id'))
        if type(a) is not int or type(b) is not int or a<0 or b>target_frames or a<previous or b<=a:errors.append('DIALOGUE_RANGE');continue
        previous=a
        if type(m) is not int or m<=0:errors.append('FINAL_AUDIO_MEASUREMENT_MISSING')
        elif b-a<m:errors.append('SPEECH_TRUNCATION')
    if any(o not in allowed_overlays for o in t.get('overlays',[])):errors.append('UNAPPROVED_OVERLAY')
    return sorted(set(errors))

def affected_nodes(changed,dependencies):
    """Transitive dependent IDs; unrelated completed artifacts are not selected."""
    affected=set(changed)
    while True:
        more={k for k,parents in dependencies.items() if set(parents)&affected}
        if more<=affected:return affected
        affected|=more


def check_generation_response(response,plan):
    errors=schema_errors('generation',response)
    if errors:return errors
    if response['status']!='ready':return ['GENERATION_NOT_READY']
    expected=[(j['job_id'],j['shot_ids']) for j in plan['jobs']]
    actual=[(j['job_id'],j['shot_ids']) for j in response['payload']['jobs']]
    if actual!=expected:errors.append('GENERATION_JOB_MISMATCH')
    return errors
