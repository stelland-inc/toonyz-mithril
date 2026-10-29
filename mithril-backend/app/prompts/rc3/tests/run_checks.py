from pathlib import Path
import sys,json,copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from contracts import *
results=[]
def record(name,condition):
 results.append({'case':name,'passed':bool(condition)})
 if not condition:print('FAIL',name)
def neg(name,base,mutation,fn,code):
 v=copy.deepcopy(base);mutation(v);record(name,code in fn(v))
s=json.loads((ROOT/'tests/script_fixture.json').read_text());d=json.loads((ROOT/'tests/direction_fixture.json').read_text())
def cs(v):return check_script(v,['SRC1'],['P1'],['L1'],['E1','E2','E3'],['E1','E2','E3'])
record('valid canonical script',not cs(s))
neg('duplicate beat',s,lambda v:v['scenes'][0]['beats'][2].update(beat_id='B1'),cs,'DUPLICATE_BEAT')
neg('unknown location',s,lambda v:v['scenes'][0].update(location_ref='bad'),cs,'UNKNOWN_LOCATION')
neg('unknown actor',s,lambda v:v['scenes'][0]['beats'][1].update(actor_refs=['bad']),cs,'UNKNOWN_ACTOR')
neg('missing speaker',s,lambda v:v['scenes'][0]['beats'][1].update(actor_refs=[]),cs,'DIALOGUE_SPEAKER_COUNT')
neg('visual dialogue',s,lambda v:v['scenes'][0]['beats'][1].update(delivery='visual'),cs,'DIALOGUE_DELIVERY')
neg('spoken action',s,lambda v:v['scenes'][0]['beats'][0].update(delivery='spoken'),cs,'VISUAL_DELIVERY')
neg('voiceover disabled',s,lambda v:v['scenes'][0]['beats'][1].update(delivery='voiceover'),cs,'VOICEOVER_DISABLED')
neg('unknown source',s,lambda v:v['scenes'][0]['beats'][0].update(source_refs=['X']),cs,'UNKNOWN_SOURCE')
neg('unknown event',s,lambda v:v['scenes'][0]['beats'][0].update(event_refs=['X']),cs,'UNKNOWN_EVENT')
neg('missing mandatory event',s,lambda v:v['scenes'][0]['beats'][0].update(event_refs=[]),cs,'REQUIRED_EVENT_MISSING')
record('locked text mismatch', 'LOCKED_DIALOGUE_CHANGED' in check_script(s,['SRC1'],['P1'],['L1'],['E1','E2','E3'],locks=[{'beat_id':'B2','text':'違う','speaker_ref':'P1'}]))
wrong=copy.deepcopy(s);wrong['adapted_story']='矛盾した別の物語'
record('second independently authored synopsis rejected',bool(cs(wrong)))
record('story and screenplay use canonical dialogue',s['scenes'][0]['beats'][1]['text'] in render_story(s) and s['scenes'][0]['beats'][1]['text'] in render_screenplay(s))
v=copy.deepcopy(s);v['scenes'][0]['beats'][1]['text']='助けて';record('both views update after dialogue edit','助けて' in render_story(v) and '助けて' in render_screenplay(v) and '도와줘' not in render_story(v))
record('fractional estimate accepted',not cs(dict(s,scenes=[dict(s['scenes'][0],estimated_duration_sec=7.25)])))
record('invalid payload type rejected',bool(schema_errors('adaptation',wrap({'scenes':None}))))
record('blocked no payload accepted',not schema_errors('adaptation',{'status':'blocked','payload':None,'issues':[{'code':'MISSING','path':'source','message':'missing','repair_owner':'input'}]}))
record('blocked cannot carry payload',bool(schema_errors('adaptation',{'status':'blocked','payload':s,'issues':[]})))
record('ready is not review approval',bool(review_gate({'script':s},None)))
def cd(v):return check_direction(v,s,['A1'])
record('valid direction',not cd(d))
neg('missing primary beat',d,lambda v:v['shots'][0].update(primary_beat_ids=['B1','B3']),cd,'BEAT_COVERAGE_OR_ORDER')
neg('dialogue before causal action rejected',d,lambda v:v['shots'][0].update(primary_beat_ids=['B2','B1','B3']),cd,'BEAT_COVERAGE_OR_ORDER')
neg('duplicate primary beat',d,lambda v:v['shots'][0].update(primary_beat_ids=['B1','B2','B2','B3']),cd,'BEAT_COVERAGE_OR_ORDER')
neg('wrong shot scene',d,lambda v:v['shots'][0].update(scene_id='wrong'),cd,'SHOT_SCENE_MISMATCH')
neg('unknown asset',d,lambda v:v['shots'][0].update(asset_ids=['missing']),cd,'UNKNOWN_ASSET')
neg('acting wrong actor',d,lambda v:v['shots'][0]['acting'][0].update(actor_ref='P2'),cd,'ACTING_SCOPE')
neg('duplicate acting instruction',d,lambda v:v['shots'][0]['acting'].append(copy.deepcopy(v['shots'][0]['acting'][0])),cd,'DUPLICATE_ACTING')
b=json.loads((ROOT/'data/brief.example.json').read_text());context=make_context(s,d,['SH1'],b)
record('whole story carried into direction job context',context['story_view']==render_story(s))
record('ordered beats carried to generation context',[x['beat_id'] for x in context['beats']]==['B1','B2','B3'])
record('text policy carried forward',context['text_policy']=={'overlays':[],'scene_text':[]})
bundle={'script':s,'direction':d};review={'bundle_hash':digest(bundle),'decision':'approved','reviewer_id':'SYNTHETIC_TEST_PD','evidence_ref':'synthetic-only','checks':{k:'pass' for k in REVIEW_CHECKS},'unresolved_issues':[]}
record('bound complete review record accepted',not review_gate(bundle,review))
neg('unknown meaning review blocks',review,lambda v:v['checks'].update(canon='unknown'),lambda v:review_gate(bundle,v),'REVIEW_CHECKS_INCOMPLETE')
neg('missing causal review blocks',review,lambda v:v['checks'].pop('causality'),lambda v:review_gate(bundle,v),'REVIEW_CHECKS_INCOMPLETE')
neg('open issue blocks',review,lambda v:v.update(unresolved_issues=['contradiction']),lambda v:review_gate(bundle,v),'UNRESOLVED_ISSUES')
neg('no evidence blocks',review,lambda v:v.update(evidence_ref=''),lambda v:review_gate(bundle,v),'REVIEW_EVIDENCE_MISSING')
changed=copy.deepcopy(bundle);changed['script']['scenes'][0]['beats'][0]['text']='갑자기 사건이 바뀐다.'
record('content edit invalidates prior semantic review','STALE_REVIEW' in review_gate(changed,review))
# Deliberately document semantic gap: no false claim of natural-language proof.
wrong=copy.deepcopy(s);wrong['scenes'][0]['beats'][2]['text']='아무도 도움을 요청하지 않았고 아무 일도 일어나지 않았다.'
record('semantic contradiction is NOT claimed detected by schema',not cs(wrong))
record('semantic contradiction cannot proceed without fresh PD review',bool(review_gate({'script':wrong,'direction':d},review)))
reg=json.loads((ROOT/'data/direction_presets.json').read_text())['presets'];sel={'preset_id':'CAM01','shot_id':'SH1'}
def cp(v,mode='test',allow=['CAM01','CAM02']):return check_presets(v,reg,mode,allow,d,s)
record('no preset baseline',not cp([],'off'))
record('allowed test candidate',not cp([sel]))
record('preset off blocks selection','PRESETS_DISABLED' in cp([sel],'off'))
record('unverified production blocked','PRESET_UNVERIFIED' in cp([sel],'production'))
record('two camera presets conflict','PRESET_FIELD_CONFLICT' in cp([sel,dict(sel,preset_id='CAM02')]))
record('not allowlisted blocked','PRESET_NOT_ALLOWLISTED' in cp([sel],allow=[]))
record('wrong actor preset scope','PRESET_ACTOR_SCOPE' in cp([{'preset_id':'ACT01','shot_id':'SH1','beat_id':'B3','actor_ref':'P2'}],allow=['ACT01']))
# Synthetic provider profile for pure guards, never an actual model/API capability.
b['provider_profile']={'verified':True,'model_id':'SYNTHETIC_ONLY','evidence_ref':'test-fixture-not-provider-evidence','audio_modes':['external','native','silent'],'resolutions':['720p'],'request_durations_sec':[8,10],'reference_limit':2};b['limits']['budget']=1;b['target_duration_sec']=8
plan={'script_hash':digest(s),'direction_hash':digest(d),'jobs':[{'job_id':'J1','shot_ids':['SH1'],'request_duration_sec':8,'reference_ids':['A1']}]}
cpplan=lambda v:check_plan(v,b,s,d,{'B2':48})
record('external voice measured before generation',not cpplan(plan))
record('external missing measurement blocked','AUDIO_MEASUREMENT_MISSING' in check_plan(plan,b,s,d,{}))
record('external speech too long blocked','SPEECH_DOES_NOT_FIT' in check_plan(plan,b,s,d,{'B2':193}))
native=copy.deepcopy(b);native['audio_mode']='native'
record('native plan needs no future measured audio',not check_plan(plan,native,s,d,{}))
record('native still needs actual provider support','AUDIO_UNSUPPORTED' in check_plan(plan,dict(native,provider_profile=dict(native['provider_profile'],audio_modes=['external'])),s,d,{}))
record('silent with dialogue blocked','SILENT_WITH_DIALOGUE' in check_plan(plan,dict(b,audio_mode='silent'),s,d,{}))
neg('final edit timeline not required before generation',plan,lambda v:v.update(final_timeline={}),cpplan,'FINAL_TIMELINE_TOO_EARLY')
neg('stale generation plan',plan,lambda v:v.update(script_hash='old'),cpplan,'STALE_PLAN')
neg('missing job reference',plan,lambda v:v['jobs'][0].update(reference_ids=[]),cpplan,'REQUIRED_REFERENCE_MISSING')
neg('unsupported duration',plan,lambda v:v['jobs'][0].update(request_duration_sec=60),cpplan,'REQUEST_DURATION_UNSUPPORTED')
neg('missing job shot',plan,lambda v:v['jobs'][0].update(shot_ids=[]),cpplan,'JOB_COVERAGE')
neg('reference limit',plan,lambda v:v['jobs'][0].update(reference_ids=['A1','A2','A3']),cpplan,'REFERENCE_LIMIT')
example=json.loads((ROOT/'data/brief.example.json').read_text());errs=check_plan(plan,example,s,d,{})
record('delivered example cannot trigger paid call',all(x in errs for x in ['PROVIDER_UNVERIFIED','BUDGET_UNSET','AUDIO_UNSUPPORTED']))
t={'script_hash':digest(s),'clips':[{'media_id':'M1','source_in_frame':0,'source_out_frame':1440,'start_frame':0,'end_frame':1440}],'dialogue':[{'beat_id':'B2','start_frame':200,'end_frame':248}],'overlays':[]}
ct=lambda v:check_final(v,s,1440,{'B2':48},[],{'M1':1440})
record('valid final timeline',not ct(t))
neg('final gap',t,lambda v:v['clips'][0].update(start_frame=1),ct,'CLIP_RANGE')
neg('final wrong length',t,lambda v:v['clips'][0].update(end_frame=1439),ct,'FINAL_DURATION')
neg('speech cutoff',t,lambda v:v['dialogue'][0].update(end_frame=247),ct,'SPEECH_TRUNCATION')
neg('final missing speech',t,lambda v:v.update(dialogue=[]),ct,'FINAL_DIALOGUE_ORDER')
neg('unapproved text',t,lambda v:v.update(overlays=[{'text':'며칠 뒤'}]),ct,'UNAPPROVED_OVERLAY')
record('native final still requires measured audio','FINAL_AUDIO_MEASUREMENT_MISSING' in check_final(t,s,1440,{},[],{'M1':1440}))

record('too short generated footage blocks full target','GENERATED_DURATION_INSUFFICIENT' in check_plan(plan,dict(b,target_duration_sec=60),s,d,{'B2':48}))
record('unmeasured source footage blocked','MEDIA_MEASUREMENT_MISSING' in check_final(t,s,1440,{'B2':48},[],{}))
neg('trim beyond real footage',t,lambda v:v['clips'][0].update(source_out_frame=1441),ct,'SOURCE_TRIM_RANGE')
neg('unplanned speed change',t,lambda v:v['clips'][0].update(source_out_frame=1400),ct,'UNDECLARED_RETIMING')

graph={'voice_B2':['beat_B2'],'plan_J1':['voice_B2','beat_B2'],'video_J1':['plan_J1'],'edit':['video_J1','video_J2'],'video_J2':['plan_J2']}
affected=affected_nodes(['beat_B2'],graph)
record('dependent voice plan video edit invalidated',set(['voice_B2','plan_J1','video_J1','edit'])<=affected)
record('unrelated completed clip preserved','video_J2' not in affected)

response=wrap({'jobs':[{'job_id':'J1','shot_ids':['SH1'],'provider_prompt':'위협 후 도움을 요청한다.'}]})
record('generation response matches planned jobs',not check_generation_response(response,plan))
neg('model invented job rejected',response,lambda v:v['payload']['jobs'][0].update(job_id='invented'),lambda v:check_generation_response(v,plan),'GENERATION_JOB_MISMATCH')
record('readable story resolves actor names','나린' in render_story(s,{'P1':'나린'}))
media_checks=('full_playback','speech','continuity','text','audio')
record('script approval cannot substitute media approval','REVIEW_CHECKS_INCOMPLETE' in review_gate(bundle,review,media_checks))

for f in sorted((ROOT/'schemas').glob('*.json')):
 Draft202012Validator.check_schema(json.loads(f.read_text()));record('schema valid '+f.name,True)
for f in sorted((ROOT/'prompts').glob('*.txt')):record('nonempty prompt '+f.name,bool(f.read_text().strip()))
record('no obsolete input names in adaptation prompt','adaptation.schema.json' in (ROOT/'prompts/02_adaptation_script.txt').read_text())
report={'version':'RC3','scope':'Local synthetic contract tests only; NOT live LLM, MITHRIL, provider, semantic accuracy or video quality verification','total':len(results),'passed':sum(r['passed'] for r in results),'failed':sum(not r['passed'] for r in results),'results':results}
(ROOT/'tests/check_results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='results'},ensure_ascii=False))
sys.exit(1 if report['failed'] else 0)
