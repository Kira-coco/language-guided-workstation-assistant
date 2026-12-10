"""Native collision-level evidence distinguishing mug handle from cup body."""
from contact_diagnostics import ContactRecorder,_path,_FINGERS
import numpy as np
class HandleContactRecorder(ContactRecorder):
 def __init__(self,stage,step_getter):super().__init__(stage,step_getter,max_records=100000,max_points=500000)
 def _on_contact(self,headers,data):
  selected=[]
  for h in headers:
   a,b=_path(h.actor0),_path(h.actor1)
   if (a.startswith('/World/OfficialRobot/') and b=='/World/Props/MugBlue') or (b.startswith('/World/OfficialRobot/') and a=='/World/Props/MugBlue'):selected.append(h)
  super()._on_contact(selected,data)
 def evidence(self,states,initial_z):
  held={x['tick'] for x in states if x['object']['origin'][2]-initial_z>.04 and x.get('holding')}
  transport={x['tick'] for x in states if x['phase']=='loaded_room_transport'}
  contacts={};body=[];handle_prims=set()
  for r in self.records:
   points=[p for p in r['points'] if np.linalg.norm(p['impulse'])>1e-10]
   if not points:continue
   finger=r['actor0'] if r['actor0'].startswith('/World/OfficialRobot/') else r['actor1'];other=r['collider1'] if r['actor0'].startswith('/World/OfficialRobot/') else r['collider0']
   if '/MugBlueHandle' in other:contacts.setdefault(r['step'],set()).add(finger);handle_prims.add(other)
   elif r['step'] in held:body.append({'tick':r['step'],'finger':finger,'collider':other,'point_count':len(points)})
  both={t for t,f in contacts.items() if all(p in f for p in _FINGERS)};ordered=sorted(held&both);longest=run=0;prior=None
  for t in ordered:run=run+1 if prior is not None and t==prior+1 else 1;longest=max(longest,run);prior=t
  coverage=len(transport&both)/len(transport) if transport else None
  return {'target':'original MugBlueHandle0..11 collision spheres; unchanged body collisions','actual_handle_colliders':sorted(handle_prims),'held_ticks':len(held),'both_fingers_handle_held_ticks':len(held&both),'longest_both_handle_hold_sim_s':longest/60,'transport_ticks':len(transport),'transport_both_handle_contact_fraction':coverage,'cup_body_contact_while_held':body,'callback_count':self.callback_count,'overflow':self.overflow,'errors':self.errors,'passed':bool(longest>=18 and (coverage is None or coverage>=.95) and not body and not self.overflow and not self.errors)}
