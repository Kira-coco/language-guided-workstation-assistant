"""Run the two C04 layouts once under one 300-second wall-clock deadline."""
import argparse, json, math, subprocess, sys, time, traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parent
REGISTRY=ROOT/'formal_attempts.json'
HOLDS=ROOT/'task_attempt_holds.json'

def read(path, default):
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else default

def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')

def xy_points(values):
    points=[]
    for value in values or []:
        point=value.get('xy') if isinstance(value,dict) else value
        if isinstance(point,(list,tuple)) and len(point)>=2:
            x,y=point[:2]
            if isinstance(x,(int,float)) and isinstance(y,(int,float)) and math.isfinite(x) and math.isfinite(y):points.append((float(x),float(y)))
    return points

def distance_to_path(point,path):
    def segment(a,b):
        dx,dy=b[0]-a[0],b[1]-a[1];den=dx*dx+dy*dy
        t=max(0,min(1,((point[0]-a[0])*dx+(point[1]-a[1])*dy)/den)) if den else 0
        return math.hypot(point[0]-a[0]-t*dx,point[1]-a[1]-t*dy)
    return min(segment(a,b) for a,b in zip(path,path[1:]))

def path_difference(a,b):
    if len(a)<2 or len(b)<2:return None
    # Bound cost while preserving the full polyline as the comparison target.
    sample=lambda p:p[::max(1,len(p)//300)]+[p[-1]]
    return max(max(distance_to_path(p,b) for p in sample(a)),max(distance_to_path(p,a) for p in sample(b)))

def navigation(out):
    data=read(out/'navigation.json',[])
    if not isinstance(data,list):return None
    for row in data:
        if isinstance(row,dict) and row.get('waypoints'):
            planned=xy_points(row.get('planned_route'));actual=xy_points(row.get('trajectory'))
            if len(planned)>=2 and len(actual)>=2:return planned,actual
    return None

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--sim-python',default=sys.executable);args=parser.parse_args()
    entries=read(REGISTRY,{});holds=read(HOLDS,{})
    if 'C04' in entries or 'C04' in holds:raise RuntimeError('C04 already attempted or held; no automatic repeat')
    start=time.monotonic();deadline=start+300
    out=ROOT/'formal_'/('C04_'+str(time.time_ns()));out.mkdir(parents=True)
    entries['C04']={'run_dir':str(out),'state':'started','start_unix':time.time(),'variant_starts':[]};write(REGISTRY,entries)
    summary={'task_id':'C04','formal_attempt':True,'engineering':False,'status':'running','success':False,'deadline_s':300,'deadline_scope':'包括两个子进程的仿真程序初始化、模型推理、执行和清理。','variants':[],'coverage_note':'每种布局最多执行一次；只有两种布局均完成物理评估且实际路线不同，才判整项通过。'}
    write(out/'result.json',summary)
    timed_out=False
    try:
        for layout in ('L01','L02'):
            remaining=deadline-time.monotonic()
            if remaining<=0:timed_out=True;break
            if remaining<20:
                summary['coverage_note']+=' 剩余时间少于本机已测约18秒的场景启动耗时，未启动下一布局。'
                break
            entries=read(REGISTRY,{});entries['C04']['variant_starts'].append({'layout':layout,'start_unix':time.time()});write(REGISTRY,entries)
            item={'layout':layout,'state':'started','result':f'variants/{layout}/result.json'};summary['variants'].append(item);write(out/'result.json',summary)
            command=[str(args.sim_python),'-X','utf8',str(ROOT/'run_mobile_case.py'),'C04','--paired-parent',str(out),'--layout',layout,'--deadline',str(deadline)]
            with (out/(layout+'_stdout.log')).open('wb') as log:
                # The child uses the original deadline for all model/actions;
                # permit a short log/video flush after it has stopped acting.
                try:proc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=max(.01,deadline-time.monotonic())+5);item['returncode']=proc.returncode
                except subprocess.TimeoutExpired:timed_out=True;item['state']='timeout'
            result_path=out/item['result'];child=read(result_path,{})
            if child:
                item['state']=child.get('status','unknown');item['success']=child.get('success') is True
                item['physical_success']=(child.get('physics_evaluation') or {}).get('success') is True
                item['model_calls']=child.get('model_calls')
                if child.get('status')=='timeout':timed_out=True
            elif not timed_out:item['state']='error';item['error']='子回合未写出完整结果，见运行日志。'
            write(out/'result.json',summary)
            if timed_out:break
        routes=[navigation(out/'variants'/layout) for layout in ('L01','L02')]
        planned=path_difference(routes[0][0],routes[1][0]) if all(routes) else None
        actual=path_difference(routes[0][1],routes[1][1]) if all(routes) else None
        summary['route_comparison']={'planned_max_separation_m':planned,'observed_max_separation_m':actual,'difference_threshold_m':.05,'both_routes_different':planned is not None and actual is not None and planned>.05 and actual>.05}
        summary['success']=len(summary['variants'])==2 and all(x.get('success') and x.get('physical_success') for x in summary['variants']) and summary['route_comparison']['both_routes_different'] and not timed_out
        summary['physics_evaluation']={'evaluation_type':'paired layouts and distinct navigation routes','success':summary['success'],'both_layouts_physical_passed':len(summary['variants'])==2 and all(x.get('physical_success') for x in summary['variants']),'both_routes_different':summary['route_comparison']['both_routes_different']}
        summary['status']='timeout' if timed_out else ('success' if summary['success'] else ('partial' if len(summary['variants'])<2 else 'failed'))
    except Exception as exc:
        summary.update(status='error',success=False,error=str(exc),traceback=traceback.format_exc())
    finally:
        summary['wall_elapsed_s']=time.monotonic()-start
        calls=[x.get('model_calls') for x in summary['variants']]
        if calls and all(isinstance(x,int) for x in calls):summary['model_calls']=sum(calls)
        write(out/'result.json',summary)
        entries=read(REGISTRY,{});entries['C04'].update(state=summary['status'],success=summary['success'],end_unix=time.time());write(REGISTRY,entries)
        if summary['status']=='timeout':
            holds=read(HOLDS,{});holds['C04']={'state':'awaiting_user_review_after_300s_model_trial','run_dir':str(out.relative_to(ROOT)),'reason':'Combined C04 deadline reached; no automatic rerun'};write(HOLDS,holds)
    print('C04_PAIR_RESULT',out,summary['status'],flush=True)

if __name__=='__main__':main()
