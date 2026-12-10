"""Evaluation-only privileged simulator data. Never supply this to the VLM."""
import numpy as np
from pxr import UsdGeom
from isaacsim.core.prims import SingleXFormPrim

class BananaPlateEvaluator:
    def __init__(self,runtime,bridge):
        self.rt=runtime;self.bridge=bridge
        self.banana=SingleXFormPrim('/World/Props/Banana');self.plate=SingleXFormPrim('/World/Props/PlateBlue')
        self.initial_banana=self.banana.get_world_pose()[0].copy()
        self.cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render])
        self.held_samples=0;self.max_held_samples=0;self.max_lift=0.;self.samples=[]

    def _geometry(self):
        self.cache.Clear()
        bbox=self.cache.ComputeWorldBound(self.rt.stage.GetPrimAtPath('/World/Props/Banana')).ComputeAlignedRange()
        lo=np.array(bbox.GetMin());hi=np.array(bbox.GetMax());pp,_=self.plate.get_world_pose()
        corners=np.array([[x,y] for x in [lo[0],hi[0]] for y in [lo[1],hi[1]]])
        radial=float(np.max(np.linalg.norm(corners-pp[:2],axis=1)))
        return lo,hi,pp,radial

    def sample(self):
        p,_=self.banana.get_world_pose();lo,hi,pp,radial=self._geometry()
        state=self.bridge.get_robot_state();tcp,_=self.rt.solver.compute_end_effector_pose()
        lift=float(p[2]-self.initial_banana[2]);self.max_lift=max(lift,self.max_lift)
        holding=.003<state.gripper_width<.075 and np.linalg.norm((lo+hi)/2-tcp)<.09 and lift>.04
        self.held_samples=self.held_samples+1 if holding else 0
        self.max_held_samples=max(self.max_held_samples,self.held_samples)
        in_plate=radial<=.12 and float(pp[2])-.009<=float(lo[2])<=float(pp[2])+.035
        record={'simulation_step':self.bridge.physics_steps,'banana_origin':p.tolist(),'inside_plate_and_supported':bool(in_plate),'open':state.gripper_width>=.075,'withdrawn':float(tcp[2]-hi[2])>=.06,'radial_m':radial}
        self.samples.append(record)
        return record

    def result(self):
        tail=self.samples[-20:] # sampled every 6 physics ticks: two simulated seconds
        stable=len(tail)==20 and all(x['inside_plate_and_supported'] and x['open'] and x['withdrawn'] for x in tail)
        if stable:
            poses=np.array([x['banana_origin'] for x in tail]);stable=bool(np.max(np.linalg.norm(poses-poses[-1],axis=1))<=.005)
        lifted=self.max_held_samples>=5
        return {'max_rigid_origin_lift_m':self.max_lift,'verified_held_lift_for_at_least_half_second':lifted,'stable_in_plate_open_and_withdrawn_for_two_seconds':stable,'success':bool(lifted and stable),'sample_count':len(self.samples),'last_state':self.samples[-1] if self.samples else None,'criteria':{'min_held_lift_m':.04,'min_held_duration_sim_s':.5,'stability_sim_s':2.,'max_stability_displacement_m':.005,'plate_outer_support_radius_m':.12}}
