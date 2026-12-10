"""Reader-facing explanations from public model answers and actual call metadata."""
from pathlib import Path
import json
import re
from build_t3_delivery_report import read, esc, num


SKILLS={'assemble_banana':'香蕉装入蓝盘','lift_plate':'夹起整盘','carry_to_workstation':'运到工位','place_plate':'桌面放盘并撤爪'}


def public_answer(folder):
    path=folder/'answer.txt'
    if not path.is_file(): return '',None
    text=path.read_text('utf8').strip()
    plain=re.sub(r'^```(?:json)?\s*|\s*```$','',text).strip()
    try: value=json.loads(plain)
    except ValueError: value=plain
    return text,value


def explain(value,data,turn_index):
    """Return stage/input/public output/effect/type; never consume private analysis."""
    history=data.get('dialogue_history') or []
    if isinstance(value,dict) and value.get('status') in ('needs_clarification','ready'):
        turn=history[turn_index] if turn_index<len(history) else {}
        utterance=turn.get('recognized_text') or data.get('actual_asr_text') or '未记录逐字语音'
        status=value['status'];color=value.get('target_color')
        task=data.get('project_task_id')
        if status=='needs_clarification':
            stage='询问杯子颜色' if task=='T1' else '询问荧光笔颜色' if task=='T2' else '语音澄清'
        elif task=='T2':
            stage='接受改口：黄色改为粉色' if str(color).lower() in ('pink','粉色','粉') else '确认黄色荧光笔'
        else:
            stage='确认蓝色杯子取送请求' if task in ('T1','T4','T5') else '确认取送目标'
        inp='实际语音转写“'+str(utterance)+'”、当时真实图像及已有对话。'
        fields=[f'status={status}']
        for key in ('target_kind','target_type','target_object','target_color','destination','revision','should_execute'):
            if key in value: fields.append(key+'='+str(value[key]))
        if value.get('assistant_message'): fields.append('公开回复“'+str(value['assistant_message'])+'”')
        effect=('先提问并阻止取物，等待补充颜色。' if status=='needs_clarification' else
                '更新待执行目标'+('为“'+str(color)+'”' if color else '')+'，供后续几何动作技能执行；这一步不直接驱动关节。')
        return stage,inp,'；'.join(fields),effect,'hri',turn_index+1
    if isinstance(value,dict) and 'remembered_color' in value:
        probe=data.get('ownership_memory_probe') or data.get('memory_probe') or {}
        question=probe.get('actual_asr','未记录逐字问题')
        output='remembered_color='+str(value.get('remembered_color'))+'；should_execute='+str(value.get('should_execute'))
        if value.get('answer'): output+='；公开回答“'+str(value['answer'])+'”'
        return '杯子归属记忆追问','实际语音转写“'+str(question)+'”和同次对话历史。',output,'核对“我的杯子”对应的颜色，不新增取物动作。','hri',turn_index
    if isinstance(value,list) and value and all(isinstance(x,str) for x in value):
        plan=' → '.join(SKILLS.get(x,x) for x in value)
        utterance=data.get('actual_asr_text','未记录逐字语音')
        return '开局视觉规划','初始真实图像、实际语音转写“'+str(utterance)+'”及物理初态。','四项技能计划：'+plan+'。','确定技能执行顺序；中间抓取、放盘和导航由已标定技能完成，没有为每个运动步新增模型请求。','plan',turn_index
    if isinstance(value,dict) and value.get('action') in ('wait','resume','report_error'):
        action=value['action'];handling=data.get('obstacle_handling') or {}
        output='action='+action+'；claim_completed='+str(value.get('claim_completed'))
        if value.get('assistant_message'): output+='；公开回复“'+str(value['assistant_message'])+'”'
        if action=='wait':
            return '白板阻断后的求助','当前真实房间/腕部图像、待执行取杯请求及规划器反馈blocked=true。',output,'停下等待协助，不把受阻状态报告成任务完成。','feedback',turn_index
        text=handling.get('clearance_asr','未记录逐字清障语音')
        stage='白板仍移动、通路可行后决定恢复' if data.get('whiteboard_motion') else '清障后重新决定恢复'
        return stage,'重新检查到的实际可行通路、当前图像及实际语音转写“'+str(text)+'”。',output,'根据实际重查结果决定继续取送；人的一句话不替代通路检查。','feedback',turn_index
    text=str(value)
    if text.strip() in ('report_completion','report_failure'):
        return '工位交付后的末态确认','新采集的最终真实图像及物理评分结果。',text.strip(),'确认当前运行是否可以报告完成；物理交付仍由真实放盘/放物、松爪和稳定记录核对。','completion',turn_index
    short=json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else text
    return '公开模型返回','该请求保存的实际输入图像和状态，详见原始调用记录。',short[:500],'按实际公开返回继续执行；不根据未保存的内部推理补写解释。','other',turn_index


def calls(builder,run,data):
    events=[row for row in builder.events(run) if row.get('kind',row.get('event'))=='codex_model_response']
    rows=[];seen=set();turn_index=0
    for index,event in enumerate(events,1):
        identity=(event.get('call_id',index),event.get('answer_file'))
        if identity in seen: continue
        seen.add(identity)
        call_id=event.get('call_id',index)
        folder=run/'model_control'/'codex_calls'/f'{int(call_id):03d}'
        text,value=public_answer(folder)
        stage,inp,out,effect,kind,turn_index=explain(value,data,turn_index)
        rows.append({'run':run,'call_id':call_id,'event':event,'folder':folder,'stage':stage,'input':inp,'output':out if text else '未保存公开返回，不能补写。','effect':effect,'kind':kind})
    return rows


def allowed(builder,path):
    path=path.resolve(strict=True)
    return path.is_relative_to(builder.batch) or (builder.previous_batch is not None and path.is_relative_to(builder.previous_batch))


def historical_calls(builder,run,seen=None):
    seen=set() if seen is None else seen
    run=run.resolve(strict=True)
    if run in seen: return []
    if not allowed(builder,run): raise ValueError('Historical model source outside selected evidence roots')
    seen.add(run);data=read(run/'result.json');rows=[]
    if data.get('reused_hri_from'):
        prior=Path(data['reused_hri_from'])
        prior=prior.parent if prior.name=='result.json' else prior
        rows.extend(historical_calls(builder,prior,seen))
    rows.extend(calls(builder,run,data))
    return rows


def item(builder,row,label,historical=False):
    event=row['event'];links=[]
    for path in sorted(row['folder'].glob('image_*.png')):
        links.append(builder.link(path,'实际输入图像'+path.stem.split('_')[-1]))
    if (row['folder']/'answer.txt').is_file(): links.append(builder.link(row['folder']/'answer.txt','公开原始返回'))
    reuse=('历史交互可复用；不计本修订新增请求。' if row['kind']=='hri' else
           '只对应历史场景的旧反馈或旧末态，未复用为本版新决策或新完成判断。') if historical else row['effect']
    duration=event.get('elapsed_s')
    timing='；实际请求耗时'+num(duration,'秒') if isinstance(duration,(int,float)) else ''
    return f'<li><b>{esc(label)}：{esc(row["stage"])}</b>{esc(timing)}<p><b>输入：</b>{esc(row["input"])}</p><p><b>公开输出：</b>{esc(row["output"])}</p><p><b>作用：</b>{esc(reuse)}</p><p class="muted">{esc(row["run"].name)} / call {esc(row["call_id"])}'+(' · '+' · '.join(links) if links else '')+'</p></li>'


def describe_model_calls(builder,task,run,data,inherited_source):
    actual=calls(builder,run,data)
    frozen=(run/'frozen_import_manifest.json').is_file()
    heading=('冻结原记录的模型调用' if frozen else '本修订新增模型调用' if builder.revision=='handles' else '本记录的模型调用')
    html='<details class="model-calls"'+(' open' if task=='T3' else '')+'><summary>'+heading+'：逐次输入、公开输出与作用</summary>'
    if actual:
        html+='<ol>'+''.join(item(builder,row,'调用'+str(i)) for i,row in enumerate(actual,1))+'</ol>'
    else:
        html+='<p>没有保存可供逐次核对的模型返回，不能根据调用数编写对话。</p>'
    if inherited_source is not None:
        prior=historical_calls(builder,inherited_source)
        reused=[row for row in prior if row['kind']=='hri']
        not_reused=[row for row in prior if row['kind']!='hri']
        if reused:
            html+='<details><summary>复用的历史交互：与上面的新增调用分开</summary><ol>'+''.join(item(builder,row,'历史调用'+str(i),True) for i,row in enumerate(reused,1))+'</ol></details>'
        if not_reused:
            html+='<details><summary>历史来源中未复用的旧反馈与旧末态确认</summary><ol>'+''.join(item(builder,row,'旧调用'+str(i),True) for i,row in enumerate(not_reused,1))+'</ol></details>'
    return html+'</details>'
