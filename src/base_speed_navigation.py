"""Optional collision-checked whole-route timing for speed engineering only."""
import math,time
import numpy as np
from planar_navigation import PlanarNavigator
from isaacsim.core.utils.types import ArticulationAction

class HumanPaceNavigator(PlanarNavigator):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.current_target_velocity_xy=None
    def _step(self):
        super()._step()
        if self.trajectory:
            row=self.trajectory[-1]
            row['target_velocity_xy']=None if self.current_target_velocity_xy is None else self.current_target_velocity_xy.tolist()
            row['tracking_error_m']=None if self.current_target_xy is None else float(np.linalg.norm(np.asarray(row['xy'])-self.current_target_xy))
    def follow_continuous(self,route,speed=.8,acceleration=1.,corner_distance=.22):
        points=[np.asarray(p,dtype=float) for p in route]
        points[0]=self.xy().copy()
        if speed<=0 or acceleration<=0:raise ValueError('Positive speed and acceleration required')
        def dense_line(a,b):
            return list(np.linspace(a,b,max(2,int(np.ceil(np.linalg.norm(b-a)/.004))+1))[1:])
        dense=[points[0]];stop_indices=[0];corners=[]
        for i in range(1,len(points)-1):
            a,b,c=points[i-1],points[i],points[i+1]
            left,right=np.linalg.norm(b-a),np.linalg.norm(c-b)
            if min(left,right)<1e-8:continue
            d=min(corner_distance,left/3,right/3);accepted=None
            for _ in range(6):
                entry=b+(a-b)*(d/left);exit=b+(c-b)*(d/right)
                n=max(12,int(np.ceil(2*d/.004)));u=np.linspace(0,1,n+1)
                curve=(1-u[:,None])**2*entry+2*(1-u[:,None])*u[:,None]*b+u[:,None]**2*exit
                candidate=[dense[-1]]+dense_line(dense[-1],entry)+list(curve[1:])
                if all(self.line_free(x,y) for x,y in zip(candidate,candidate[1:])):
                    accepted=candidate[1:];break
                d*=.5
            if accepted:
                dense.extend(accepted);corners.append({'vertex':b.tolist(),'rounded':True,'cut_distance_m':d})
            else:
                dense.extend(dense_line(dense[-1],b));stop_indices.append(len(dense)-1)
                corners.append({'vertex':b.tolist(),'rounded':False,'reason':'no collision-free fillet'})
        dense.extend(dense_line(dense[-1],points[-1]));stop_indices.append(len(dense)-1)
        path=np.asarray(dense);ds=np.linalg.norm(np.diff(path,axis=0),axis=1)
        keep=np.r_[True,ds>1e-8]
        if not keep.all():
            # Safe corners can coincide only for collinear/short segments.
            old_stop={tuple(path[i]) for i in stop_indices};path=path[keep]
            stop_indices=[i for i,p in enumerate(path) if tuple(p) in old_stop]
        ds=np.linalg.norm(np.diff(path,axis=0),axis=1);distance=np.r_[0.,np.cumsum(ds)]
        if not len(ds):return {'target':points[-1].tolist(),'actual':self.xy().tolist(),'error_m':0.,'continuous':True}
        tangent=np.diff(path,axis=0)/ds[:,None]
        curvature=np.zeros(len(path))
        curvature[1:-1]=np.linalg.norm(np.diff(tangent,axis=0),axis=1)/np.maximum((ds[:-1]+ds[1:])/2,1e-9)
        # Orthogonal tangential/lateral budgets jointly stay below total target a.
        budget=.7*float(acceleration)
        limits=np.minimum(float(speed),np.sqrt(budget/np.maximum(curvature,1e-12)))
        limits[stop_indices]=0.;v=limits.copy()
        for i in range(1,len(v)):v[i]=min(v[i],math.sqrt(v[i-1]**2+2*budget*ds[i-1]))
        for i in range(len(v)-2,-1,-1):v[i]=min(v[i],math.sqrt(v[i+1]**2+2*budget*ds[i]))
        segment_time=2*ds/np.maximum(v[:-1]+v[1:],1e-10)
        timeline=np.r_[0.,np.cumsum(segment_time)]
        total=float(timeline[-1]);dt=float(self.world.get_physics_dt());n=max(1,int(math.ceil(total/dt)))
        self.checking_collision=True;start_tick=self.ticks;started=time.monotonic()
        for t in np.linspace(0,total,n+1)[1:]:
            idx=min(int(np.searchsorted(timeline,t,side='right')-1),len(ds)-1)
            local=t-timeline[idx];at=(v[idx+1]-v[idx])/segment_time[idx]
            covered=np.clip(v[idx]*local+.5*at*local**2,0,ds[idx]);f=covered/ds[idx]
            point=path[idx]+f*(path[idx+1]-path[idx])
            if not self.point_free(point):self.stop();raise RuntimeError('Continuous target intersects collision envelope')
            q=self.zero_q+np.linalg.solve(self.axes,point-self.zero_xy)
            target_v=tangent[idx]*max(0.,v[idx]+at*local)*(total/(n*dt))
            self.current_target_xy=point.copy();self.current_target_velocity_xy=target_v.copy()
            qv=np.linalg.solve(self.axes,target_v)
            self.robot.apply_action(ArticulationAction(joint_positions=q,joint_velocities=qv,joint_indices=self.indices));self._step()
        target=points[-1];stable=0
        for _ in range(240):
            self._step();error=float(np.linalg.norm(self.xy()-target))
            velocity=float(np.linalg.norm(self.robot.get_joint_velocities()[self.indices]))
            stable=stable+1 if error<.012 and velocity<.025 else 0
            if stable>=12:break
        error=float(np.linalg.norm(self.xy()-target))
        if stable<12:self.stop();raise RuntimeError('Continuous-route endpoint did not settle')
        self.current_target_xy=None;self.current_target_velocity_xy=None;self.checking_collision=False
        return {'continuous':True,'target':target.tolist(),'actual':self.xy().tolist(),'error_m':error,
                'path_m':float(distance[-1]),'planned_time_s':total,'actual_sim_time_s':(self.ticks-start_tick)*dt,
                'wall_s':time.monotonic()-started,'requested_speed_m_s':speed,'requested_acceleration_m_s2':acceleration,
                'planned_peak_speed_m_s':float(v.max()),'corners':corners,'interior_full_stops':len(stop_indices)-2,
                'timing_scope':'whole-route arc-length forward/backward acceleration timing; native position+velocity feedforward; end settles once',
                'dense_path_xy':path.tolist(),'speed_profile_m_s':v.tolist()}
