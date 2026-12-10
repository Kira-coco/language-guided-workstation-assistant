"""Read-only derived summary of native-base engineering trials."""
from pathlib import Path
import json,sys
import numpy as np
batch=Path(sys.argv[1]).resolve();rows=[]
for p in sorted(batch.glob('*/result.json')):
 try:d=json.loads(p.read_text('utf8'))
 except (OSError,json.JSONDecodeError):continue
 trajectory=d.get('navigation_trajectory',[]);start=d.get('navigation_metric_start_tick',8)
 selected=[x for x in trajectory if x['tick']>=start]
 metric={}
 if len(selected)>2:
  xy=np.asarray([x['xy'] for x in selected]);ticks=np.asarray([x['tick'] for x in selected]);dt=np.diff(ticks)/60
  if np.all(dt>0):
   v=np.diff(xy,axis=0)/dt[:,None];acc=np.diff(v,axis=0)/((dt[1:]+dt[:-1])/2)[:,None]
   distance=float(np.linalg.norm(np.diff(xy,axis=0),axis=1).sum());elapsed=float((ticks[-1]-ticks[0])/60)
   metric={'peak_speed_m_s':float(np.linalg.norm(v,axis=1).max()),'raw_peak_acceleration_m_s2':float(np.linalg.norm(acc,axis=1).max()),'path_m':distance,'motion_and_dock_sim_s':elapsed,'average_speed_m_s':distance/elapsed,'motion_window_start_tick':int(ticks[0]),'motion_window_end_tick':int(ticks[-1]),'maximum_arm_joint_deviation_rad':max(x.get('arm_joint_deviation_rad',0) for x in selected),'max_tracking_error_m':max((x.get('tracking_error_m') or 0 for x in selected))}
   if len(v)>6:
    smooth=np.column_stack([np.convolve(v[:,i],np.ones(6)/6,mode='valid') for i in range(2)]);sa=np.diff(smooth,axis=0)*60
    metric['auxiliary_0_1s_smoothed_peak_acceleration_m_s2']=float(np.linalg.norm(sa,axis=1).max())
 res=[d.get('resources_before',{}),d.get('resources_after',{})]
 try:res+=json.loads((p.parent/'resource_samples.json').read_text('utf8'))
 except (OSError,json.JSONDecodeError):pass
 resources={'min_sampled_disk_free_bytes':{key:min(x['disk_free_bytes'][key] for x in res if key in x.get('disk_free_bytes',{})) for key in ['C','D']},'min_sampled_commit_headroom_bytes':min((x['commit_headroom_bytes'] for x in res if 'commit_headroom_bytes' in x),default=None)}
 prep=d.get('pre_navigation_physics',{});prep_valid=(d['mode']=='empty' or (prep.get('verified_held_lift') is True and (d['mode']!='plate' or (prep.get('banana_inside_during_plate_transport') is True and prep.get('relation_observations_valid') is True))))
 failure_stage=None if d['success'] else ('preparation_invalid_before_navigation' if not prep_valid else 'navigation_or_final_payload_check')
 rows.append({'run_dir':str(p.parent),'mode':d['mode'],'layout':d['layout'],'reverse':d.get('reverse',False),'profile':d['profile'],'set_speed_m_s':d['requested_speed_m_s'],'set_acceleration_m_s2':d['requested_acceleration_m_s2'],'success':d['success'],'status':d['status'],'error':d.get('error'),'failure_stage':failure_stage,'preparation_valid':prep_valid,'navigation_completed':d.get('navigation_completed',False),'navigation_wall_s':d.get('navigation_wall_s'),'wall_s_including_init':d.get('wall_s_including_init'),'final_stability_wait_sim_s':d.get('final_stability_wait_sim_s'),'route_dock_and_stability_sim_s':d.get('route_dock_and_stability_sim_s'),'final_stability_window_ticks':d.get('final_stability_window_ticks'),'measured':metric,'route_execution':{k:v for k,v in (d.get('route_execution',{}) if isinstance(d.get('route_execution'),dict) else {}).items() if k not in ['dense_path_xy','speed_profile_m_s']},'final_docking':d.get('final_docking'),'final_2s_stability':d.get('final_2s_stability'),'dedicated_contact_complete':d.get('dedicated_contact_complete'),'held_every_tick_max_radius_m':d.get('held_every_tick_max_radius_m'),'resources':resources,'video_raw':str(p.parent/'simulation_raw.mp4'),'video_h264':str(p.parent/'simulation.mp4') if (p.parent/'simulation.mp4').exists() else None,'source_hashes':d.get('source_hashes')})
result={'scope':'Full-room navigation component tests, no LLM, actual native planar joint dynamics; not wheel/traction model and not full pick-deliver-release tasks','human_reference_m_s':{'usual_adult_outdoor':1.31,'fast_adult_outdoor':1.72},'prototype_hardware_speed_spec_m_s':1.1,'search_scope':'speed commands up to 2.0m/s and target acceleration up to 3.0m/s²; requests above prototype specification are idealized simulation extensions, not real-hardware recommendations','measurement_scope':'60Hz actual base position differences; average excludes initial map-building ticks and includes route end-stop and final docking; raw acceleration retained alongside auxiliary 0.1s smoothing','records':rows}
for mode in ['empty','cup','plate']:
 good=[x for x in rows if x['mode']==mode and x['success'] and x['navigation_completed']]
 result.setdefault('fastest_passed',{})[mode]=max(good,key=lambda x:x['measured'].get('peak_speed_m_s',0)) if good else None
 if good:
  max_set=max(x['set_speed_m_s'] for x in good)
  result.setdefault('highest_command_confirmation_count',{})[mode]=sum(x['set_speed_m_s']==max_set for x in good)
(batch/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
print(json.dumps({'trials':len(rows),'passed':sum(x['success'] for x in rows),'fastest':{k:None if v is None else {'set_speed':v['set_speed_m_s'],'actual_peak':v['measured']['peak_speed_m_s'],'sim_s':v['measured']['motion_and_dock_sim_s']} for k,v in result['fastest_passed'].items()}},ensure_ascii=False))
