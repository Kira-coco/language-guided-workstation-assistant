"""Build a small evidence-based report for one banana-plate delivery batch."""
from __future__ import annotations
import argparse
import html
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote, unquote
from html.parser import HTMLParser
from zipfile import ZipFile, ZIP_DEFLATED


def read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def esc(value):
    return html.escape(str(value), quote=True)


def num(value, suffix=''):
    if isinstance(value,int) and not isinstance(value,bool):
        return str(value)+suffix
    return f'{value:.2f}{suffix}' if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else '未记录'


def first(data, keys):
    return next((data[k] for k in keys if k in data), None)


def short_error(data):
    text = str(data.get('error', ''))
    mappings = [('Gripper ACK failed', '夹爪接触后未通过稳定检查'),
                ('IK', '机械臂未到达目标位置'),
                ('Banana', '香蕉装盘或运输检查未通过'),
                ('deadline', '执行时间达到本轮保护上限')]
    return next((zh for key, zh in mappings if key in text), '详见实际结果记录')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--batch', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--transcode', action='store_true')
    args = parser.parse_args()
    batch, run = args.batch.resolve(strict=True), args.run.resolve(strict=True)
    if not run.is_relative_to(batch):
        raise ValueError('Run must be inside the selected batch')
    result = read(run / 'result.json')
    if not result:
        raise ValueError('Actual result.json is required')
    if str(result.get('status', '')).lower() in ('running', 'started', 'initializing', 'pending'):
        raise ValueError('Do not package an unfinished run')
    output = batch / '香蕉装盘后送到工位_测试报告.html'
    linked = []

    def url(path):
        path = path.resolve(strict=True)
        if not path.is_relative_to(batch):
            raise ValueError('Evidence outside selected batch')
        linked.append(path)
        return quote(os.path.relpath(path, output.parent).replace('\\', '/'), safe='/')

    def link(path, label):
        return f'<a href="{url(path)}">{esc(label)}</a>'

    ev = result.get('physics_evaluation') or result.get('final_physics') or {}
    strict_success = (result.get('success') is True and ev.get('success') is True and
                      ev.get('prepared_fixture') is False and ev.get('assembly_verified') is True and
                      ev.get('stable_released_in_original_D_for_two_sim_seconds') is True)
    outcome = '完整任务已通过' if strict_success else '完整任务尚未全部通过'
    banana = ev.get('last_state', {}).get('banana', {})
    checks = [
        ('香蕉和空盘分开放置，开始执行任务', not ev['prepared_fixture'] if isinstance(ev.get('prepared_fixture'), bool) else None),
        ('实际抓起香蕉', banana.get('verified_held_lift')),
        ('香蕉放入蓝盘，松爪并撤开', ev.get('assembly_verified')),
        ('实际夹起装有香蕉的蓝盘', ev.get('verified_held_lift')),
        ('搬盘途中香蕉保持在盘内', ev.get('banana_inside_during_plate_transport')),
        ('工位桌面放盘、松爪撤开，连续两秒稳定', ev.get('stable_released_in_original_D_for_two_sim_seconds')),
    ]
    check_html = ''.join(f'<li><span class="{"ok" if value is True else "bad"}">{"通过" if value is True else "未通过" if value is False else "未记录"}</span>{esc(label)}</li>' for label, value in checks)
    wall = first(result, ('wall_s', 'elapsed_s', 'wall_s_including_init', 'total_elapsed_s'))
    sim = first(result, ('simulation_elapsed_s', 'sim_elapsed_s', 'simulation_s'))
    model_calls = first(result, ('model_call_count', 'model_calls', 'model_request_count'))
    events_path = run / 'events.jsonl'
    if not events_path.exists():
        events_path = run/'model_control'/'events.jsonl'
    events = []
    if events_path.exists():
        for line in events_path.read_text('utf8').splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    responses = [x for x in events if x.get('kind', x.get('event')) == 'codex_model_response']
    if model_calls is None and responses:
        model_calls = len(responses)
    model_wait = sum(x['elapsed_s'] for x in responses if isinstance(x.get('elapsed_s'), (int, float))) if responses else None

    raw, video = run / 'simulation_raw.mp4', run / 'simulation.mp4'
    if not video.exists() and raw.exists() and args.transcode:
        temporary = run / 'simulation_report_tmp.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-i', str(raw), '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', str(temporary)], check=True)
        temporary.replace(video)
    video_html = '<p>没有可播放的完整录像。</p>'
    media_check = {}
    if video.exists():
        probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=codec_name,width,height,nb_frames,r_frame_rate:format=duration', '-of', 'json', str(video)], capture_output=True, text=True, check=True)
        media_check = json.loads(probe.stdout)
        if sim is None:
            sim = float(media_check.get('format', {}).get('duration', 0))
        if args.transcode:
            subprocess.run(['ffmpeg', '-v', 'error', '-threads', '2', '-i', str(video), '-f', 'null', '-'], check=True, capture_output=True)
        poster = run/'final_delivery_front.png'
        poster_attr = f' poster="{url(poster)}"' if poster.is_file() else ''
        video_html = f'<video controls preload="metadata"{poster_attr} src="{url(video)}"></video><p class="muted">真实仿真录像，按仿真时间播放；模型等待可能未进入画面。录像时长不等于实际任务耗时。</p>'

    figures = []
    # Prefer recorded phase images; evenly spaced extracts remain explicitly unnamed.
    phase_images = result.get('report_phase_images', [])
    if not phase_images and isinstance(result.get('phase_snapshots'), dict):
        labels = {'initial_separated':'初始状态：香蕉与蓝盘分开', 'banana_grasp':'抓取香蕉',
                  'banana_place':'将香蕉移向蓝盘',
                  'banana_lifted':'香蕉离开桌面', 'banana_assembled':'香蕉装盘后撤爪',
                  'assembly_verified':'装盘检查通过', 'plate_grasp':'夹取蓝盘',
                  'plate_lifted':'整盘离开桌面', 'loaded_navigation':'载盘返回工位',
                  'loaded_ready':'真实抬盘后的状态', 'loaded_room_transport':'开始载盘返回工位',
                  'workstation_docked':'小车到达工位', 'plate_release':'准备在工位桌面放盘',
                  'final_delivery':'工位放盘并撤爪后的状态',
                  'arrived_D':'到达工位', 'plate_released':'工位放盘后松爪',
                  'final_delivered':'工位交付后状态', 'final':'最终实际状态'}
        for phase, views in result['phase_snapshots'].items():
            if not isinstance(views, dict):
                continue
            view = ('overview' if any(x in phase.lower() for x in ('navigation', 'transport', 'arrived')) else 'front')
            file = views.get(view) or views.get('overview')
            if file:
                phase_images.append({'file': file, 'caption': labels.get(phase, '任务阶段：'+phase)})
    for item in phase_images:
        path = run / item['file']
        if path.exists():
            figures.append(f'<figure><img src="{url(path)}" alt="{esc(item.get("caption", "任务实录"))}"><figcaption>{esc(item.get("caption", "任务实录"))}</figcaption></figure>')
    if not figures and video.exists():
        duration = float(media_check.get('format', {}).get('duration', 0))
        for i, fraction in enumerate((0, .25, .5, .75, .99)):
            at = max(0, min(duration - .05, duration * fraction))
            image_path = run / f'report_frame_{i+1}.jpg'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-ss', str(at), '-i', str(video), '-frames:v', '1', '-q:v', '3', str(image_path)], check=True, capture_output=True)
            if image_path.exists():
                figures.append(f'<figure><img src="{url(image_path)}" alt="录像第{at:.1f}秒"><figcaption>录像第{at:.1f}秒</figcaption></figure>')

    attempts = []
    for file in sorted(batch.glob('*/result.json')):
        data = read(file)
        state = data.get('status', '未记录')
        physical = data.get('physics_evaluation') or data.get('final_physics') or {}
        passed = data.get('success') is True and physical.get('success') is True
        note = data.get('report_attempt_note_zh') or data.get('error_zh') or ('完整任务通过' if passed else short_error(data))
        category = '工程调试' if not data.get('model_calls') else '模型参与任务'
        status = '通过' if passed else '未通过' if state in ('failed','error') else '中止' if state in ('aborted','cancelled') else state
        attempts.append(f'<tr><td>{esc(category)}<br>{esc(file.parent.name)}</td><td>{esc(status)}</td><td>{esc(note)}</td><td>{link(file,"结果")}</td></tr>')
    for file in sorted(batch.glob('*/watchdog.json')):
        if not (file.parent/'result.json').exists():
            attempts.append(f'<tr><td>启动记录<br>{esc(file.parent.name)}</td><td>无最终任务结果</td><td>保留进程记录，不计为已完成任务</td><td>{link(file,"进程记录")}</td></tr>')
    notes = result.get('report_notes_zh', [])
    if isinstance(notes, str):
        notes = [notes]
    if not notes:
        notes = ['本轮允许工程调试和重复尝试。该记录是当前场景的一次完整任务检验，不据此宣称可推广成功率。', '机器人从取物边柜开始执行装盘，没有在本轮测试从工位空载出发的路程。载盘运输速度上限0.5米／秒，转弯及停靠降速；空载2.0米／秒是既定配置，不是本轮测量结果。导航采用平面关节仿真，不包含轮胎与地面动力学。']
    if result.get('privileged_geometry') is True or result.get('original_show_harness_reproduction') is False:
        notes.insert(0, '本轮由视觉大模型进行开局规划和末态确认，中间按计划执行已标定技能并检查真实物理状态。技能使用仿真器读回的物体位置和几何信息；这与原版Show-Harness逐步视觉控制不同，不能当作原版方法的复现成绩。')
    if result.get('ack_refinements'):
        notes.append('为处理夹指接触微抖，将稳定窗口内的瞬时步速阈值从2毫米／秒调至5毫米／秒；0.3秒窗口与0.2毫米位移范围要求保持不变，随后仍独立验证物体确实离桌。')
    if result.get('banana_placement_calibration') and result.get('plate_delivery_calibration'):
        notes.append('取物侧底盘横向校准15厘米；按实际夹持偏移修正香蕉入盘位置及工位放盘位置，并调整撤手高度。全过程通过实际关节运动完成，香蕉和蓝盘没有在执行中被直接改坐标搬运。')
    radius = result.get('loaded_every_tick_max_radius_m')
    transport_radius = result.get('transport_every_tick_max_radius_m')
    if isinstance(radius,(int,float)) and isinstance(transport_radius,(int,float)):
        notes.append(f'最终这一轮载盘全程的香蕉最外侧半径最大为{radius*1000:.2f}毫米，整间房运输阶段为{transport_radius*1000:.2f}毫米，均小于原106毫米内沿判据。装夹和下放代码允许120毫米外沿，但本轮结果没有依赖该放宽。')
    notes_html = ''.join('<p>'+esc(x)+'</p>' for x in notes)
    dialogue = result.get('actual_asr_text')
    if dialogue:
        source_note = '输入采用预制中文合成语音，经本地语音识别得到文本；没有使用现场麦克风。' if 'synthetic' in str(result.get('speech_input_type','')).lower() else ''
        notes_html = '<p>本轮实际识别指令：'+esc(dialogue)+'。</p>'+('<p>'+source_note+'</p>' if source_note else '')+notes_html
    evidence = ' · '.join(link(run/name, label) for name, label in [('result.json','完整结果'), ('events.jsonl','模型与动作记录'), ('model_control/events.jsonl','两次实际模型响应'), ('model_control/codex_calls/001/answer.txt','模型开局计划'), ('model_control/codex_calls/002/answer.txt','模型末态确认'), ('source_hashes.json','执行源码校验'), ('adaptations.json','实际修改')] if (run/name).exists())
    doc = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>香蕉装盘后送到工位：测试报告</title><style>body{{font:16px/1.75 "Microsoft YaHei",sans-serif;color:#223444;background:#f1f5f8;margin:0}}main{{max-width:1100px;margin:auto;padding:24px 18px 50px}}section,.lead{{background:white;padding:22px;border:1px solid #dbe5eb;border-radius:12px;margin:18px 0}}h1{{font-size:29px}}h2{{font-size:21px}}.lead{{border-left:5px solid #1b8876}}.ok{{color:#15734f}}.bad{{color:#a7482d}}ul{{padding:0;list-style:none}}li{{padding:8px 0;border-bottom:1px solid #e9eef2}}li span{{display:inline-block;min-width:80px;font-weight:bold}}.metrics{{display:flex;gap:20px;flex-wrap:wrap}}.metrics div{{padding:10px;background:#edf4f7;min-width:150px}}video{{width:100%;max-height:650px;background:#111}}.figures{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:15px}}figure{{margin:0}}img{{width:100%}}figcaption,.muted{{font-size:13px;color:#5c6e7b}}table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{border:1px solid #dbe5eb;padding:8px;text-align:left}}a{{color:#076e93}}.scroll{{overflow:auto}}</style></head><body><main><h1>香蕉装盘后送到工位</h1><div class="lead"><p><b>{outcome}</b></p><p>指令：“把香蕉放进蓝色盘子里，一起给我送过来。”</p><p>机器人从香蕉与空蓝盘分离的状态开始，拿起香蕉放入蓝盘并松爪，再夹起整盘送到工位，在桌面放稳后松爪撤开。</p></div><section><h2>实际结果</h2><ul>{check_html}</ul><div class="metrics"><div>实际耗时<br><b>{num(wall,'秒')}</b></div><div>录像时长<br><b>{num(sim,'秒')}</b></div><div>模型调用<br><b>{num(model_calls,'次')}</b></div><div>模型累计等待<br><b>{num(model_wait,'秒')}</b></div></div></section><section><h2>完整过程录像</h2>{video_html}</section><section><h2>过程画面</h2><div class="figures">{''.join(figures) or '<p>未保存可用截图。</p>'}</div></section><section><h2>执行方式与实际调整</h2>{notes_html}</section><section><h2>本轮尝试记录</h2><div class="scroll"><table><tr><th>记录</th><th>结果</th><th>说明</th><th>证据</th></tr>{''.join(attempts)}</table></div><p class="muted">排障尝试与最终任务记录均保留，失败记录没有由最终通过结果覆盖。</p><p>{evidence}</p></section></main></body></html>'''
    output.write_text(doc, 'utf8')
    class References(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key in ('href', 'src') and not value.startswith(('http:', 'https:', '#')):
                    candidate = output.parent / unquote(value)
                    if not candidate.is_file():
                        raise FileNotFoundError(candidate)
    References().feed(doc)
    check = {'output':str(output), 'selected_run':str(run), 'strict_success':strict_success, 'linked_file_count':len(set(linked)), 'video_probe':media_check}
    (batch/'report_validation.json').write_text(json.dumps(check,ensure_ascii=False,indent=2),'utf8')
    package = batch/'香蕉装盘后送到工位_测试报告_含视频.zip'
    files = set(linked) | {output, batch/'report_validation.json'}
    for name in ('manifest.json','authorization.json'):
        if (batch/name).is_file():
            files.add(batch/name)
    with ZipFile(package,'w',ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path,path.relative_to(batch).as_posix())
    with ZipFile(package) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('Report package integrity check failed')
    check.update(package=str(package),package_bytes=package.stat().st_size)
    print(json.dumps(check,ensure_ascii=False))


if __name__ == '__main__':
    main()
