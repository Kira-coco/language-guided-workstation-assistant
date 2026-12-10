"""Independent privileged physics evaluation, never used as a model prompt."""
import numpy as np
from pxr import UsdGeom
from scipy.spatial.transform import Rotation
from isaacsim.core.prims import SingleRigidPrim

class CupDeliveryEvaluator:
    def __init__(self,runtime,bridge,object_name='MugBlue'):
        self.rt=runtime;self.bridge=bridge;self.name=object_name
        path='/World/Props/'+object_name
        self.object=SingleRigidPrim(path,name='evaluation_'+object_name);self.object.initialize()
        self.initial=self.object.get_world_pose()[0].copy();self.initial_base=runtime.base.get_world_pose()[0].copy()
        bound=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render]).ComputeUntransformedBound(runtime.stage.GetPrimAtPath(path)).ComputeAlignedRange()
        lo=np.array(bound.GetMin());hi=np.array(bound.GetMax())
        self.corners=np.array([[x,y,z] for x in [lo[0],hi[0]] for y in [lo[1],hi[1]] for z in [lo[2],hi[2]]])
        self.samples=[];self.held=0;self.max_held=0;self.max_lift=0.

    def sample(self):
        p,q=self.object.get_world_pose();rot=Rotation.from_quat(q[[1,2,3,0]])
        points=rot.apply(self.corners)+p;lo=points.min(axis=0);hi=points.max(axis=0)
        state=self.bridge.get_robot_state();tcp,_=self.rt.solver.compute_end_effector_pose()
        lift=float(p[2]-self.initial[2]);self.max_lift=max(self.max_lift,lift)
        held=.005<state.gripper_width<.075 and lift>.04 and np.linalg.norm((lo+hi)/2-tcp)<.12
        self.held=self.held+1 if held else 0;self.max_held=max(self.max_held,self.held)
        inside=lo[0]>=-1.51 and hi[0]<=-1.19 and lo[1]>=1.20 and hi[1]<=1.52
        supported=.744<=lo[2]<=.775
        base_drift=float(np.linalg.norm(self.rt.base.get_world_pose()[0]-self.initial_base))
        row={'tick':self.bridge.physics_steps,'object_origin':p.tolist(),'object_quaternion_wxyz':q.tolist(),'bbox_min':lo.tolist(),'bbox_max':hi.tolist(),'inside_original_D':bool(inside),'supported':bool(supported),'open':state.gripper_width>=.075,'withdrawn':float(tcp[2]-hi[2])>=.06,'base_displacement_m':base_drift}
        self.samples.append(row);return row

    def result(self):
        tail=self.samples[-21:]
        stable=len(tail)==21 and tail[-1]['tick']-tail[0]['tick']>=120 and all(x['inside_original_D'] and x['supported'] and x['open'] and x['withdrawn'] for x in tail)
        if stable:
            points=np.array([x['object_origin'] for x in tail]);stable=bool(np.max(np.linalg.norm(points-points[-1],axis=1))<=.005)
            q0=np.array(tail[-1]['object_quaternion_wxyz']);dots=np.array([abs(np.dot(q0,x['object_quaternion_wxyz'])) for x in tail])
            stable=stable and bool(np.max(2*np.arccos(np.clip(dots,0,1)))<=.05)
        held=self.max_held>=6 # samples span at least 0.5 seconds
        fixed=bool(self.samples) and max(x['base_displacement_m'] for x in self.samples)<.005
        return {'evaluation_type':'fixed-base cup grasp, original D delivery and retreat','expected_object':self.name,'max_lift_m':self.max_lift,'verified_held_lift':held,'stable_released_in_original_D_for_two_sim_seconds':stable,'base_remained_fixed_within_5mm':fixed,'success':bool(held and stable and fixed),'sample_count':len(self.samples),'last_state':self.samples[-1] if self.samples else None,'criteria':{'stable_sim_s':2.,'max_position_change_m':.005,'max_orientation_change_rad':.05,'min_lift_m':.04,'required_full_object_inside_D':True}}
