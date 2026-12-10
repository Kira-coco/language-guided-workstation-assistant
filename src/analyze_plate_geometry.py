"""Separate geometry/contact analysis of an existing zero-model engineering trace.

Never rewrites recorded results or upgrades a formal task outcome.
"""
import argparse,json,hashlib
from pathlib import Path
import numpy as np
parser=argparse.ArgumentParser();parser.add_argument('run_dir');args=parser.parse_args()
root=Path(__file__).resolve().parent;run=Path(args.run_dir).resolve()
app=None
try:
    from banana_plate_geometry import BananaCollisionGeometry,_pose,_project
    scene=root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda'
    cached=run/'exact_collision_spheres_initial.json'
    if cached.exists():spheres=json.loads(cached.read_text('utf8'))
    else:
        from isaacsim import SimulationApp
        app=SimulationApp({'headless':True,'renderer':'RayTracedLighting'})
        from pxr import Usd,UsdGeom
        stage=Usd.Stage.Open(str(scene));matrix=UsdGeom.Xformable(stage.GetPrimAtPath('/World/Props/Banana')).ComputeLocalToWorldTransform(0)
        position=np.array(matrix.ExtractTranslation());q=matrix.RemoveScaleShear().ExtractRotationQuat();quat=np.array([q.GetReal(),*q.GetImaginary()])
        spheres=BananaCollisionGeometry(stage,position,quat).spheres
    source=run/'physics_every_tick.json';trace=json.loads(source.read_text('utf8'));contact_source=run/'contacts.json';contacts=json.loads(contact_source.read_text('utf8'))
    initial=json.loads((run/'result.json').read_text('utf8'))['initial_origins']['PlateBlue']
    by_step={}
    for header in contacts['records']:by_step.setdefault(header['step'],[]).append(header)
    analyzed=[]
    for sample in trace:
        b,p=sample['Banana'],sample['PlateBlue'];bp=(b['origin'],b['quaternion_wxyz']);pp=(p['origin'],p['quaternion_wxyz'])
        projection=_project(spheres,bp,pp);plate_up=_pose(pp)[1][:,2]
        support=[]
        for header in by_step.get(sample['tick'],[]):
            names=[header['collider0'],header['collider1']]
            if '/World/Props/PlateBlue/PlateBlueBase' not in names or not any(name.startswith('/World/Props/Banana/') for name in names):continue
            for point in header['points']:
                alignment=abs(float(np.dot(point['normal'],plate_up)));normal_impulse=abs(float(np.dot(point['normal'],point['impulse'])))
                if alignment>.7 and normal_impulse>1e-8:support.append(point)
        analyzed.append({'tick':sample['tick'],'plate_lift_m':float(p['origin'][2]-initial[2]),'max_collision_radial_m':projection['max_radial_m'],'collision_bottom_plate_frame_m':projection['bottom_m'],'collision_top_plate_frame_m':projection['top_m'],'inside_unchanged_inner_radius':projection['max_radial_m']<=.106,'actual_base_support_contact':bool(support),'min_support_separation_m':min((x['separation'] for x in support),default=None),'contact_record_present':sample['tick'] in by_step})
    lifted=[x for x in analyzed if x['plate_lift_m']>.005]
    quality={k:contacts[k] for k in ['callback_count','point_count','overflow','errors']}
    # The impulse sign convention has not been calibrated. The flags above
    # establish plate-base contact, not a directly measured upward force.
    for row in analyzed:row['actual_plate_base_contact_with_normal_impulse']=row.pop('actual_base_support_contact')
    tail=analyzed[-121:];trace_tail=trace[-121:]
    stability={}
    for name in ['PlateBlue','Banana']:
        positions=np.array([x[name]['origin'] for x in trace_tail]);qs=np.array([x[name]['quaternion_wxyz'] for x in trace_tail]);qs=qs/np.linalg.norm(qs,axis=1)[:,None]
        stability[name]={'max_displacement_from_end_m':float(np.linalg.norm(positions-positions[-1],axis=1).max()),'max_angle_from_end_rad':float((2*np.arccos(np.clip(np.abs(qs@qs[-1]),0,1))).max())}
    summary={'analysis_type':'v2 exact native collision-sphere projection and actual contact diagnostics; not a new task score','contact_scope':'base contact with nonzero normal impulse magnitude; force direction sign not calibrated','trace_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'contact_sha256':hashlib.sha256(contact_source.read_bytes()).hexdigest(),'native_scene_sha256':hashlib.sha256(scene.read_bytes()).hexdigest(),'sphere_count':len(spheres),'inner_radius_m':.106,'lifted_sample_count':len(lifted),'contact_quality':quality,'all_lifted_samples_inside_inner_radius':bool(lifted) and all(x['inside_unchanged_inner_radius'] for x in lifted),'all_lifted_samples_have_base_contact':bool(lifted) and all(x['actual_plate_base_contact_with_normal_impulse'] for x in lifted),'all_lifted_samples_have_contact_records':bool(lifted) and all(x['contact_record_present'] for x in lifted),'maximum_real_radial_during_lift_m':max((x['max_collision_radial_m'] for x in lifted),default=None),'minimum_real_bottom_during_lift_m':min((x['collision_bottom_plate_frame_m'] for x in lifted),default=None),'minimum_contact_separation_during_lift_m':min((x['min_support_separation_m'] for x in lifted if x['min_support_separation_m'] is not None),default=None),'tail_sim_s':(tail[-1]['tick']-tail[0]['tick'])/60,'tail_all_inside':all(x['inside_unchanged_inner_radius'] for x in tail),'tail_all_base_contact':all(x['actual_plate_base_contact_with_normal_impulse'] for x in tail),'tail_stability':stability}
    (run/'exact_collision_geometry_v2.json').write_text(json.dumps({'spheres':spheres,'summary':summary},ensure_ascii=False,indent=2),'utf8')
    (run/'exact_relation_every_tick_v2.json').write_text(json.dumps(analyzed,ensure_ascii=False,indent=2),'utf8')
    print('EXACT_GEOMETRY_DIAGNOSTIC',json.dumps(summary,ensure_ascii=False),flush=True)
finally:
    if app is not None:app.close()
