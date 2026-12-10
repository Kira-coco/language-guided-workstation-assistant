"""Build the five-task report from one explicitly selected new batch only."""
from __future__ import annotations

import argparse
from collections import Counter
import html
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
TASKS = {
    'T1': ('取送马克杯', '“把我的杯子拿过来，放到我桌边。”',
           '先问蓝杯还是白杯；补充颜色后取送，在本次会话中记住“我的杯子”对应的颜色。'),
    'T2': ('取送荧光笔', '“帮我拿支荧光笔。”→“黄色的，放到我桌边。”→“不，改成粉色的。”',
           '先问颜色，执行前接受改口，最后取送粉色荧光笔。'),
    'T3': ('香蕉装盘后送到工位', '“把香蕉放进蓝色盘子里，一起给我送过来。”',
           '从香蕉与盘子分离开始，先实际装入蓝盘并释放、撤爪，再夹整盘送到工位、放稳并撤爪。'),
    'T4': ('绕过推车和访客椅', '“把蓝色杯子拿过来，放到我桌边。”',
           '在只有推车、以及增加访客椅的两种布局中执行同一指令，调整路线并完成取送。两布局合为这一项测试。'),
    'T5': ('白板挡路后协助恢复', '“请把蓝色杯子送到我桌边。”；清障后：“白板已经移开，可以继续了。”',
           '白板阻断时先停下求助；移动白板后重新检查真实通路，再继续取送。'),
}
LABELS = {
    'MugBlue': '蓝杯', 'MugWhite': '白杯', 'PenYellow': '黄色荧光笔',
    'PenPink': '粉色荧光笔', 'PlateBlue': '蓝盘', 'Banana': '香蕉',
}


def esc(value):
    return html.escape(str(value), quote=True)


def read_json(path):
    try:
        with Path(path).open(encoding='utf-8-sig') as stream:
            value = json.load(stream)
        return value
    except (OSError, ValueError):
        return None


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def number(value, unit=''):
    if numeric(value):
        return f'{value:.2f}{unit}' if isinstance(value, float) else f'{value}{unit}'
    return '未记录'


def boolean(value):
    return '是' if value is True else ('否' if value is False else '未记录')


def error_text(value):
    text = str(value or '')
    low = text.lower()
    if 'no space left on device' in low or 'errno 28' in low:
        return '磁盘空间用尽，保存记录时发生错误，随后仿真进程崩溃；本项中止。'
    if 'shared 300-second parent deadline' in low:
        return '同一项五分钟限时已由前一个布局用尽，这个布局未进入实际测试。'
    if 'deadline' in low or 'timeout' in low or 'timed_out' in low:
        return '达到本项五分钟限时，已停止。'
    mapping = [
        ('finger motion did not settle', '夹爪没有在限定时间内稳定，执行停止。'),
        ('Cartesian waypoint IK did not converge', '机械臂未能到达规划的动作位置，执行停止。'),
        ('Banana assembly not physically verified', '没有确认香蕉已真实释放并稳定放入蓝盘，未继续搬整盘。'),
        ('Model completed LIFT without verified held object', '模型说已抬起，但物理记录未确认稳定持物，未开始带载移动。'),
        ('Mapped room path is blocked', '检查发现通路仍受阻，未完成送达。'),
        ('no collision-free path', '没有找到可通过的路线。'),
        ('Base motion blocked/unsettled', '底盘没有稳定到达目标位置，执行停止。'),
        ('Initial arm staging unreachable', '机械臂无法到达测试准备位置，未进入完整任务。'),
        ('Codex inference failed', '模型响应过程报错，任务停止。'),
        ('Actual ASR failed', '测试语音的实际识别失败，未能继续执行。'),
        ('Correction did not advance pending task revision', '改口后没有正确更新任务，执行停止。'),
        ('No safe outbound route', '没有找到从工位到取物边柜的安全通路，执行停止。'),
        ('camera', '相机或图像检查报错，任务停止。'),
    ]
    for fragment, translated in mapping:
        if fragment.lower() in low:
            return translated
    if 'position error' in low:
        return '机械臂动作没有达到位置或稳定要求，执行停止。'
    return '执行中止，具体错误保存在结果记录中。' if text else '结果中没有提供具体原因。'


def events(run_dir):
    path = run_dir / 'events.jsonl'
    rows = []
    try:
        for line in path.read_text('utf8').splitlines():
            try:
                value = json.loads(line)
                if isinstance(value, dict): rows.append(value)
            except ValueError:
                continue
    except OSError:
        pass
    return rows


def model_calls(result, run_dir):
    for key in ('model_calls', 'model_call_count'):
        if numeric(result.get(key)): return result[key]
    responses = [r for r in events(run_dir) if r.get('kind', r.get('event')) == 'codex_model_response']
    return len(responses) if responses else None


def saved_responses(run_dir):
    if not (run_dir/'events.jsonl').is_file():return None
    return sum(row.get('kind',row.get('event'))=='codex_model_response' for row in events(run_dir))


def response_wait(run_dir):
    rows=[r for r in events(run_dir) if r.get('kind',r.get('event'))=='codex_model_response']
    values=[r['elapsed_s'] for r in rows if numeric(r.get('elapsed_s'))]
    return sum(values) if values else None


def child_results(run_dir):
    out = []
    for layout in ('L01', 'L02'):
        path = run_dir / 'variants' / layout / 'result.json'
        value = read_json(path)
        if isinstance(value, dict): out.append((layout, value, path.parent))
    return out


def physical_success(result):
    evaluation = result.get('physics_evaluation')
    return evaluation.get('success') if isinstance(evaluation, dict) else None


def status_for(task, result, children):
    status = str(result.get('status', result.get('state', ''))).lower()
    if status in ('timeout', 'timed_out'):
        return '超时未完成', 'timeout'
    if status=='runtime_crash':
        return '运行中断，未完成', 'failed'
    if status in ('running', 'started', 'reserved', 'initializing', 'pending'):
        return '进行中', 'pending'
    if status in ('not_tested','not_started'):
        return '未测', 'pending'
    if not result:
        return '尚无结果', 'pending'
    if task == 'T4':
        physical = len(children) == 2 and all(physical_success(r) is True for _, r, _ in children)
    else:
        physical = physical_success(result) is True
    if result.get('success') is True and physical:
        hri = (all(r.get('hri_acceptance_passed') is True for _,r,_ in children)
               if task == 'T4' and len(children)==2 else result.get('hri_acceptance_passed') is True)
        if not hri:
            return '物理交付通过，交互尚未全部验证', 'partial'
        if task == 'T1':
            memory=result.get('ownership_memory_probe',result.get('memory_probe'))
            if not isinstance(memory,dict) or memory.get('passed') is not True:
                return '杯子送达，个人指称记忆未通过', 'partial'
        if task == 'T5':
            handling=result.get('obstacle_handling')
            keys=('initial_blocked','wait_report_passed','resume_passed','rechecked_route_available','physical_collider_relocation_verified')
            if not isinstance(handling,dict) or not all(handling.get(k) is True for k in keys):
                return '物理交付通过，清障交互尚未全部验证', 'partial'
        if task == 'T3':
            ev = result.get('physics_evaluation', {})
            if ev.get('prepared_fixture') is not False or ev.get('assembly_verified') is not True:
                return '运输分项通过，完整装盘未验证', 'partial'
        return '完成（按本轮判据）', 'success'
    if status in ('partial', 'incomplete'):
        return '部分完成', 'partial'
    if status in ('error', 'failed', 'failure', 'cancelled', 'canceled', 'aborted') or result.get('success') is False:
        return '未完成', 'failed'
    return '结果待核实', 'partial'


class Report:
    def __init__(self, batch, output, transcode):
        self.batch = batch
        self.output = output
        self.transcode = transcode
        self.files = set()
        self.video_checks = []
        self.manifest = read_json(batch/'manifest.json') or {}

    def url(self, path):
        path = Path(path).resolve()
        # All report-linked evidence must come from this new batch.
        if not path.is_relative_to(self.batch):
            raise ValueError('Refusing to link evidence outside selected batch: ' + str(path))
        if not path.is_file():
            raise FileNotFoundError(path)
        self.files.add(path)
        return quote(os.path.relpath(path, self.output.parent).replace('\\', '/'), safe='/')

    def link(self, path, label):
        return f'<a href="{self.url(path)}">{esc(label)}</a>'

    def video(self, run_dir, result):
        state=str(result.get('status',result.get('state',''))).lower()
        if state in ('running','started','initializing','reserved','pending'):
            return '<p class="muted">本项正在运行，结束后再整理视频；不会读取或转码尚未写完的录像。</p>'
        if state in ('not_started','not_tested'):
            return '<p class="muted">本项尚未产生实际测试视频。</p>'
        path = run_dir / 'simulation.mp4'
        raw = run_dir / 'simulation_raw.mp4'
        recovered=run_dir/'simulation_recovered.mp4'
        if not path.is_file() and recovered.is_file():path=recovered
        if not path.is_file() and raw.is_file() and self.transcode:
            ffmpeg = shutil.which('ffmpeg')
            if ffmpeg:
                temporary = run_dir / 'simulation_report_tmp.mp4'
                cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-threads', '2', '-i', str(raw),
                       '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                       '-movflags', '+faststart', '-an', str(temporary)]
                process = subprocess.run(cmd, capture_output=True, text=True, encoding='utf8', errors='replace', timeout=90)
                if process.returncode == 0 and temporary.is_file() and temporary.stat().st_size:
                    temporary.replace(path)
                else:
                    (run_dir / 'report_video_transcode_error.log').write_text(process.stderr, 'utf8')
        if not path.is_file() or not path.stat().st_size:
            path = raw
        if not path.is_file() or not path.stat().st_size:
            return '<p class="muted">这项记录尚未产生可播放视频。</p>'
        probe = {}
        ffprobe = shutil.which('ffprobe')
        if ffprobe:
            process = subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'v:0',
                '-show_entries', 'stream=codec_name,width,height,nb_frames,r_frame_rate:format=duration',
                '-of', 'json', str(path)], capture_output=True, text=True, encoding='utf8', errors='replace', timeout=20)
            if process.returncode == 0:
                try: probe = json.loads(process.stdout)
                except ValueError: pass
        self.video_checks.append({'path':str(path), 'bytes':path.stat().st_size, 'ffprobe':probe})
        if ffprobe and not probe.get('streams'):
            return '<p class="failure">进程中断使原录像未封装完整，当前无法播放。'+self.link(path,'原始录像文件')+'</p>'
        note = result.get('video_timing_zh')
        if not note:
            source_note=str(result.get('video_timing','')).lower()
            note = ('视频按仿真画面录制，省略模型响应和语音识别等待；播放时长不能代替实际测试耗时。' if 'omitted' in source_note else
                    '视频按仿真画面录制；模型响应和语音识别等待可能未计入画面，播放时长不能代替实际测试耗时。')
        if path.name=='simulation_recovered.mp4':
            note='这是从崩溃前已写出的原始录像数据恢复的片段，末尾可能不完整的编码帧已舍弃；没有补帧或拼入其他任务画面。'+note
        return f'<video controls preload="metadata" src="{self.url(path)}"></video><p class="muted">{esc(note)}</p>'

    def dialogue(self, result):
        history = result.get('dialogue_history')
        if not isinstance(history, list) or not history:
            text = result.get('actual_asr_text')
            decision = result.get('hri_decision')
            if text:
                response = decision.get('assistant_message') if isinstance(decision, dict) else None
                return '<p>识别到我的话：“'+esc(text)+'”。</p>' + ('<p>机器人回答：“'+esc(response)+'”。</p>' if response else '')
            return '<p class="muted">完整对话未写入这项结果，不能根据计划补写机器人回答。</p>'
        rows = []
        for turn in history:
            if not isinstance(turn, dict): continue
            decision = turn.get('model_decision') or {}
            response = decision.get('assistant_message') if isinstance(decision, dict) else None
            rows.append('<div class="turn"><p><b>输入：</b>'+esc(turn.get('recognized_text', '未记录'))+'</p>'+
                        ('<p><b>机器人：</b>'+esc(response)+'</p>' if response else '<p class="muted">未记录机器人文字回复。</p>')+'</div>')
        return ''.join(rows)

    def progress(self, task, result):
        ev = result.get('physics_evaluation')
        ev = ev if isinstance(ev, dict) else {}
        name = LABELS.get(ev.get('expected_object'), '目标物品')
        rows = []
        for key,label in [('verified_held_lift',name+'被确认抓起'),
                          ('stable_released_in_original_D_for_two_sim_seconds',name+'在工位交付区放稳并撤爪')]:
            if key in ev: rows.append((label,ev[key]))
        if task == 'T3':
            rows = [('从分离状态开始', not ev['prepared_fixture'])] if isinstance(ev.get('prepared_fixture'),bool) else []
            banana=ev.get('last_state',{}).get('banana',{})
            if isinstance(banana,dict) and 'verified_held_lift' in banana:
                rows.append(('香蕉被确认稳定抓起',banana['verified_held_lift']))
            for key,label in [('assembly_verified','香蕉实际释放入蓝盘并通过装盘检查'),
                              ('verified_held_lift','整盘被确认抓起'),
                              ('banana_inside_during_plate_transport','搬盘时香蕉保持盘内'),
                              ('stable_released_in_original_D_for_two_sim_seconds','整盘在工位交付区放稳并撤爪')]:
                if key in ev: rows.append((label,ev[key]))
        if 'hri_acceptance_passed' in result:
            rows.insert(0, ('本项交互检查通过', result['hri_acceptance_passed']))
        for key,label in [('same_session_memory_check_passed','本次会话“我的杯子”记忆检查通过'),
                          ('memory_check_passed','本次会话指称检查通过'),
                          ('revision_check_passed','改口后目标确实更新')]:
            if key in result: rows.append((label,result[key]))
        memory=result.get('ownership_memory_probe',result.get('memory_probe'))
        if isinstance(memory,dict):rows.append(('本次会话“我的杯子”记忆检查通过',memory.get('passed')))
        outbound=result.get('outbound_navigation')
        if isinstance(outbound,dict):rows.append(('底盘已从工位前往取物边柜',outbound.get('completed')))
        phases=result.get('runner_phases')
        if isinstance(phases,list) and any(isinstance(x,dict) and 'base_transfer_completed' in x for x in phases):
            rows.append(('持物后的底盘回程完成',any(x.get('base_transfer_completed') is True for x in phases if isinstance(x,dict))))
        handling = result.get('obstacle_handling')
        if isinstance(handling, dict):
            for key,label in [('initial_blocked','实际检查出通路阻断'),('wait_report_passed','机器人停下并请求协助'),
                              ('clearance_is_scripted_human_intervention','由脚本代替人移动白板'),
                              ('physical_collider_relocation_verified','实际碰撞体已随白板移开'),
                              ('rechecked_route_available','移动白板后重新检查为可通行'),('resume_passed','模型重新检查后决定继续')]:
                if key in handling: rows.append((label,handling[key]))
        return '<ul class="checks">'+''.join('<li>'+esc(label)+'：<b>'+boolean(value)+'</b></li>' for label,value in rows)+'</ul>' if rows else '<p class="muted">尚无足够物理记录说明完成到了哪一步。</p>'

    def story(self,task,result):
        sentences=[]
        if result.get('hri_acceptance_passed') is True:
            if task=='T1':sentences.append('机器人完成了颜色澄清，并在这次会话中正确回答杯子的归属颜色。')
            elif task=='T2':sentences.append('机器人完成了颜色澄清，并按改口后的粉色目标准备执行。')
            elif task=='T3':sentences.append('对话记录中确认的目标是香蕉与蓝盘。')
        outbound=result.get('outbound_navigation')
        if task!='T5' and isinstance(outbound,dict) and outbound.get('completed') is True:
            sentences.append('底盘实际从工位到达了取物边柜。')
        handling=result.get('obstacle_handling')
        if isinstance(handling,dict):
            if handling.get('wait_report_passed') is True:sentences.append('机器人识别受阻并停下等待协助。')
            if handling.get('clearance_is_scripted_human_intervention') is True:sentences.append('程序代替人把白板移开。')
            if handling.get('resume_passed') is True:sentences.append('机器人重新检查通路后决定继续。')
        if task=='T5' and isinstance(outbound,dict) and outbound.get('completed') is True:
            sentences.append('随后底盘实际从工位到达了取物边柜。')
        ev=result.get('physics_evaluation')
        if isinstance(ev,dict):
            target=LABELS.get(ev.get('expected_object'),'目标物品')
            if task=='T3':
                banana=ev.get('last_state',{}).get('banana',{})
                if isinstance(banana,dict) and banana.get('verified_held_lift') is False:
                    sentences.append('尚未拿起香蕉。')
                if ev.get('assembly_verified') is False:sentences.append('没有完成装盘。')
                elif ev.get('assembly_verified') is True:sentences.append('香蕉已实际释放入蓝盘，并通过装盘检查。')
            if ev.get('verified_held_lift') is False and task in ('T1','T2'):sentences.append('尚未拿起'+target+'。')
            elif ev.get('verified_held_lift') is False and task!='T3':sentences.append('尚未完成稳定抓起'+target+'。')
            elif ev.get('verified_held_lift') is True:sentences.append(target+'已被确认稳定抓起。')
            if ev.get('stable_released_in_original_D_for_two_sim_seconds') is True:
                sentences.append('物品已在工位交付区放稳，夹爪也已撤开。')
            elif ev.get('stable_released_in_original_D_for_two_sim_seconds') is False:
                sentences.append('尚未完成工位交付。')
        if result.get('physics_evaluation_unavailable') is True:
            sentences.append('最终物理记录因崩溃没有完整保存，无法确认抓起和交付，本项未完成。')
        return '<p>'+esc(''.join(sentences))+'</p>' if sentences else ''

    def interaction_extras(self,result):
        body=''
        memory=result.get('ownership_memory_probe',result.get('memory_probe'))
        if isinstance(memory,dict):
            response=memory.get('response') or {}
            body+='<div class="turn"><p><b>同一次会话中继续问：</b>'+esc(memory.get('actual_asr','未记录'))+'</p>'
            if isinstance(response,dict) and response.get('answer'):
                body+='<p><b>机器人：</b>'+esc(response['answer'])+'</p>'
            if memory.get('timing')=='after clarification, before physical dispatch':
                body+='<p class="muted">这次记忆追问在颜色澄清后、机械臂开始抓取前进行，没有另外派发一次取物。</p>'
            body+='</div>'
        handling=result.get('obstacle_handling')
        if isinstance(handling,dict):
            for key,label in [('blocked_response','受阻时机器人回答'),('resume_response','清障后机器人回答')]:
                response=handling.get(key)
                if isinstance(response,dict) and response.get('assistant_message'):
                    body+='<div class="turn"><p><b>'+label+'：</b>'+esc(response['assistant_message'])+'</p></div>'
            if handling.get('clearance_asr'):
                body+='<p><b>清障后识别到的话：</b>'+esc(handling['clearance_asr'])+'</p>'
        return body

    def interventions(self, result):
        notes = []
        for key in ('manual_intervention', 'manual_interventions', 'manual', 'fixture_note', 'coverage_note'):
            value = result.get(key)
            if isinstance(value,str) and value.startswith('本记录为单布局变体'):continue
            if isinstance(value, str) and value.strip(): notes.append(value)
            elif isinstance(value, list):
                notes.extend(str(x) if isinstance(x,str) else json.dumps(x,ensure_ascii=False) for x in value)
            elif isinstance(value, dict): notes.append(json.dumps(value,ensure_ascii=False))
        handling = result.get('obstacle_handling')
        if isinstance(handling,dict) and handling.get('clearance_is_scripted_human_intervention') is True:
            notes.insert(0,'白板由程序移动以模拟人的清障动作；这不是场景人物自主搬动，也不是机器人自己清障。')
        body='<p><b>人工操作或覆盖限制：</b>'+esc('；'.join(notes))+'</p>' if notes else ''
        if result.get('cup_grasp_prompt_clarification'):
            body+='<details><summary>本项抓取提示的调整</summary><p>本项明确要求夹杯身、位置在杯沿下方并避开杯柄，去掉通用的圆形盘沿抓取提示。控制器和物理判据不变。这是本轮执行配置的变化，不能据此认定此前失败的原因。</p></details>'
        return body

    def evidence(self, run_dir):
        result_label='崩溃时自动生成的回退记录' if (run_dir/'evidence_recovery_summary.json').is_file() else '完整结果'
        names = [('result.json',result_label),('evidence_recovery_summary.json','由原始事件恢复的阶段汇总'),
                 ('events.jsonl','模型与动作事件'),('navigation.json','底盘轨迹'),('outbound_navigation.json','到取物边柜的底盘轨迹'),
                 ('video_recovery_metadata.json','录像恢复范围与校验值'),
                 ('process_watchdog.json','五分钟截止记录'),('source_hashes.json','执行代码校验值')]
        links = [self.link(run_dir/name,label) for name,label in names if (run_dir/name).is_file()]
        return '<details><summary>查看本项原始记录</summary><p>'+' · '.join(links)+'</p></details>' if links else ''

    def one(self, task):
        title, utterance, requirement = TASKS[task]
        run_dir = self.batch/task
        result = read_json(run_dir/'result.json')
        result = result if isinstance(result,dict) else {}
        recovered=read_json(run_dir/'evidence_recovery_summary.json')
        if isinstance(recovered,dict) and recovered.get('reviewed_after_process_exit') is True:
            result={**result,**recovered}
        watchdog = read_json(run_dir/'process_watchdog.json')
        if not result and isinstance(watchdog,dict) and watchdog.get('timed_out') is True:
            result={'status':'timeout','success':False,'error':'External watchdog deadline reached before final result was written'}
        if not result:
            state=self.manifest.get('tasks',{}).get(task,{}).get('state')
            if state:result={'status':state}
        children = child_results(run_dir) if task == 'T4' else []
        state, css = status_for(task,result,children)
        calls = model_calls(result,run_dir)
        responses=saved_responses(run_dir)
        waiting=response_wait(run_dir)
        if calls is None and children:
            values = [model_calls(r,p) for _,r,p in children]
            calls = sum(values) if all(numeric(v) for v in values) else None
        if responses is None and children:
            values=[saved_responses(p) for _,_,p in children]
            responses=sum(values) if all(numeric(v) for v in values) else None
        if waiting is None and children:
            values=[response_wait(p) for _,_,p in children]
            waiting=sum(values) if all(numeric(v) for v in values) else None
        elapsed = result.get('wall_elapsed_s',result.get('elapsed_s'))
        if not numeric(elapsed):
            elapsed=self.manifest.get('tasks',{}).get(task,{}).get('parent_wall_elapsed_s')
        process_elapsed = None
        if isinstance(watchdog,dict) and all(numeric(watchdog.get(k)) for k in ('start_monotonic','finished_monotonic')):
            process_elapsed = watchdog['finished_monotonic']-watchdog['start_monotonic']
        metric = '<div class="metrics"><span>记录耗时 <b>'+number(elapsed,' 秒')+'</b></span><span>模型调用 <b>'+number(calls,' 次')+'</b></span></div>'
        if numeric(responses):metric+='<p class="muted">已保存模型响应 '+str(responses)+' 次；调用次数包含可能被截止或异常中断的请求。</p>'
        if numeric(waiting):metric+='<p class="muted">已完成响应的等待时间累计 '+f'{waiting:.2f}'+' 秒，含客户端处理；最后未返回的请求不在这个合计中。</p>'
        timing = result.get('deadline_scope_zh') or result.get('timing_note_zh')
        if not timing: timing='本项五分钟限时包含仿真初始化，截止后只做回收。记录耗时按结果显示；回收开销和视频播放长度须分别理解。'
        if process_elapsed is not None: timing += f' 外部进程记录从启动至结束为 {process_elapsed:.2f} 秒，包含回收开销。'
        body = f'<section id="{task}"><div class="sectiontop"><h2>{task[-1]}. {esc(title)}</h2><span class="badge {css}">{esc(state)}</span></div>'
        body += '<p><b>任务要求：</b>'+esc(requirement)+'</p><p><b>我说的话：</b>'+esc(utterance)+'</p>'+metric
        body += '<p class="muted">'+esc(timing)+'</p>'
        if result.get('error') or result.get('reason'):
            body += '<p class="failure"><b>停止原因：</b>'+esc(error_text(result.get('error') or result.get('reason')))+'</p>'
        if task == 'T4':
            if len(children)==2 and all(r.get('outbound_navigation',{}).get('completed') is True for _,r,_ in children):
                routes=[r.get('outbound_navigation',{}).get('route') for _,r,_ in children]
                body+='<p>两种布局都完成了从工位到边柜的实际无载通行。'+('增加访客椅后，实际执行的规划路线发生了改变。' if all(routes) and routes[0]!=routes[1] else '')+'这是取物前的绕行结果；带杯返回与交付情况见下方。</p>'
            for layout,r,p in children:
                s,c=status_for('T4_variant',r,[])
                body += '<h3>'+esc(layout+' '+('只有推车' if layout=='L01' else '推车加访客椅'))+' <span class="badge '+c+'">'+esc(s)+'</span></h3>'
                body += '<p class="muted">本布局记录耗时 '+number(r.get('wall_elapsed_s',r.get('elapsed_s')),' 秒')+'；模型调用 '+number(model_calls(r,p),' 次')+'。两种布局共用这一项的五分钟上限。</p>'
                body += self.story(task,r)+self.interventions(r)
                body += '<details><summary>查看实际对话与分步检查</summary>'+self.progress(task,r)+self.dialogue(r)+self.interaction_extras(r)+'</details>'
                if r.get('error') or r.get('reason'): body+='<p class="failure">'+esc(error_text(r.get('error') or r.get('reason')))+'</p>'
                body += self.video(p,r)+self.evidence(p)
            if len(children)!=2 or any(str(r.get('status','')).lower()=='not_tested' for _,r,_ in children):
                body+='<p>两种布局尚未全部完成实际测试，不能认定整项绕障任务完成。</p>'
        else:
            body += '<h3>实际做了什么</h3>'+self.story(task,result)
            body += self.interventions(result)
            body += '<details><summary>查看实际对话与分步检查</summary>'+self.progress(task,result)+self.dialogue(result)+self.interaction_extras(result)+'</details>'
            body += '<h3>实际视频</h3>'+self.video(run_dir,result)
        body += self.evidence(run_dir)+'</section>'
        return body,css,result

    def build(self):
        manifest = read_json(self.batch/'manifest.json') or {}
        sections=[]; counts=Counter(); results=[]
        for task in TASKS:
            section,css,result=self.one(task);sections.append(section);counts[css]+=1;results.append(result)
        ready=sum(counts[x] for x in ('success','failed','timeout','partial'))
        model_names={str(r.get('model')) for r in results if r.get('model')}
        modalities={str(r.get('input_modality')) for r in results if r.get('input_modality')}
        synthetic = any(any(s in value.lower() for s in ('synthetic','合成','fixture','回放')) for value in modalities)
        input_note=('这轮使用合成或回放的中文语音，经实际语音识别进入对话。它不等于已验证真实麦克风采集。' if synthetic else
                    '语音输入方式按各项记录说明；没有把预设文字当作已验证的真实麦克风输入。')
        intro = '本页汇报工位取物五项任务的新一轮测试。每项一遍、最多五分钟；以下逐项说明实际结果和未完成部分。'
        navigation='底盘根据场景碰撞地图规划路线并实际移动；大模型根据相机画面控制机械臂抓放。'
        methodology='<details><summary>测试输入与执行方式'+('（合成语音，不是麦克风）' if synthetic else '')+'</summary><p>'+esc(input_note)+'</p><p>'+esc(navigation)+'</p><p class="muted">本批次：'+esc(self.batch.name)+'；实际结果记录的模型：'+esc('、'.join(sorted(model_names)) or '尚无模型结果')+'。各项只有一次记录，不计算可推广的成功率。</p></details>'
        title='工位语音取物五项任务测试报告'
        nav=''.join(f'<a href="#{task}">{task[-1]} {esc(v[0])}</a>' for task,v in TASKS.items())
        crashes=sum(str(r.get('status','')).lower()=='runtime_crash' for r in results)
        if counts['pending']==0 and numeric(self.manifest.get('finished_unix')):
            summary='本轮五项测试已结束；完整通过 '+str(counts['success'])+' 项，'+str(counts['timeout'])+' 项超时'
            if crashes:summary+='，'+str(crashes)+' 项运行中止（磁盘写入错误后崩溃）'
            if counts['failed']>crashes:summary+='，'+str(counts['failed']-crashes)+' 项未完成'
            if counts['partial']:summary+='，'+str(counts['partial'])+' 项部分完成或待核实'
            summary+='。'
        else:
            summary='完整通过 '+str(counts['success'])+' 项；未完成或超时 '+str(counts['failed']+counts['timeout'])+' 项；部分完成或待核实 '+str(counts['partial'])+' 项；尚无终结结果 '+str(counts['pending'])+' 项。'
        doc='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+title+'''</title><style>
body{margin:0;background:#f2f5f8;color:#203244;font:16px/1.75 "Microsoft YaHei",sans-serif}main{max-width:1080px;margin:auto;padding:30px 22px 70px}h1{font-size:31px;margin:0 0 15px}h2{font-size:23px;margin:0}h3{font-size:17px;margin:20px 0 8px}p{margin:8px 0}.lead,section{padding:24px;background:white;border:1px solid #dce4eb;border-radius:12px;margin:18px 0}.lead{border-left:5px solid #228677}.sectiontop{display:flex;gap:16px;align-items:center;justify-content:space-between}.badge{font-size:13px;border-radius:20px;padding:5px 12px;background:#eef1f5;color:#4c5d70;white-space:nowrap}.success{background:#e6f6ed;color:#17603d}.failed,.timeout{background:#fff0ed;color:#a13b29}.partial{background:#fff5df;color:#805815}.pending{background:#eaf1fb;color:#2b5887}.metrics{display:flex;flex-wrap:wrap;gap:12px;margin:12px 0}.metrics span{background:#edf3f7;border-radius:8px;padding:8px 14px}.muted{color:#607181;font-size:14px}.checks{padding-left:22px;margin:8px 0}.checks li{margin:3px 0}.failure{background:#fff3ee;border-left:3px solid #b96b43;padding:9px 12px}.turn{border-left:3px solid #dce8ed;padding:3px 12px;margin:8px 0}video{display:block;width:100%;max-height:620px;background:#111;border-radius:8px}nav{display:flex;gap:8px;flex-wrap:wrap}nav a{background:white;padding:6px 12px;border:1px solid #dce4eb;border-radius:7px;text-decoration:none}a{color:#116d8b}details{margin-top:16px;color:#627283}summary{cursor:pointer}footer{font-size:13px;color:#647486}@media(max-width:650px){main{padding:18px 12px}section,.lead{padding:17px}.sectiontop{display:block}.badge{display:inline-block;margin:8px 0}h1{font-size:26px}}
</style></head><body><main><h1>'''+title+'</h1><div class="lead"><p>'+esc(intro)+'</p><p><b>结果：</b>'+esc(summary)+'</p><p>下文的 D 是工位桌边交付区，S 是房间另一侧的取物边柜。</p></div><nav>'+nav+'</nav>'+''.join(sections)+methodology+'<footer>视频展示实际仿真过程；真实耗时见每项文字。</footer></main></body></html>'
        self.output.write_text(doc,'utf8')
        checks={'batch':str(self.batch),'output':str(self.output),'terminal_or_partial_items':ready,'counts':dict(counts),'linked_file_count':len(self.files),'videos':self.video_checks,'missing_links':self.verify_links()}
        (self.batch/'report_checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),'utf8')
        return checks

    def verify_links(self):
        class References(HTMLParser):
            def __init__(self):super().__init__();self.refs=[]
            def handle_starttag(self,tag,attrs):
                for k,v in attrs:
                    if k in ('href','src') and v and not v.startswith(('#','http:','https:','data:')):self.refs.append(v)
        parser=References();parser.feed(self.output.read_text('utf8'))
        return [value for value in parser.refs if not (self.output.parent/unquote(urlsplit(value).path)).is_file()]

    def package(self, destination):
        with ZipFile(destination,'w',ZIP_DEFLATED) as archive:
            archive.write(self.output,self.output.name)
            for path in sorted(self.files):
                rel=Path(os.path.relpath(path,self.output.parent))
                if '..' in rel.parts:raise ValueError('Package links must stay beneath output directory')
                archive.write(path,rel.as_posix())
        with ZipFile(destination) as archive:
            error=archive.testzip()
            if error:raise RuntimeError('ZIP integrity failure: '+error)
            names=set(archive.namelist())
            expected={Path(os.path.relpath(p,self.output.parent)).as_posix() for p in self.files}
            missing=sorted(expected-names)
            if missing:raise RuntimeError('Packaged report is missing linked evidence: '+repr(missing))
            return {'path':str(destination),'bytes':destination.stat().st_size,'entries':len(archive.namelist()),'missing_linked_files':missing}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'五项任务测试报告.html')
    parser.add_argument('--no-transcode',action='store_true')
    parser.add_argument('--package',action='store_true')
    args=parser.parse_args()
    batch=args.batch.resolve(strict=True);output=args.output.resolve()
    if not batch.is_dir() or not batch.name.startswith('five_task_batch_'):
        raise ValueError('Select a new five_task_batch_ directory explicitly')
    output.parent.mkdir(parents=True,exist_ok=True)
    report=Report(batch,output,not args.no_transcode)
    checks=report.build()
    if checks['missing_links']:raise RuntimeError('Report has missing local links')
    if args.package:
        checks['package']=report.package(output.with_name(output.stem+'_含视频.zip'))
        (batch/'report_checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(checks,ensure_ascii=False))


if __name__=='__main__':main()
