"""Assemble five task demonstrations; reused evidence stays separately identified."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote, unquote
from zipfile import ZipFile, ZIP_DEFLATED
from html.parser import HTMLParser
from build_t3_delivery_report import read, esc, num, first, short_error
from report_model_calls import describe_model_calls

TASKS = {
    'T1': ('取送马克杯', '“把我的杯子拿过来，放到我桌边。”', '先确认杯子颜色，取送对应的杯子；本次会话中记住“我的杯子”对应的颜色。'),
    'T2': ('取送荧光笔', '“帮我拿支荧光笔。”→“黄色的，放到我桌边。”→“不，改成粉色的。”', '接受执行前的改口，最后取送粉色荧光笔。'),
    'T3': ('香蕉装盘后送到工位', '“把香蕉放进蓝色盘子里，一起给我送过来。”', '香蕉与空盘分开；先将香蕉实际放入蓝盘并撤爪，再夹整盘送到工位，放稳并撤爪。'),
    'T4': ('绕过推车和访客椅', '“把蓝色杯子拿过来，放到我桌边。”', '分别在只有推车、增加访客椅的两种布局中，调整实际路线并完成取送。'),
    'T5': ('白板挡路后协助恢复', '“请把蓝色杯子送到我桌边。”；清障后：“白板已经移开，可以继续了。”', '通路被阻断时停下求助；人移开白板后，重新检查通路，再继续取送。'),
}
OBJECTS = {'MugBlue':'蓝色杯子','MugWhite':'白色杯子','PenPink':'粉色荧光笔','PenYellow':'黄色荧光笔','PlateBlue':'香蕉蓝盘'}
PHASES = {'initial':'初始状态','initial_source_objects':'初始取物场景','initial_separated':'初始分离状态','banana_grasp':'抓取香蕉','banana_place':'将香蕉移向蓝盘','assembly_verified':'实际装盘后撤爪','plate_grasp':'夹取蓝盘','loaded_ready':'实际抬盘后的状态','loaded_room_transport':'载盘返回工位','workstation_docked':'到达工位','plate_release':'准备放盘','object_release':'准备在工位放下物品','final_delivery':'工位放稳后撤爪','object_grasp':'抓取物品','object_held':'真实抓起后的状态','object_lifted':'物品实际离桌','held_ready':'实际抓起后的状态','outbound_empty':'空载前往取物侧','final':'最终状态','blocked':'通路受阻','blocked_human_assistance':'通路受阻后请求协助','help_requested':'停下求助','obstacle_cleared':'白板移开后','route_rechecked':'重新检查通路'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze_task(source, batch, task):
    """Copy only necessary evidence; never change its source or raw result bytes."""
    target = batch/(task+'_frozen_import')
    target.mkdir(exist_ok=True)
    original = read(source/'result.json')
    names = ['result.json','simulation.mp4','navigation.json','events.jsonl','model_control/events.jsonl',
             'model_control/codex_calls/001/answer.txt','model_control/codex_calls/002/answer.txt']
    for views in original.get('phase_snapshots',{}).values():
        names.extend(Path(path).name for path in views.values())
    for call in (source/'model_control'/'codex_calls').glob('*'):
        for path in call.glob('image_*.png'):
            names.append(path.relative_to(source).as_posix())
        if (call/'answer.txt').is_file():
            names.append((call/'answer.txt').relative_to(source).as_posix())
    evidence = []
    for name in sorted(set(names)):
        src, dst = source/name, target/name
        if not src.is_file():
            continue
        dst.parent.mkdir(parents=True,exist_ok=True)
        digest = sha(src)
        if not dst.is_file() or sha(dst) != digest:
            shutil.copy2(src,dst)
        if sha(dst) != digest:
            raise RuntimeError('Frozen import differs from original: '+name)
        evidence.append({'file':name,'source':str(src),'sha256':digest,'bytes':src.stat().st_size})
    manifest = {'reused_historical_task':task,'source_run':str(source),'no_new_trial':True,'files':evidence}
    (target/'frozen_import_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf8')
    return target


def freeze_t3(source,batch):
    return freeze_task(source,batch,'T3')


class Builder:
    def __init__(self,batch,previous_batch=None,revision=None,presentation='chat',media_manifest=None):
        self.batch=batch
        self.output=batch/'五项任务完整测试报告.html'
        self.files=set()
        self.media_checks=[]
        self.previous_batch=previous_batch.resolve(strict=True) if previous_batch else None
        self.revision=revision
        self.presentation=presentation
        self.media_manifest_path=Path(media_manifest).resolve() if media_manifest else batch/'chat_replays'/'chat_manifest.json'
        self.chat_manifest=read(self.media_manifest_path)

    def url(self,path):
        path=path.resolve(strict=True)
        if not path.is_relative_to(self.batch):
            if self.previous_batch is None or not path.is_relative_to(self.previous_batch):
                raise ValueError('Report reference outside selected evidence roots: '+str(path))
            copied=self.batch/'previous_evidence'/path.relative_to(self.previous_batch)
            copied.parent.mkdir(parents=True,exist_ok=True)
            digest=sha(path)
            if not copied.is_file() or sha(copied)!=digest:
                shutil.copy2(path,copied)
            if sha(copied)!=digest:
                raise RuntimeError('Copied historical evidence differs from source')
            path=copied
        self.files.add(path)
        return quote(path.relative_to(self.batch).as_posix(),safe='/')

    def link(self,path,label):
        return f'<a href="{self.url(path)}">{esc(label)}</a>'

    def events(self,run):
        paths=[run/'events.jsonl',run/'model_control'/'events.jsonl']
        rows=[]
        for path in paths:
            if path.is_file():
                for line in path.read_text('utf8').splitlines():
                    try: rows.append(json.loads(line))
                    except ValueError: pass
        return rows

    def pictures(self,run,data):
        candidates=[]
        snapshots=data.get('phase_snapshots',{})
        if not isinstance(snapshots,dict):
            return ''
        keys=list(snapshots)
        if len(keys)>5:
            chosen=[keys[0]]
            for preferred in ('assembly_verified','held_ready','loaded_ready','object_held','object_lifted','obstacle_cleared'):
                if preferred in keys:
                    chosen.append(preferred)
            chosen.append(keys[-1])
            keys=list(dict.fromkeys(chosen))[:5]
        for phase in keys:
            views=snapshots[phase]
            if not isinstance(views,dict):
                continue
            prefer='overview' if any(s in phase for s in ('route','blocked','cleared','navigation','transport','docked')) else 'front'
            path=views.get(prefer) or views.get('overview') or next(iter(views.values()),None)
            if not path:
                continue
            # Frozen result deliberately preserves old absolute paths; resolve local import.
            image=run/Path(path).name
            if not image.is_file():
                candidate=Path(path)
                if candidate.is_relative_to(run) and candidate.is_file(): image=candidate
            if image.is_file():
                caption=PHASES.get(phase,'实际过程画面')
                candidates.append(f'<figure><img loading="lazy" src="{self.url(image)}" alt="{esc(caption)}"><figcaption>{esc(caption)}</figcaption></figure>')
        if data.get('obstacle_handling'):
            for name,caption in [('blocked_overview.png','通路受阻、请求协助时的真实场景'),('rechecked_overview.png','白板移开后重新检查的真实场景'),('blocked_dynamic_overview.png','白板原位阻断时的真实场景'),('dynamic_recheck_overview.png','白板尚在移动时重新检查的真实场景')]:
                image=run/'model_control'/'obstacle'/name
                if image.is_file():
                    candidates.append(f'<figure><img loading="lazy" src="{self.url(image)}" alt="{caption}"><figcaption>{caption}</figcaption></figure>')
        if self.revision=='handles' and data.get('handle_contact_evidence'):
            closeup=run/'object_held_handle_closeup.png'
            held=snapshots.get('object_held') or {}
            image=closeup if closeup.is_file() else run/Path(held['wrist']).name if isinstance(held,dict) and held.get('wrist') else None
            if image is not None and image.is_file():
                caption='杯柄夹持仿真近景：上下两指夹柄，杯身留有间隙。' if image==closeup else '杯柄夹持的腕部视角：真实仿真帧。'
                candidates.append(f'<figure><img loading="lazy" src="{self.url(image)}" alt="杯柄夹持近景"><figcaption>{caption}</figcaption></figure>')
        return '<div class="figures">'+''.join(candidates)+'</div>' if candidates else ''

    def video(self,run,data):
        raw,video=run/'simulation_raw.mp4',run/'simulation.mp4'
        if not video.is_file() and raw.is_file():
            tmp=run/'simulation_report_tmp.mp4'
            subprocess.run(['ffmpeg','-v','error','-y','-threads','2','-i',str(raw),'-c:v','libx264','-threads','2','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-movflags','+faststart','-an',str(tmp)],check=True,capture_output=True)
            tmp.replace(video)
        if not video.is_file():
            return '<p>尚无完整可播放录像。</p>'
        probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_name,width,height,nb_frames,r_frame_rate:format=duration','-of','json',str(video)],capture_output=True,text=True,check=True)
        meta=json.loads(probe.stdout)
        checksum=sha(video)
        cache=read(run/'report_video_validation.json')
        if cache.get('sha256')!=checksum or cache.get('full_decode_passed') is not True:
            subprocess.run(['ffmpeg','-v','error','-threads','2','-i',str(video),'-f','null','-'],check=True,capture_output=True)
            cache={'sha256':checksum,'full_decode_passed':True,'probe':meta}
            (run/'report_video_validation.json').write_text(json.dumps(cache,ensure_ascii=False,indent=2),'utf8')
        source_check={'relative_path':video.relative_to(self.batch).as_posix(),'role':'physical_source','displayed':True,**cache}
        self.media_checks.append(source_check)
        permitted_runs={run.resolve()}
        frozen_manifest=read(run/'frozen_import_manifest.json')
        if frozen_manifest.get('source_run'):
            permitted_runs.add(Path(frozen_manifest['source_run']).resolve())
        def matching_chat(row):
            if row.get('source_sha256')!=checksum or row.get('task')!=data.get('project_task_id'):
                return False
            if not row.get('source_run') or Path(row['source_run']).resolve() not in permitted_runs:
                return False
            if row.get('layout') is not None and data.get('layout') is not None and row['layout']!=data['layout']:
                return False
            return data.get('project_task_id')!='T4' or row.get('layout')==data.get('layout')
        matches=[row for row in self.chat_manifest.get('entries',[]) if matching_chat(row)] if isinstance(self.chat_manifest,dict) else []
        if len(matches)>1:
            raise ValueError('Ambiguous chat replay for task/layout/source run/source hash')
        chat=matches[0] if matches else None
        if chat:
            media_path=chat.get('panel_video') or chat.get('chat_video')
            if not media_path:
                raise ValueError('Selected presentation has no video path')
            chat_video=Path(media_path).resolve(strict=True)
            if not chat_video.is_relative_to(self.batch):
                raise ValueError('Chat replay outside the selected batch')
            if self.presentation=='operator-panel' and not chat_video.is_relative_to(self.batch/'operator_panel_videos'):
                raise ValueError('Operator panel video must use its separate new output directory')
            chat_digest=sha(chat_video)
            declared_digest=chat.get('panel_sha256') or chat.get('chat_sha256')
            if declared_digest and chat_digest!=declared_digest:
                raise ValueError('Chat replay differs from its final manifest hash')
            cache_name='report_operator_panel_video_validation.json' if self.presentation=='operator-panel' else 'report_chat_video_validation.json'
            chat_cache=read(run/cache_name)
            if chat_cache.get('sha256')!=chat_digest or chat_cache.get('full_decode_passed') is not True:
                chat_probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_name,width,height,nb_frames,r_frame_rate:format=duration','-of','json',str(chat_video)],capture_output=True,text=True,check=True)
                probed=json.loads(chat_probe.stdout)
                if self.presentation=='operator-panel':
                    evidence=chat.get('validation') or {}
                    streams=probed.get('streams') or []
                    if not declared_digest or not streams or (streams[0].get('width'),streams[0].get('height'))!=(1600,1230):
                        raise ValueError('New panel dimensions or hash-bound validation missing')
                    if evidence.get('full_decode_frames')!=int(streams[0].get('nb_frames',0)):
                        raise ValueError('Panel final-byte decode evidence does not match the actual stream')
                    if evidence.get('source_frames_compared')!=int(meta['streams'][0].get('nb_frames',0)) or evidence.get('output_sha256_verified') is not True or evidence.get('event_sequence_preserved') is not True:
                        raise ValueError('Panel final manifest lacks full source-frame/sequence/hash verification')
                    chat_cache={'sha256':chat_digest,'full_decode_passed':True,'probe':probed,'verification_source':'Final panel manifest; helper decode and ROI comparison reused after independent file SHA check','manifest':str(self.media_manifest_path),'manifest_validation':evidence}
                else:
                    subprocess.run(['ffmpeg','-v','error','-threads','2','-i',str(chat_video),'-f','null','-'],check=True,capture_output=True)
                    chat_cache={'sha256':chat_digest,'full_decode_passed':True,'probe':probed}
                (run/cache_name).write_text(json.dumps(chat_cache,ensure_ascii=False,indent=2),'utf8')
            source_check['displayed']=False
            role='operator_panel_reconstruction' if self.presentation=='operator-panel' else 'english_chat_reconstruction'
            self.media_checks.append({'relative_path':chat_video.relative_to(self.batch).as_posix(),'role':role,'displayed':True,'source_sha256':checksum,**chat_cache})
            poster_path=Path(chat['poster']) if chat.get('poster') else None
            poster=f' poster="{self.url(poster_path)}"' if poster_path is not None and poster_path.is_file() else ''
            evidence=self.link(video,'原始物理录像')
            if chat.get('edit_table') and Path(chat['edit_table']).is_file():
                evidence+=' · '+self.link(Path(chat['edit_table']),'聊天与原帧时序')
            evidence+=' · '+self.link(self.media_manifest_path,'后期制作来源')
            surface='操作面板中的英文输入、公开回复与状态' if self.presentation=='operator-panel' else '英文聊天'
            typing_note='用户输入为模拟打字，GPT公开回复按日志呈现' if self.presentation=='operator-panel' else '界面采用英文翻译与模拟打字'
            return f'<video controls preload="metadata"{poster} src="{self.url(chat_video)}"></video><p class="muted">{surface}依据真实公开日志后期重现，并加入阅读停帧；{typing_note}，不是现场Codex录屏或实时输入。原动作帧顺序保留，H264编码有损；动作状态提示按10fps源视频采样帧对齐，允许最多一帧量化误差，精确时刻以物理步记录为准。播放时长不代表实际执行或模型响应耗时。{evidence}</p>'
        posters=list(run.glob('final*front.png'))
        if not posters: posters=list(run.glob('*front.png'))[-1:]
        poster=f' poster="{self.url(posters[0])}"' if posters else ''
        return f'<video controls preload="metadata"{poster} src="{self.url(video)}"></video><p class="muted">真实仿真录像；模型和语音识别等待省略，播放时长不能代替实际耗时。</p>'

    def dialogue(self,data):
        history=data.get('dialogue_history') or data.get('hri_dialogue') or []
        lines=[]
        if isinstance(history,list):
            for row in history:
                if not isinstance(row,dict): continue
                text=first(row,('recognized_text','actual_asr','user_text','input'))
                decision=row.get('model_decision') or row.get('decision') or {}
                answer=decision.get('assistant_message') if isinstance(decision,dict) else None
                if text: lines.append('<p><b>输入：</b>'+esc(text)+'</p>')
                if answer: lines.append('<p><b>机器人：</b>'+esc(answer)+'</p>')
        if not lines and data.get('actual_asr_text'):
            lines.append('<p><b>实际识别：</b>'+esc(data['actual_asr_text'])+'</p>')
        memory=data.get('ownership_memory_probe') or data.get('memory_probe') or {}
        if isinstance(memory,dict) and memory.get('actual_asr'):
            lines.append('<p><b>同次会话追问：</b>'+esc(memory['actual_asr'])+'</p>')
            if isinstance(memory.get('response'),dict) and memory['response'].get('answer'):
                lines.append('<p><b>机器人：</b>'+esc(memory['response']['answer'])+'</p>')
            lines.append('<p class="muted">'+('此记忆问答来自历史交互，本版复用已确认的杯子归属。' if self.revision=='handles' and data.get('reused_hri_from') else '记忆追问在实际抓取前进行，没有另派一次取物。')+'</p>')
        handling=data.get('obstacle_handling') or {}
        if isinstance(handling,dict):
            blocked=handling.get('blocked_response') or {}
            if isinstance(blocked,dict) and blocked.get('assistant_message'):
                lines.append('<p><b>受阻时机器人：</b>'+esc(blocked['assistant_message'])+'</p>')
            if handling.get('clearance_asr'):
                label='本版人工条件指令（实际ASR）' if data.get('whiteboard_motion') else '清障后实际识别'
                lines.append('<p><b>'+label+'：</b>'+esc(handling['clearance_asr'])+'</p>')
            resumed=handling.get('resume_response') or {}
            if isinstance(resumed,dict) and resumed.get('assistant_message'):
                lines.append('<p><b>重查后机器人：</b>'+esc(resumed['assistant_message'])+'</p>')
        return '<div class="dialogue">'+''.join(lines)+'</div>' if lines else ''

    def compare_routes(self,runs):
        existing=self.batch/'T4_两布局实际轨迹.png'
        if self.presentation=='operator-panel' and existing.is_file():
            return f'<figure><img src="{self.url(existing)}" alt="两种布局实际轨迹"><figcaption>由逐物理步的底盘位置记录绘制；圆点为去程起点和终点。</figcaption></figure>'
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib import pyplot as plt
        from matplotlib.font_manager import FontProperties
        font=FontProperties(fname=r'C:\Windows\Fonts\msyh.ttc')
        fig,ax=plt.subplots(figsize=(8.5,4.2),dpi=150)
        labels={'L01':'L01：推车','L02':'L02：推车和访客椅'}
        colors={'L01':'#087d98','L02':'#cc6a22'}
        plotted=0
        for run in runs:
            layout=read(run/'result.json').get('layout')
            navigation=read(run/'navigation.json')
            outbound=next((row for row in navigation if row.get('stage')=='D_to_S_empty'),None) if isinstance(navigation,list) else None
            xy=[row['xy'] for row in outbound.get('trajectory',[]) if isinstance(row.get('xy'),list)] if outbound else []
            if len(xy)<2: continue
            ax.plot([p[0] for p in xy],[p[1] for p in xy],color=colors.get(layout),label=labels.get(layout,layout),lw=2,alpha=.9)
            ax.scatter([xy[0][0],xy[-1][0]],[xy[0][1],xy[-1][1]],color=colors.get(layout),s=25)
            plotted+=1
        if plotted!=2:
            plt.close(fig);return ''
        ax.set_xlabel('X / m');ax.set_ylabel('Y / m');ax.grid(alpha=.25);ax.set_aspect('equal',adjustable='datalim');ax.legend(prop=font)
        ax.set_title('两种布局去程的实际底盘轨迹',fontproperties=font)
        fig.tight_layout()
        path=self.batch/'T4_两布局实际轨迹.png'
        fig.savefig(path,bbox_inches='tight');plt.close(fig)
        return f'<figure><img src="{self.url(path)}" alt="两种布局实际轨迹"><figcaption>由逐物理步的底盘位置记录绘制；圆点为去程起点和终点。</figcaption></figure>'

    def whiteboard_timing(self,data,run):
        motion=data.get('whiteboard_motion') or {}
        handling=data.get('obstacle_handling') or {}
        start=motion.get('start_tick');done=motion.get('done_tick');robot=motion.get('robot_first_move_tick')
        dt=motion.get('simulation_dt_s')
        if not isinstance(start,int) or not isinstance(dt,(int,float)):
            return ''
        origin=start-1
        rows=[]
        for title,tick in [('移动前的计时零点',origin),('首个白板移动采样',start),('实际重查出现可行通路',handling.get('first_path_available_tick')),('模型允许恢复（调用期间仿真暂停）',handling.get('model_resume_completed_tick')),('小车实际启程（位移超过1毫米）',robot),('白板到达预定位置',done)]:
            if isinstance(tick,int):
                rows.append(f'<tr><td>{title}</td><td>{(tick-origin)*dt:.3f}秒</td><td>{tick}</td></tr>')
        early=((done-robot)*dt if isinstance(done,int) and isinstance(robot,int) else None)
        status=('小车在白板到位前'+f'{early:.4f}秒'+'已开始前进。' if isinstance(early,(int,float)) and early>0 else '当前记录没有证明小车早于白板到位启程。')
        speed_min=motion.get('actual_panel_x_speed_min_m_s');speed_max=motion.get('actual_panel_x_speed_max_m_s')
        speed=f'{speed_min:.6f}—{speed_max:.6f}' if isinstance(speed_min,(int,float)) and isinstance(speed_max,(int,float)) else '未记录'
        quantization=''
        entry=next((row for row in self.chat_manifest.get('entries',[]) if row.get('task')=='T5' and row.get('source_run') and Path(row['source_run']).resolve()==run.resolve()),{})
        alignment=entry.get('validation') or {}
        offset=alignment.get('resume_display_offset_sim_s')
        visible_tick=alignment.get('resume_visible_frame_tick',alignment.get('resume_display_frame_tick'))
        event_tick=alignment.get('route_clear_resume_tick',alignment.get('model_resume_tick'))
        if isinstance(offset,(int,float)) and isinstance(visible_tick,int):
            quantization='<p class="muted">界面回放中，恢复提示由原生物理步'+str(event_tick)+'对齐到源视频采样帧的物理步'+str(visible_tick)+'，显示'+('提前' if offset<0 else '滞后')+f'{abs(offset):.3f}仿真秒'+'；这属于帧级量化，实际小车启程仍按上表物理记录。白板移动段没有新增长停帧。</p>'
        return '<div class="timing"><h4>白板连续移动与小车恢复时序</h4><p>白板从原位连续移动，设定速度1米／秒；实际碰撞射线读回速度范围为'+speed+'米／秒。'+status+'</p><table><tr><th>实际事件</th><th>相对白板起动的仿真时间</th><th>物理步编号</th></tr>'+''.join(rows)+'</table><p class="muted">以首个移动物理步开始前为零点，按实际物理步长计算。模型请求期间双方仿真时钟冻结；后期聊天新增停帧也不计入上述运动时间。</p>'+quantization+'</div>'

    def case(self,task,run):
        data=read(run/'result.json')
        current_cup_revision=self.revision=='handles' and task in ('T1','T4','T5')
        if not data: raise ValueError('Missing actual result: '+str(run))
        state=str(data.get('status','')).lower()
        if state in ('running','initializing','pending','started'):
            raise ValueError('Do not finalize live case: '+str(run))
        ev=data.get('physics_evaluation') or {}
        passed=data.get('success') is True and ev.get('success') is True
        handle=data.get('handle_contact_evidence') or {}
        motion=data.get('whiteboard_motion') or {}
        if current_cup_revision:
            passed=passed and handle.get('passed') is True and bool(handle.get('actual_handle_colliders')) and handle.get('transport_ticks',0)>0 and isinstance(handle.get('transport_both_handle_contact_fraction'),(int,float)) and handle['transport_both_handle_contact_fraction']>=.95 and not handle.get('cup_body_contact_while_held')
        if task=='T3':
            passed=passed and ev.get('prepared_fixture') is False and ev.get('assembly_verified') is True
        else:
            passed=passed and data.get('hri_acceptance_passed') is True and data.get('model_calls',0)>0
            if task=='T1':
                passed=passed and (data.get('ownership_memory_probe') or {}).get('passed') is True
            if task=='T2':
                passed=passed and ev.get('expected_object')=='PenPink'
            if task=='T5':
                obstacle=data.get('obstacle_handling') or {}
                passed=passed and all(obstacle.get(k) is True for k in ('initial_blocked','wait_report_passed','rechecked_route_available','resume_passed'))
                if current_cup_revision:
                    speed_values=[motion.get('actual_panel_x_speed_min_m_s'),motion.get('actual_panel_x_speed_max_m_s')]
                    passed=passed and motion.get('all_physics_rays_observed') is True and motion.get('robot_started_before_whiteboard_finished') is True and all(isinstance(v,(int,float)) and abs(v-1.)<.01 for v in speed_values)
                else:
                    passed=passed and obstacle.get('physical_collider_relocation_verified') is True
        rows=[]
        if task=='T3':
            rows.extend([('从香蕉与空盘分离开始',ev.get('prepared_fixture') is False),('香蕉实际放入蓝盘并撤爪',ev.get('assembly_verified')),('搬盘途中香蕉保持盘内',ev.get('banana_inside_during_plate_transport'))])
        target=OBJECTS.get(ev.get('expected_object'),'目标物品')
        rows.extend([(target+'已真实离桌',ev.get('verified_held_lift')),('物品已在工位桌面放稳，夹爪撤开',ev.get('stable_released_in_original_D_for_two_sim_seconds'))])
        if current_cup_revision:
            coverage=handle.get('transport_both_handle_contact_fraction')
            coverage_text=f'（运输采样双指杯柄接触覆盖率{coverage*100:.1f}%）' if isinstance(coverage,(int,float)) else ''
            rows.insert(0,('原生杯柄碰撞体接触检查'+coverage_text,handle.get('passed')))
            rows.insert(1,('持杯时未记录夹指与杯身接触',not handle['cup_body_contact_while_held'] if 'cup_body_contact_while_held' in handle else None))
            release=data.get('handle_unthreading') or {}
            if 'remaining_force_contact_records' in release:
                rows.append(('放杯后确认夹指接触力已解除，再撤手',release['remaining_force_contact_records']==0))
            if task=='T5':
                rows.append(('白板连续移动的真实碰撞体逐步读回',motion.get('all_physics_rays_observed')))
                rows.append(('白板尚未到位，小车已实际启程',motion.get('robot_started_before_whiteboard_finished')))
        for key,label in [('hri_acceptance_passed','本项交互检查通过'),('memory_check_passed','“我的杯子”会话记忆通过'),('revision_check_passed','取物目标已按改口更新')]:
            if key in data:
                if key=='hri_acceptance_passed' and current_cup_revision and data.get('reused_hri_from'):
                    label='复用的初始取杯目标已确认'
                rows.insert(0,(label,data[key]))
        tilt=data.get('transport_every_tick_max_tilt_degrees')
        if isinstance(tilt,(int,float)) and str(ev.get('expected_object','')).startswith('Mug'):
            rows.append(('运输中杯身倾斜不超过10度（实测最大'+num(tilt)+'度）',tilt<=10))
        memory=data.get('ownership_memory_probe') or data.get('memory_probe')
        if isinstance(memory,dict): rows.insert(0,(('历史交互中的杯子归属记忆通过（本版复用）' if current_cup_revision and data.get('reused_hri_from') else '“我的杯子”会话记忆通过'),memory.get('passed')))
        if task=='T2' and isinstance(data.get('untargeted_yellow_final'),dict):
            rows.insert(0,('黄色荧光笔未被误取',data['untargeted_yellow_final'].get('untouched_within_5mm')))
        handling=data.get('obstacle_handling') or {}
        if isinstance(handling,dict):
            for key,label in [('initial_blocked','实际检查到白板挡路'),('wait_report_passed','机器人停下并请求协助'),('rechecked_route_available','移开白板后实际重查通路'),('resume_passed','模型决定继续执行')]:
                if key in handling: rows.insert(0,(label,handling[key]))
        checks=''.join('<li><span class="'+('ok' if value is True else 'bad')+'">'+('通过' if value is True else '未通过' if value is False else '未记录')+'</span>'+esc(label)+'</li>' for label,value in rows)
        events=self.events(run)
        responses=[x for x in events if x.get('kind',x.get('event'))=='codex_model_response']
        calls=first(data,('model_calls','model_call_count','model_request_count'))
        if calls is None and responses: calls=len(responses)
        wall=first(data,('wall_s_including_init','elapsed_s','wall_s','total_elapsed_s'))
        model_wait=sum(x['elapsed_s'] for x in responses if isinstance(x.get('elapsed_s'),(int,float))) if responses else None
        metrics=f'<div class="metrics"><div>实际耗时 <b>{num(wall,"秒")}</b></div><div>模型调用 <b>{num(calls,"次")}</b></div><div>模型累计等待 <b>{num(model_wait,"秒")}</b></div></div>'
        inherited_source=None;inherited_result={};inherited_calls=None
        if data.get('reused_hri_from'):
            candidate=Path(data['reused_hri_from'])
            inherited_source=candidate.parent if candidate.name=='result.json' else candidate
            allowed_source=inherited_source.resolve().is_relative_to(self.batch) or (self.previous_batch is not None and inherited_source.resolve().is_relative_to(self.previous_batch))
            if not allowed_source:
                raise ValueError('Inherited HRI source outside selected batch')
            if data.get('reused_hri_result_sha256') and sha(inherited_source/'result.json')!=data['reused_hri_result_sha256']:
                raise ValueError('Inherited HRI source hash differs from recorded source')
            inherited_result=read(inherited_source/'result.json')
            inherited_calls=inherited_result.get('model_calls')
            prior_wall=first(inherited_result,('wall_s_including_init','elapsed_s','wall_s','total_elapsed_s'))
            total_calls=data.get('model_calls_total_for_continued_task')
            if total_calls is None and isinstance(calls,int) and isinstance(inherited_calls,int):
                total_calls=calls+inherited_calls
            accumulated=wall+prior_wall if isinstance(wall,(int,float)) and isinstance(prior_wall,(int,float)) else None
            if not current_cup_revision:
                metrics=f'<div class="metrics"><div>本次执行耗时 <b>{num(wall,"秒")}</b></div><div>两次尝试耗时合计 <b>{num(accumulated,"秒")}</b></div><div>本次模型调用 <b>{num(calls,"次")}</b></div><div>含前次对话累计调用 <b>{num(total_calls,"次")}</b></div></div>'
        if current_cup_revision:
            metrics=f'<div class="metrics"><div>本修订执行耗时 <b>{num(wall,"秒")}</b></div><div>本修订新增模型请求 <b>{num(calls,"次")}</b></div><div>本修订模型等待 <b>{num(model_wait,"秒")}</b></div></div>'
        notes=data.get('report_notes_zh') or []
        if isinstance(notes,str): notes=[notes]
        if task=='T1' and any(row.get('elapsed_s',0)>300 for row in responses):
            notes.append('本项包含模型服务容量不足后的自动等待，已保留在总耗时与模型等待中；不是机器人连续运动了这些时间。')
        cache_hits=[]
        actual_asr_files=list((run/'model_control'/'dialogue').glob('*/asr_actual.json'))
        clearance_asr=run/'model_control'/'obstacle'/'clearance'/'asr_actual.json'
        if clearance_asr.is_file(): actual_asr_files.append(clearance_asr)
        moving_asr=run/'model_control'/'obstacle'/'moving_instruction'/'asr_actual.json'
        if moving_asr.is_file(): actual_asr_files.append(moving_asr)
        for asr in actual_asr_files:
            cached=read(asr)
            if cached.get('reused_actual_asr_cache'):
                cache_hits.append(asr)
        if inherited_source is not None:
            for asr in (inherited_source/'model_control'/'dialogue').glob('*/asr_actual.json'):
                if read(asr).get('reused_actual_asr_cache'):
                    cache_hits.append(asr)
        if cache_hits:
            notes.append(f'本项有{len(cache_hits)}条语音复用提前真实识别的转写，复用前按音频SHA-256校验。上列任务耗时不含这部分共享预转写准备，不能直接当作完整在线语音端到端耗时。')
        if task=='T3': notes.insert(0,'本项复用此前已经通过的完整任务记录，没有在本轮重新测试。起点在取物边柜，未包含从工位空载出发的路程。')
        if task=='T5': notes.insert(0,'白板由程序代替人移开；模型负责求助和恢复判断，场景人物没有自主搬动白板。')
        if inherited_source is not None:
            if current_cup_revision:
                notes.insert(0,'本修订重新执行杯柄抓取与交付，初始蓝杯请求沿用历史已确认的交互。上列耗时与模型请求只统计本修订运行，历史完整试验不与本修订重复合计；历史杯身抓取视频不作为本版完成证据。')
            elif task=='T2':
                notes.insert(0,'这是第二次物理尝试：前次已经完成真实语音澄清与黄改粉，但工位下放未成功。本次沿用已确认的粉色请求，重新初始化场景后再次完成整段取送；上方三轮取物对话来自前次，不计作本次新生成的对话。两次尝试耗时合计为两次进程运行时间之和，不含之间的修复间隔。')
            elif task=='T5':
                notes.insert(0,'这是重置场景后的第二次物理尝试。前次因观测记录间隔未通过检查；修复采样后，仅沿用已确认的初始取杯请求，本次重新进行模型求助、清障后的真实重查、模型恢复判断和取送。前次求助与恢复不当作本次新结果。累计模型调用包含前次实际消耗，耗时合计不含两次之间的修复间隔。')
        if data.get('report_story_zh'): notes.insert(0,data['report_story_zh'])
        notes_html=''.join('<p>'+esc(note)+'</p>' for note in notes)
        links=[]
        for name,label in [('result.json','完整结果'),('events.jsonl','动作与模型事件'),('model_control/events.jsonl','模型响应记录'),('handle_contact_records.json','杯柄接触原始记录'),('video_frame_ticks.json','原视频帧与实际物理步'),('whiteboard_motion_trace.json','白板和小车逐物理步轨迹'),('model_control/obstacle/dynamic_route_checks.json','移动中实际重查通路'),('model_control/obstacle/moving_instruction/asr_actual.json','本版人工条件语音实际转写'),('frozen_import_manifest.json','冻结来源校验'),('outbound_navigation.json','去程实际路线'),('navigation.json','实际导航轨迹')]:
            if (run/name).is_file(): links.append(self.link(run/name,label))
        for asr in cache_hits:
            links.append(self.link(asr,'缓存转写依据'))
        if inherited_source is not None:
            history_label='复用的历史交互来源' if current_cup_revision else '前次失败与原始对话来源'
            for name,label in [('result.json',history_label),('model_control/events.jsonl','历史实际模型请求记录')]:
                if (inherited_source/name).is_file(): links.append(self.link(inherited_source/name,label))
        layout=data.get('layout') or data.get('layout_id') or ''
        label='通过' if passed else '未完成'
        source_notice=''
        if inherited_source is not None:
            if current_cup_revision:
                source_notice='<p class="muted">初始取杯请求沿用历史确认；视频与杯柄抓取、交付结果为本修订新执行。'+('求助、重查和恢复在本次重新进行；白板由程序代替人移开。' if task=='T5' else '')+'</p>'
            elif task=='T2':
                source_notice='<p class="muted">沿用前次已确认的粉色请求；下列三轮对话来自前次，视频是重新初始化场景后的第二次物理执行。</p>'
            elif task=='T5':
                source_notice='<p class="muted">仅初始取杯请求沿用前次确认；本次重新实际求助、重查与恢复。白板由程序代替人移开，视频是重置场景后的第二次物理执行。</p>'
        elif task=='T3':
            source_notice='<p class="muted">此前已完成的任务记录，本轮冻结复用，没有重新测试。</p>'
        elif task=='T5':
            source_notice='<p class="muted">演示中的清障由程序代替人移动白板，机器人负责求助、重查和恢复取送。</p>'
        if task=='T2' and (run/'frozen_import_manifest.json').is_file():
            source_notice='<p class="muted">本项为此前已通过记录，原结果与视频按字节冻结复用，没有在杯柄修改轮重新测试。</p>'+source_notice
        call_details=describe_model_calls(self,task,run,data,inherited_source)
        timing=self.whiteboard_timing(data,run) if task=='T5' and motion else ''
        content=f'<div class="case"><h3>{esc(layout) if layout else "实际执行"} <span class="{"ok" if passed else "bad"}">{label}</span></h3>{source_notice}{self.dialogue(data)}<ul class="checks">{checks}</ul>{metrics}{call_details}{timing}{self.video(run,data)}{self.pictures(run,data)}{notes_html}<details><summary>查看原始记录</summary><p>{" · ".join(links)}</p></details></div>'
        return content,passed,wall,calls


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--selection',type=Path,required=True)
    parser.add_argument('--t3-source',type=Path,default=Path(r'D:\Robotics_CA3_IsaacSim\t3_completion_20261112\model_1794451373697088300'))
    parser.add_argument('--reuse-t2',type=Path)
    parser.add_argument('--previous-batch',type=Path)
    parser.add_argument('--revision',choices=['handles'])
    parser.add_argument('--require-chat','--require-presentations',dest='require_chat',action='store_true')
    parser.add_argument('--presentation',choices=['chat','operator-panel'],default='chat')
    parser.add_argument('--media-manifest',type=Path)
    args=parser.parse_args()
    if args.presentation=='operator-panel' and args.media_manifest is None:
        raise ValueError('Operator-panel output requires its explicit final media manifest')
    batch=args.batch.resolve(strict=True)
    protected={}
    if args.presentation=='operator-panel':
        for name in ('五项任务完整测试报告_杯柄抓取与连续白板版.html','五项任务完整测试报告_杯柄抓取与连续白板版_含全部视频.zip','complete_report_validation.json'):
            if (batch/name).is_file(): protected[name]=sha(batch/name)
    selection=read(args.selection)
    imported=freeze_t3(args.t3_source.resolve(strict=True),batch)
    selection['T3']=[str(imported)]
    frozen_tasks={'T3'}
    if args.reuse_t2:
        selection['T2']=[str(freeze_task(args.reuse_t2.resolve(strict=True),batch,'T2'))]
        frozen_tasks.add('T2')
    builder=Builder(batch,args.previous_batch,args.revision,args.presentation,args.media_manifest)
    if args.revision=='handles':
        builder.output=batch/'五项任务完整测试报告_杯柄抓取与连续白板版.html'
    if args.presentation=='operator-panel':
        builder.output=batch/'五项任务完整测试报告_操作面板版.html'
    sections=[];summary=[];all_pass=True
    for task,(title,instruction,goal) in TASKS.items():
        if args.revision=='handles' and task=='T5':
            instruction='“请把蓝色杯子送到我桌边。”；求助后给出路通即可继续的条件指令。'
            goal='白板从原位以1米／秒连续移开。机器人先停下求助；实际重查已有可行通路时便恢复前进，不等待白板到达预定位置，再完成杯柄取杯与工位交付。'
        paths=selection.get(task,[])
        if isinstance(paths,str): paths=[paths]
        required=2 if task=='T4' else 1
        if len(paths)!=required:
            raise ValueError(f'{task} requires {required} completed selected runs')
        if task=='T4':
            layouts={read((Path(entry) if Path(entry).is_absolute() else batch/entry)/'result.json').get('layout') for entry in paths}
            if layouts!={'L01','L02'}:
                raise ValueError('T4 requires actual L01 and L02 results')
        blocks=[];passed=True;selected_runs=[]
        for entry in paths:
            run=Path(entry)
            if not run.is_absolute(): run=batch/run
            run=run.resolve(strict=True)
            selected_runs.append(run)
            if not run.is_relative_to(batch): raise ValueError('Selected run outside batch')
            block,case_pass,wall,calls=builder.case(task,run)
            blocks.append(block);passed &= case_pass
        if task=='T4':
            blocks.insert(0,builder.compare_routes(selected_runs))
        all_pass &= passed
        summary.append(f'<tr><td><a href="#{task}">{task[1:]}. {esc(title)}</a></td><td class="{"ok" if passed else "bad"}">{"已完成" if passed else "未全部完成"}</td><td>{"历史已完成记录，冻结复用" if task in frozen_tasks else "两种布局分别完成" if task=="T4" and passed else "本版实际执行" if args.revision else "本轮实际执行"}</td></tr>')
        sections.append(f'<section id="{task}"><h2>{task[1:]}. {esc(title)}</h2><p><b>任务指令：</b>{esc(instruction)}</p><p>{esc(goal)}</p>{"".join(blocks)}</section>')
    expected_role='operator_panel_reconstruction' if args.presentation=='operator-panel' else 'english_chat_reconstruction'
    if args.require_chat and (sum(row.get('displayed') is True for row in builder.media_checks)!=6 or any(row.get('displayed') is True and row.get('role')!=expected_role for row in builder.media_checks)):
        raise ValueError('All six selected videos require matching English chat replays')
    lead='五项任务均已完成' if all_pass else '五项任务的实际执行记录'
    report_title='工位取物项目：五项任务完整测试报告'+('（杯柄抓取与连续白板版）' if args.revision=='handles' else '')
    if args.presentation=='operator-panel': report_title='工位取物项目：五项任务完整测试报告（操作面板版）'
    source_intro=('本版更新取杯、两种绕障布局和白板任务，所有杯子均从杯柄夹取；白板按每秒1米连续移动。荧光笔与香蕉装盘复用此前通过记录。' if args.revision=='handles' else '任务3复用此前通过记录，其余任务为后续执行；')+'这些是调试后的任务演示，不合并计算同一轮成功率。'
    initial_setup=('<p>杯柄轮在测试前将蓝杯摆到取物桌前沿、杯柄朝外，蓝杯原几何与碰撞保持；这是初始化布置，不计作机器人搬杯动作。荧光笔和香蕉装盘的冻结记录保留其原背景杯位置，各任务的杯子初态并非完全相同。</p>' if args.revision=='handles' else '')
    shared_preparation=''
    cached_files=sorted((batch/'asr_cache').glob('*.json'))
    cached_records=[read(path) for path in cached_files]
    elapsed=[row['asr_elapsed_s'] for row in cached_records if isinstance(row.get('asr_elapsed_s'),(int,float))]
    if cached_files and len(elapsed)==len(cached_files):
        sources=' · '.join(builder.link(path,path.stem) for path in cached_files)
        shared_preparation=f'<section><h2>共享语音准备</h2><p>提前真实识别了{len(cached_files)}条合成语音，识别计算累计{sum(elapsed):.2f}秒；没有共享模型首次加载的总时长记录。后续仅在音频哈希一致时复用，具体命中见各任务。没有命中的语音仍在任务中实际识别，这部分耗时不能混为统一的在线语音端到端比较。</p><details><summary>原始转写和耗时</summary><p>{sources}</p></details></section>'
    style='''body{font:16px/1.75 "Microsoft YaHei",sans-serif;color:#223444;background:#f1f5f8;margin:0}main{max-width:1100px;margin:auto;padding:24px 18px 50px}section,.lead{background:white;padding:22px;border:1px solid #dbe5eb;border-radius:12px;margin:18px 0}h1{font-size:29px}h2{font-size:23px}h3{font-size:18px}.lead{border-left:5px solid #1b8876}.ok{color:#15734f}.bad{color:#a7482d}.checks{padding:0;list-style:none}.checks li{padding:6px 0;border-bottom:1px solid #e9eef2}.checks span{display:inline-block;min-width:80px;font-weight:bold}.metrics{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.metrics div{padding:10px;background:#edf4f7}video{width:100%;max-height:650px;background:#111}.figures{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:15px;margin:20px 0}figure{margin:0}img{width:100%}figcaption,.muted,details{font-size:13px;color:#5c6e7b}table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #dbe5eb;padding:8px;text-align:left}a{color:#076e93}.scroll{overflow:auto}.dialogue{background:#f4f8fa;padding:8px 14px}.model-calls{font-size:15px;margin:15px 0;padding:12px;background:#f5f8fa;border-radius:8px}.model-calls summary{cursor:pointer;font-weight:bold}.model-calls li{margin:12px 0}.model-calls p{margin:5px 0}.model-calls details{font-size:14px}.case+.case{border-top:2px solid #dbe5eb;margin-top:25px;padding-top:10px}'''
    if args.presentation=='operator-panel': style+='video{max-height:900px}'
    doc=f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{report_title}</title><style>{style}</style></head><body><main><h1>{report_title}</h1><div class="lead"><p><b>{lead}</b></p><p>逐项展示输入、真实抓取与交付结果，以及完整过程录像。{source_intro}</p></div><section><h2>完成情况</h2><div class="scroll"><table><tr><th>任务</th><th>实际结果</th><th>记录来源</th></tr>{''.join(summary)}</table></div></section>{''.join(sections)}{shared_preparation}<section><h2>执行方式与适用范围</h2>{initial_setup}<p>采用本机Codex的gpt-6-astra（medium）进行交互、顶层任务决策和结果确认，已标定的低层技能负责几何闭环动作与导航。几何技能使用仿真器的物体位置和碰撞信息；这与原版Show-Harness逐步视觉控制不同，不能作为原版方法的复现成绩。</p><p>语音输入采用预制中文合成音频，经真实本地语音识别处理；没有使用现场麦克风。模型调用数是应用层请求数，底层服务可能自动重试；实际任务耗时保留这些等待。载物后真实夹持、碰撞和工位交付由物理记录验证，工程准备不计为模型成功。</p><p>沿用空载2.0米／秒、载物0.5米／秒的速度配置，转弯与停靠降速。当前导航采用平面关节仿真，不包含车轮与地面动力学；空载2.0米／秒属于仿真扩展，超过Ridgeback原型1.1米／秒的实机规格。未在某任务实际执行的速度不当作该任务实测结果。</p></section></main></body></html>'''
    builder.output.write_text(doc,'utf8')
    class References(HTMLParser):
        def handle_starttag(self,tag,attrs):
            for key,value in attrs:
                if key in ('href','src','poster') and not value.startswith(('http:','https:','#')):
                    if not (batch/unquote(value)).is_file(): raise FileNotFoundError(value)
    References().feed(doc)
    validation={'all_selected_pass':all_pass,'output':str(builder.output),'unique_referenced_files':len(builder.files),'videos':builder.media_checks,'task_selection':selection}
    if protected:
        unchanged={name:sha(batch/name)==digest for name,digest in protected.items()}
        if not all(unchanged.values()): raise RuntimeError('A protected previous report artifact changed')
        validation['preserved_previous_report_sha256']=protected
        validation['previous_report_artifacts_unchanged']=unchanged
    check_path=batch/('operator_panel_report_validation.json' if args.presentation=='operator-panel' else 'complete_report_validation.json')
    check_path.write_text(json.dumps(validation,ensure_ascii=False,indent=2),'utf8')
    package=batch/('五项任务完整测试报告_操作面板版_含全部视频.zip' if args.presentation=='operator-panel' else '五项任务完整测试报告_杯柄抓取与连续白板版_含全部视频.zip' if args.revision=='handles' else '五项任务完整测试报告_含全部视频.zip')
    with ZipFile(package,'w',ZIP_DEFLATED) as archive:
        for path in sorted(builder.files|{builder.output,check_path}):
            archive.write(path,path.relative_to(batch).as_posix())
    with ZipFile(package) as archive:
        if archive.testzip() is not None: raise RuntimeError('Package integrity failure')
    print(json.dumps({'output':str(builder.output),'package':str(package),'package_bytes':package.stat().st_size,'all_pass':all_pass,'video_count':sum(row.get('displayed') is True for row in builder.media_checks),'validated_media_count':len(builder.media_checks)},ensure_ascii=False))


if __name__=='__main__':
    main()
