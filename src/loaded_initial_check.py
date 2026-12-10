"""Validate a prepared loaded initial fixture, without model or robot commands."""
import json,sys,time,traceback
from pathlib import Path
root=Path(__file__).resolve().parent;out=root/('loaded_initial_check_'+str(time.time_ns()));out.mkdir()
sys.path.insert(0,str(root/'pydeps'));sys.path.insert(0,str(root/'show_harness_runtime'))
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
result={'evidence_type':'engineering_prepared_loaded_fixture_only','formal_attempt':False,'model_calls':0,'robot_commands':0}
try:
    from scene_runtime import SceneRuntime
    from isaac_scene_bridge import IsaacSceneBridge
    from mobile_object_evaluator import MobileObjectEvaluator
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda',plated_initial=True)
    bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,time.monotonic()+60)
    evaluator=MobileObjectEvaluator(rt,bridge,'PlateBlue',assembly_delivery=True,preplated_initial=True)
    bridge.evaluation_hook=evaluator.sample;evaluator.sample()
    for _ in range(126):bridge._tick(render=True)
    rt.save_views(out,'prepared')
    result['physics_evaluation']=evaluator.result();result['adaptations']=rt.adaptations
    result['initial_relation_passed']=evaluator.initial_relation_valid
    result['remained_inside_during_static_check']=all(x['banana_inside_supported'] for x in evaluator.samples)
    result['scope']='Only prepared initial support; no model assembly, grasp or delivery.'
    (out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False,indent=2),'utf8')
except Exception as exc:result.update(error=str(exc),traceback=traceback.format_exc())
finally:
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');print('LOADED_FIXTURE_RESULT',str(out),json.dumps(result,ensure_ascii=False),flush=True);app.close()
