"""Zero-model speed comparison, with unchanged loaded-plate component criteria."""
import json,time,sys,re,hashlib,os
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation
from process_deadline import run_owned

ROOT=Path(__file__).resolve().parent
SIMPY=r'D:\Robotics_CA3_IsaacSim\venv\Scripts\python.exe'
if '--continue-out' in sys.argv:
    OUT=Path(sys.argv[sys.argv.index('--continue-out')+1]).resolve()
    if OUT.parent!=ROOT or not OUT.name.startswith('speed_sweep_'):raise ValueError('Invalid existing speed sweep output')
    records=json.loads((OUT/'results.json').read_text('utf8'))['records']
else:
    OUT=ROOT/('speed_sweep_'+str(time.time_ns()));OUT.mkdir()
    records=[]

def assess(folder):
    result=json.loads((folder/'result.json').read_text('utf8'))
    physics=json.loads((folder/'physics_every_tick.json').read_text('utf8')) if (folder/'physics_every_tick.json').exists() else []
    support=json.loads((folder/'support_samples.json').read_text('utf8')) if (folder/'support_samples.json').exists() else []
    monitor=json.loads((folder/'plate_base_contact_monitor.json').read_text('utf8')) if (folder/'plate_base_contact_monitor.json').exists() else {}
    evaluation=result.get('physics_evaluation',{})
    dt=1/60
    velocities=[float(np.linalg.norm(np.asarray(b['tcp_world_m'])-np.asarray(a['tcp_world_m']))/dt) for a,b in zip(physics,physics[1:]) if b['tick']==a['tick']+1]
    arm_vel=[]
    pose_steps=[x for x in result['steps'] if x['kind']=='pose']
    for a,b in zip(physics,physics[1:]):
        if b['tick']==a['tick']+1 and any(s['start_tick']<a['tick']<b['tick']<=s['end_tick'] for s in pose_steps):
            arm_vel.append(float(np.linalg.norm(np.asarray(b['tcp_world_m'])-np.asarray(a['tcp_world_m']))/dt))
    loaded=[x for x in physics if x['PlateBlue']['lift_m']>.04]
    radial=max((x['exact_collision_projection']['max_radial_m'] for x in loaded),default=None)
    final=[x for x in support if support[-1]['tick']-x['tick']<=120] if support else []
    final_valid=bool(final) and all(x.get('banana_relation_observation_valid') and x.get('banana_inside_supported') for x in final)
    stable={}
    for object_name in ['PlateBlue','Banana']:
        rows=[x for x in physics if physics[-1]['tick']-x['tick']<=120] if physics else []
        if rows:
            initial=np.asarray(rows[0][object_name]['origin']);q0=Rotation.from_quat(np.asarray(rows[0][object_name]['quaternion_wxyz'])[[1,2,3,0]])
            stable[object_name]={'max_position_change_m':max(float(np.linalg.norm(np.asarray(x[object_name]['origin'])-initial)) for x in rows),'max_orientation_change_rad':max(float((q0.inv()*Rotation.from_quat(np.asarray(x[object_name]['quaternion_wxyz'])[[1,2,3,0]])).magnitude()) for x in rows)}
    stable_ok=len(stable)==2 and all(v['max_position_change_m']<=.005 and v['max_orientation_change_rad']<=.05 for v in stable.values())
    base=result.get('short_base_move',{})
    coverage=bool(monitor) and not monitor.get('overflow',True) and not monitor.get('errors') and len(monitor.get('steps',[]))==len(physics)
    passed=(result.get('status')=='probe_completed' and all(x['status']=='completed' for x in result['steps']) and evaluation.get('verified_held_lift') is True and evaluation.get('banana_inside_during_plate_transport') is True and evaluation.get('relation_observations_valid') is True and radial is not None and radial<=.106 and final_valid and stable_ok and coverage and base.get('error_m',1)<=.02)
    return {'run_dir':str(folder),'set_speed_m_s':result.get('requested_cartesian_speed_m_s'),'component_passed':bool(passed),'status':result.get('status'),'error':result.get('error'),'wall_clock_s_including_init':result['elapsed_s'],'sim_s_recorded':len(physics)*dt,'pose_motion_and_settling_sim_s':sum(x.get('simulation_s',0) for x in pose_steps),'actual_tcp_max_speed_all_phases_m_s':max(velocities,default=None),'actual_tcp_max_speed_arm_pose_phases_m_s':max(arm_vel,default=None),'loaded_max_radial_m':radial,'final_relation_valid':final_valid,'final_2s_stability':stable,'dedicated_monitor_complete':coverage,'max_lift_m':result.get('max_lift_m'),'base_move':base,'physical_full_delivery_success':evaluation.get('success'),'steps':result['steps']}

def trial(speed):
    logpath=OUT/('v'+str(speed).replace('.','_')+'.log')
    cmd=[SIMPY,'-X','utf8',str(ROOT/'plate_contact_engineering.py'),'--rim-y','1.482','--approach-z','.86','--grasp-z','.778','--stiffness','4000','--filter-fixed-mount','--center-loaded','--loaded-x-offset','-.080','--exact-relation','--smooth','--short-base-check','--arm-speed',str(speed),'--angular-speed','.1']
    print('START',speed,flush=True)
    env=os.environ.copy();env.update(OMNI_KIT_ACCEPT_EULA='YES',PYTHONUTF8='1')
    with logpath.open('w',encoding='utf8') as log:watch=run_owned(cmd,time.monotonic()+300,stdout=log,stderr=log,env=env)
    text=logpath.read_text('utf8',errors='replace')
    matches=re.findall(r'PLATE_CONTACT_ENGINEERING (.+?) (?:probe_completed|error|timeout)',text)
    if not matches:
        item={'set_speed_m_s':speed,'component_passed':False,'watchdog':watch,'error':'No component result marker','log':str(logpath)}
    else:
        item=assess(Path(matches[-1]));item.update(watchdog=watch,log=str(logpath))
    records.append(item)
    (OUT/'results.json').write_text(json.dumps({'scope':'Prepared loaded-plate grip/lift/fold and 20cm base component; zero model, not full D delivery','records':records},ensure_ascii=False,indent=2),'utf8')
    print('RESULT',json.dumps(item,ensure_ascii=False),flush=True)
    return item

if '--continue-out' in sys.argv:
    requested=[float(x) for x in sys.argv[sys.argv.index('--speeds')+1:]]
    for speed in requested:
        if any(x['set_speed_m_s']==speed for x in records):raise ValueError('Speed already tested; do not silently repeat')
        trial(speed)
else:
    last=.04
    failed=None
    for speed in [.08,.16,.32,.64]:
        item=trial(speed)
        if not item['component_passed']:
            failed=speed;break
        last=speed
    if failed is not None and last>.04:
        trial(round((last+failed)/2,4))
print('SPEED_SWEEP',OUT,flush=True)
