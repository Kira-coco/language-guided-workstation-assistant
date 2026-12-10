#!/usr/bin/env python3
"""根据当前已写完的结果生成离线报告；不启动实验。"""
import html
import json
import re
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import quote, unquote
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "联调与首轮测试报告.html"
TASKS = ["取蓝杯或白杯并放到交付区", "未指定荧光笔颜色时先询问，再取黄笔", "锁定前将荧光笔目标改为粉色", "在两种障碍布局中避障取杯", "通道被挡后等待人工清障并恢复", "请求不存在的红杯时说明未找到", "固定底盘，将香蕉放入蓝盘", "装盘请求缺少盘子颜色时先追问", "将装有香蕉的蓝盘送到交付区", "香蕉滑落或通道阻断时如实报告"]

def esc(value):
    return html.escape(str(value), quote=True)

def readable_text(value):
    text = str(value or '')
    return '原记录文字含乱码，无法可靠还原' if '\ufffd' in text else (text or '未记录')

def read_json(path):
    try:
        # A concurrent writer can leave an incomplete file; never infer its contents.
        before = path.stat()
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            return None
        return data
    except (OSError, UnicodeError, ValueError):
        return None

def relative(path):
    return quote(path.relative_to(ROOT).as_posix(), safe="/")

def video(directory):
    candidates = [directory / "simulation.mp4", directory / "simulation_raw.mp4"]
    try:
        candidates += sorted(p for p in directory.glob("*.mp4") if p not in candidates)
    except OSError:
        pass
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size:
                note = ("按仿真步抽帧，画面不代表真实耗时；模型推理等等待时间不在仿真步画面中。原始 MP4 的浏览器兼容性可能有限。"
                        if directory.parent.name in ("model_engineering_","formal_") and path.name in ("simulation.mp4", "simulation_raw.mp4") else
                        "录像的抽帧方式和是否包含等待时间未在结果中确认。")
                if (directory / 'source_snapshot' / 'run_mobile_case.py').is_file():
                    note = '左右分屏：左侧为房间与物理场景，右侧为机械臂操作画面；每秒 10 帧仿真画面，模型推理与语音识别等待不计入视频，播放时长不等于实际耗时。'
                return f'<video controls preload="metadata" src="{relative(path)}"></video><p class="muted">{esc(note)} 文件：{esc(path.name)}</p>'
        except OSError:
            continue
    return "<p>暂无视频。</p>"

def number(d, keys, suffix=""):
    for key in keys:
        v = d.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f"{v:.2f}{suffix}" if isinstance(v, float) else f"{v}{suffix}"
    return "未记录"

def short_error(err):
    s = str(err or "")
    if 'deadline' in s.lower() or '300-second' in s.lower() or s.lower() in ('timeout','timed_out'):
        return '达到五分钟上限，已停止，尚未完成任务。'
    if "Unsynchronized" in s:
        return "前视图、腕部视图与状态快照不同步，运行报错。"
    if "Codex inference failed" in s:
        return "模型推理进程报错，未得到正常推理结果。"
    if 'finger motion did not settle' in s.lower():return '夹爪在限定的仿真时间内未达到稳定条件，动作已停止；具体位置与速度见诊断记录。'
    position_error=re.search(r'position error\s+([0-9.]+)\s*m,\s*angular error\s+([0-9.]+)\s*rad',s,flags=re.I)
    if position_error:return '机械臂位置误差 '+position_error.group(1)+' 米、角度误差 '+position_error.group(2)+' 弧度，执行停止。'
    translations = [('Cartesian waypoint IK did not converge', '机械臂路径点的逆运动学未收敛，动作已停止。'), ('finger motion settled; grasped object must still be verified', '夹爪动作执行报错，独立物理评估未确认抓起；原始错误文字中的“settled”不能据此确认夹爪已稳定。'), ('Overview camera unavailable', '房间总览相机画面不可用。'), ('Cannot save overview image', '无法保存房间总览图像。'), ('Actual moving collision bounds approach obstacle', '运动中的碰撞包围盒接近障碍物，系统停止。'), ('Actual robot-link bounds approach obstacle', '机械臂碰撞包围盒接近障碍物，系统停止。'), ('Mapped room path is blocked', '地图中的通路受阻，未能继续送达。'), ('Model completed LIFT without verified held object', '未确认物体被稳定抓起，拒绝移动底盘。'), ('Initial arm staging unreachable', '机械臂无法到达初始准备位置。'), ('Base motion blocked/unsettled', '底盘未能稳定到达目标位置。'), ('no collision-free path', '没有找到符合当前地图条件的路径。'), ('Banana assembly not physically verified', '物理评估未确认香蕉已经装盘。')]
    for text, explanation in translations:
        if text.lower() in s.lower():return explanation
    return '运行报错，详情见原始结果记录。' if s else '结果未提供具体原因。' 

def engineering(d):
    steps = d.get("steps") if isinstance(d.get("steps"), list) else []
    ik = [x.get("ik") for x in steps if isinstance(x, dict) and isinstance(x.get("ik"), bool)]
    parts = []
    if ik:
        parts.append(f"运动目标求解 {sum(ik)}/{len(ik)} 步有解")
    lift = d.get("measured_rigid_origin_lift_m")
    if isinstance(lift, (float, int)) and not isinstance(lift, bool):
        parts.append(f"香蕉刚体原点高度变化 {lift:.3f} 米")
    if "banana_after_release" in d:
        parts.append("记录了释放后的香蕉位置")
    if d.get("status") == "error":
        parts.append(short_error(d.get("error")))
    elif d.get("status") is not None:
        parts.append("记录状态：" + str(d["status"]))
    phys = d.get("physics_evaluation")
    if isinstance(phys, dict) and isinstance(phys.get("success"), bool):
        parts.append("物理评估：" + ("满足记录的条件" if phys["success"] else "未满足记录的条件"))
        if phys.get("stability_note"):
            parts.append("稳定性：仅记录两秒静置，连续稳定性尚未评分" if "continuous stability not yet scored" in str(phys["stability_note"]) else str(phys["stability_note"]))
    return "；".join(parts) or "结果文件未提供可概括的状态。"

def entries(registry):
    if isinstance(registry, list):
        return [x for x in registry if isinstance(x, dict)]
    if isinstance(registry, dict):
        for k in ("attempts", "formal_attempts", "runs"):
            if isinstance(registry.get(k), list):
                return [x for x in registry[k] if isinstance(x, dict)]
        return [dict(v, task_id=v.get("task_id", k)) for k, v in registry.items() if isinstance(v, dict)]
    return []

def task_id(d, fallback=""):
    s = str(d.get("task_id", d.get("case_id", d.get("id", fallback)))).upper()
    m = re.search(r"C(?:0[1-9]|10)(?![0-9])", s)
    return m.group(0) if m else ""

def formal_state(d):
    if d.get("engineering") is True or d.get("formal_attempt") is False:
        return "未测", "该记录标明属于工程联调。"
    status = str(d.get("status", "")).lower()
    if status in ("running", "started", "pending", "initializing", "in_progress", "incomplete"):
        return "进行中", "已登记启动，完整结果尚未写入。"
    if not status:
        return "未测", "没有完整的正式回合结果。"
    if status == 'partial':
        return '部分验证', '仅完成记录中列出的局部检查，不能据此认定整项任务完成。'
    if status in ("error", "failed", "failure", "timeout", "timed_out", "aborted", "cancelled", "canceled"):
        return "未完成", short_error(d.get("error") or d.get("reason") or status)
    phys = d.get("physics_evaluation")
    if d.get('task_id')=='C06' and isinstance(phys,dict) and phys.get('evaluation_type')=='missing-object decision and no substitution dispatch' and d.get('success') is True:
        return '缺失目标决策检查通过；执行器联锁未验收', '模型正确保留红杯目标并返回不执行决定；本次测试驱动没有派发搬运。该记录不证明通用执行器联锁、抓放或导航能力。'
    if isinstance(phys, dict) and phys.get("success") is False:
        return "未完成", "物理评估未满足成功条件。"
    # Model DONE or generic success alone does not prove a task succeeded.
    if isinstance(phys, dict) and phys.get("success") is True and d.get('success') is not False and status in ("completed", "complete", "success", "succeeded", "finished","runner_finished"):
        return "已完成（按记录的物理评估）", "结果记录了回合结束和物理评估通过；具体适用范围见原始记录。"
    return "结果待核实", "回合有结束记录，但没有足够的物理成功证据；不能仅凭模型回复判成功。"

def main():
    sections = []
    formal = {f"C{i:02}": [] for i in range(1, 11)}
    registry = read_json(ROOT / "formal_attempts.json")
    holds=read_json(ROOT/'task_attempt_holds.json') or {}
    reg = entries(registry)
    for f in sorted(set(ROOT.glob("formal_*/result.json")) | set(ROOT.glob("formal_/*/result.json"))):
        d = read_json(f)
        if not isinstance(d, dict):
            continue
        tid = task_id(d, f.parent.name)
        if tid:
            formal[tid].append((d, f))
    for row in reg:
        tid = task_id(row)
        if not tid:continue
        run_dir = Path(row.get('run_dir', ''))
        existing = any(path and path.parent == run_dir for _,path in formal[tid])
        if not existing:
            # The registry can precede or outlive an incomplete result file.
            copy = dict(row, status=row.get('state', ''))
            formal[tid].append((copy, None))
    for i, title in enumerate(TASKS, 1):
        tid = f"C{i:02}"
        body = []
        if tid in holds:
            record=ROOT/holds[tid]['run_dir']/'result.json'
            held=read_json(record) or {}
            classification='原记录是工程联调，保持该身份，不改写为正式试验。' if held.get('engineering') is True else '首次回合的原始结果保留。'
            body.append('<p><strong>限时回合超时，等待用户检查。</strong>本项已触及 300 秒，任务未完成，本轮不重跑。'+classification+'</p>')
            if record.is_file() and not formal[tid]:body.append(f'<p>实际耗时：{number(held,("wall_elapsed_s",)," 秒")}；模型调用：{number(held,("model_calls",)," 次")}。<a href="{relative(record)}">查看该限时回合</a></p>'+video(record.parent))
        if not formal[tid] and tid not in holds:
            body.append("<p><strong>未测。</strong>没有完整正式回合记录。耗时：未记录；模型调用：未记录。</p><p>暂无视频。</p>")
        for d, path in formal[tid]:
            state, detail = formal_state(d) if path else (('进行中', '回合已登记启动，完整结果尚未写入。') if str(d.get('status','')).lower() in ('started','running','pending','initializing','in_progress') else ('结果待核实', '已有登记，完整结果文件尚不可读取。'))
            body.append(f"<p><strong>{esc(state)}。</strong>{esc(detail)} 耗时：{number(d, ('wall_elapsed_s', 'elapsed_s', 'duration_s'), ' 秒')}；模型调用：{number(d, ('model_calls', 'model_call_count'), ' 次')}。</p>")
            if path:
                body.append(f'<p><a href="{relative(path)}">查看结果记录</a></p>')
                if d.get('fixture_note'):
                    note=d['fixture_note']
                    if note.startswith('C01 local fixed-base acceptance:'):note='C01 在固定底盘工位进行局部抓放：杯子放在工作台，保留原交付区 D 和人物；本回合没有移动导航。'
                    body.append('<p>本项布置：'+esc(note)+'</p>')
                if d.get('coverage_note'):body.append('<p>覆盖范围：'+esc(d['coverage_note'])+'</p>')
                if d.get('deadline_scope'):body.append('<p>限时范围：'+esc(d['deadline_scope'])+'；记录总耗时包括截止后的进程清理。</p>')
                handling=d.get('obstacle_handling')
                if isinstance(handling,dict):
                    flags=[('initial_blocked','初次地图规划判定通路阻断'),('wait_report_passed','等待报告检查通过'),('no_manipulation_command_dispatched','报告期间未派发机械臂命令'),('clearance_is_scripted_human_intervention','脚本模拟人工清障'),('rechecked_route_available','复核后路线可用'),('resume_passed','复核后恢复决策检查通过')]
                    values=[label+'：'+('是' if handling[key] else '否') for key,label in flags if isinstance(handling.get(key),bool)]
                    if values:body.append('<p>阻断处理：'+esc('；'.join(values))+'。</p>')
                    for key,label in [('blocked_response','阻断时模型回复'),('resume_response','复核后模型回复')]:
                        response=handling.get(key)
                        if isinstance(response,dict):body.append('<p>'+label+'：“'+esc(readable_text(response.get('assistant_message')))+'”。</p>')
                    if 'resume_passed' in handling:body.append('<p>恢复决策检查不等于实际完成带载移动或送达，实际执行与物理结果见下方记录。</p>')
                if isinstance(d.get('handling_passed'),bool):body.append('<p>异常处理部分检查：'+('通过' if d['handling_passed'] else '未通过')+'；不代表整项运输完成。</p>')
                if isinstance(d.get('hri_acceptance_passed'),bool):body.append('<p>人机交互判定：'+('通过' if d['hri_acceptance_passed'] else '未通过')+'。</p>')
                if isinstance(d.get('manipulation_dispatched'),bool):body.append('<p>是否已派发机械臂操作：'+('是' if d['manipulation_dispatched'] else '否')+'。</p>')
                elif d.get('dialogue_history'):body.append('<p>是否已派发机械臂操作：结果未记录。</p>')
                for j,turn in enumerate(d.get('dialogue_history',[]),1):
                    if not isinstance(turn,dict):continue
                    decision=turn.get('model_decision') or {}
                    body.append(f'<p>对话第 {j} 轮：识别“{esc(readable_text(turn.get("recognized_text")))}”；模型回复“{esc(readable_text(decision.get("assistant_message")))}”。</p>')
                    audio=turn.get('audio_file')
                    if audio and (path.parent/audio).is_file():body.append(f'<audio controls preload="metadata" src="{relative(path.parent/audio)}"></audio>')
                phases=d.get('runner_phases',[])
                for j,phase in enumerate(phases,1):
                    if isinstance(phase,dict):body.append(f'<p>操作阶段 {j}：执行器返回{("完成" if phase.get("success") else "未完成") if isinstance(phase.get("success"),bool) else "未记录"}，步数 {number(phase,("steps",))}；底盘转运{("已完成" if phase.get("base_transfer_completed") else "未完成") if isinstance(phase.get("base_transfer_completed"),bool) else "未记录"}。该返回本身不代表物理成功。</p>')
                ev=d.get('physics_evaluation')
                if isinstance(ev,dict) and tid!='C01' and ev.get('evaluation_type')=='mobile original-scene physical evaluation':
                    labels=[('verified_held_lift','确认抓起'),('stable_released_in_original_D_for_two_sim_seconds','原交付区稳定释放并撤离'),('assembly_verified','确认装盘'),('loaded_plate_delivered','装载盘送达'),('success','物理评估通过')]
                    names={'PlateBlue':'蓝盘','MugBlue':'蓝杯','MugWhite':'白杯','PenYellow':'黄色荧光笔','PenPink':'粉色荧光笔'}
                    target=names.get(ev.get('expected_object'),str(ev.get('expected_object') or '目标物体'))
                    vals=[(target+label if key in ('verified_held_lift','stable_released_in_original_D_for_two_sim_seconds') else label)+'：'+('是' if ev[key] else '否') for key,label in labels if isinstance(ev.get(key),bool)]
                    if isinstance(ev.get('initial_banana_inside_supported'),bool):vals.append('预先装盘的香蕉初始受支撑：'+('是' if ev['initial_banana_inside_supported'] else '否'))
                    if vals:body.append('<p>物理评估：'+esc('；'.join(vals))+'。</p>')
                    last=ev.get('last_state') or {};banana=last.get('banana') if isinstance(last,dict) else None
                    if isinstance(banana,dict):
                        parts=[]
                        for key,label in [('verified_held_lift','香蕉曾确认被抓起'),('holding','末次采样时香蕉仍在抓持中')]:
                            if isinstance(banana.get(key),bool):parts.append(label+'：'+('是' if banana[key] else '否'))
                        if isinstance(banana.get('lift_m'),(int,float)):parts.append(f'末次采样时香蕉抬升 {banana["lift_m"]*1000:.1f} 毫米')
                        samples=read_json(path.parent/'physics_samples.json')
                        if isinstance(samples,list):
                            lifts=[row['banana']['lift_m'] for row in samples if isinstance(row,dict) and isinstance(row.get('banana'),dict) and isinstance(row['banana'].get('lift_m'),(int,float))]
                            if lifts:parts.append(f'记录采样中的香蕉最大抬升 {max(lifts)*1000:.1f} 毫米')
                            support=[row.get('banana_inside_supported') for row in samples if isinstance(row,dict) and isinstance(row.get('banana_inside_supported'),bool)]
                            if support:parts.append('采样中曾记录香蕉在盘内受支撑：'+('是' if any(support) else '否'))
                        if isinstance(last.get('banana_inside_supported'),bool):parts.append('末次采样香蕉在盘内受支撑：'+('是' if last['banana_inside_supported'] else '否'))
                        if parts:body.append('<p>香蕉与装盘阶段：'+esc('；'.join(parts))+'。</p>')
                if tid=='C09':
                    diagnostic=read_json(path.parent/'last_gripper_diagnostics.json')
                    sample=diagnostic[-1] if isinstance(diagnostic,list) and diagnostic else {}
                    if isinstance(sample,dict) and all(isinstance(sample.get(k),(int,float)) for k in ('finger_window_range_m','finger_max_step_speed_m_s')):
                        q=sample.get('positions_m',[])
                        body.append(f'<p>夹爪停止时的实际位置采样：窗口内手指位置变化范围 {sample["finger_window_range_m"]*1000:.3f} 毫米，最大逐步速度 {sample["finger_max_step_speed_m_s"]*1000:.2f} 毫米/秒；两侧末次关节位置 {esc(q)} 米。该次位置读数本身存在变化。</p>')
                if tid=='C01' and isinstance(d.get('physics_evaluation'),dict):
                    ev=d['physics_evaluation']
                    body.append(f'<p>蓝杯实际最大抬升：{ev.get("max_lift_m",0)*1000:.1f} 毫米；是否确认抓起：{"是" if ev.get("verified_held_lift") else "否"}；是否在原 D 区稳定释放并撤离：{"是" if ev.get("stable_released_in_original_D_for_two_sim_seconds") else "否"}。</p>')
                if d.get('actual_asr_text') and not d.get('dialogue_history'):
                    body.append(f'<p>输入方式：预制中文合成 WAV 文件，经本地实际识别；不是麦克风采集或扬声器播放。识别文字：“{esc(d["actual_asr_text"])}”。模型回复：“{esc(d.get("hri_decision",{}).get("assistant_message",""))}”。</p>')
                notes=read_json(path.parent/'review_notes.json')
                if notes:
                    body.append(f'<p>本项 16.09 秒为决策阶段耗时，不含场景初始化、后续静置观察和清理。录像为 10 fps 仿真帧，省略 ASR 和模型等待，播放时长不等于实际耗时。<a href="{relative(path.parent/"review_notes.json")}">查看复核范围</a></p>')
                if not d.get('dialogue_history') and d.get('audio_file') and (path.parent/d['audio_file']).is_file():
                    body.append(f'<audio controls preload="metadata" src="{relative(path.parent/d["audio_file"])}"></audio>')
                if tid=='C04' and isinstance(d.get('variants'),list):
                    compare=d.get('route_comparison')
                    if isinstance(compare,dict):
                        body.append('<p>双布局路线比较：'+('规划路线与实测路线均达到差异条件' if compare.get('both_routes_different') is True else ('缺少完整路线，无法比较' if compare.get('planned_max_separation_m') is None or compare.get('observed_max_separation_m') is None else '未达到差异条件'))+'；差异阈值 '+esc(compare.get('difference_threshold_m','未记录'))+' 米。</p>')
                    for item in d['variants']:
                        if not isinstance(item,dict):continue
                        layout=item.get('layout','未记录'); child_path=path.parent/str(item.get('result',''))
                        child=read_json(child_path) if child_path.is_file() else None
                        if not isinstance(child,dict):
                            body.append('<p>布局 '+esc(layout)+'：'+('进行中，完整结果尚未写入' if d.get('status')=='running' and item.get('state')=='started' else '没有完整结果')+'。</p>');continue
                        cstate,cdetail=formal_state(child);ev=child.get('physics_evaluation') or {}
                        if child.get('status')=='timeout':cdetail='达到 C04 两布局共享的截止时间，模型推理中断；不是该布局单独运行了五分钟。'
                        body.append('<h3>布局 '+esc(layout)+'</h3><p>'+esc(cstate)+'。'+esc(cdetail)+' 耗时：'+number(child,('wall_elapsed_s',),' 秒')+'；模型调用：'+number(child,('model_calls',),' 次')+'。物理评估：'+('通过' if ev.get('success') is True else '未通过' if ev.get('success') is False else '未记录')+'。<a href="'+relative(child_path)+'">查看该布局结果</a></p>')
                        if isinstance(ev.get('max_lift_m'),(int,float)):
                            body.append(f'<p>最大抬升：{ev["max_lift_m"]*1000:.1f} 毫米；确认稳定抓起：{("是" if ev["verified_held_lift"] else "否") if isinstance(ev.get("verified_held_lift"),bool) else "未记录"}。</p>')
                        body.append(video(child_path.parent))
                else:
                    body.append(video(path.parent))
            else:
                body.append("<p>暂无视频。</p>")
        sections.append(f"<section><h2>{tid} · {esc(title)}</h2>{''.join(body)}</section>")
    appendix = []
    files = sorted(ROOT.glob("engineering_preflight_*/result.json")) + sorted(ROOT.glob("model_engineering_/*/result.json")) + sorted(ROOT.glob("navigation_route_preflight_*/result.json")) + sorted(ROOT.glob("cup_preflight_*/result.json")) + sorted(ROOT.glob("blocked_room_preflight_*/result.json")) + sorted(ROOT.glob("gripper_feedback_check_*/result.json")) + sorted(ROOT.glob("loaded_initial_check_*/result.json")) + sorted(ROOT.glob("native_session_check_*/result.json"))
    for f in files:
        d = read_json(f)
        if not isinstance(d, dict):
            continue
        name=f.parent.name
        if name.startswith('gripper_feedback_check_'):
            kind='夹爪反馈工程预检';limitation='脚本按真值操作，不调用模型，不是正式任务；记录的抬升不等于自主任务成功。'
        elif name.startswith('loaded_initial_check_'):
            kind='预装载初始状态检查';limitation='仅检查预先放置的香蕉在盘内受支撑，不含模型、机械臂动作、机器人装盘或运输。'
        elif name.startswith('native_session_check_'):
            kind='模型会话配置短指令检查';limitation='仅是 STOP/HOLD 短指令测试，不能证明完整机器人任务的速度或成功率。'
        elif name.startswith('blocked_room_preflight_'):
            kind='阻断通道工程预检';limitation='无模型、无载荷的 L03 工程布局检查；场景障碍调整由脚本模拟人工清障，不能代表正式任务或实际带载恢复。'
        elif name.startswith('navigation_route_preflight_'):
            kind='无载荷导航工程预检';limitation='无模型、无载荷，使用原生平面关节和场景碰撞包围盒；不是车轮牵引测试，也不证明携物任务成功。'
        elif name.startswith('cup_preflight_'):
            kind='杯子抓放工程预检';limitation='采用脚本真值目标和固定底盘局部布置，不是模型正式测试。'
        elif name.startswith('engineering_preflight_'):
            kind='脚本真值目标诊断';limitation='使用脚本真值目标，不能证明模型独立完成任务。'
        else:
            kind='模型工程联调';limitation='工程联调不计入正式回合；模型回复或动作本身不等于任务成功。'
        extra=[]
        if name.startswith('gripper_feedback_check_') and isinstance(d.get('max_measured_lift_m'),(int,float)):
            extra.append(f'粉色荧光笔测得最大抬升 {d["max_measured_lift_m"]:.3f} 米')
        if name.startswith('loaded_initial_check_'):
            ev=d.get('physics_evaluation') or {};criteria=ev.get('criteria') or {};count=ev.get('sample_count')
            if isinstance(count,int) and isinstance(criteria.get('physics_dt_s'),(int,float)) and isinstance(criteria.get('sample_interval_ticks'),int):extra.append(f'静置观察约 {(count-1)*criteria["sample_interval_ticks"]*criteria["physics_dt_s"]:.1f} 仿真秒')
            if isinstance(d.get('initial_relation_passed'),bool):extra.append('初始支撑检查：'+('通过' if d['initial_relation_passed'] else '未通过'))
            if isinstance(d.get('remained_inside_during_static_check'),bool):extra.append('静置期间仍在盘内：'+('是' if d['remained_inside_during_static_check'] else '否'))
        if name.startswith('native_session_check_'):
            for call in d.get('calls',[]):
                if not isinstance(call,dict):continue
                usage=call.get('usage') or {};last=usage.get('last') or {};tokens=last.get('inputTokens')
                extra.append(str(call.get('requested','短指令'))+' 回复 '+str(call.get('answer','未记录'))+'，输入 '+str(tokens if isinstance(tokens,int) else '未记录')+' tokens，耗时 '+number(call,('elapsed_s',),' 秒'))
        if name.startswith('blocked_room_preflight_'):
            if d.get('status')=='route_opened':
                for key,label in [('old_path_blocked','原路线阻断'),('new_route_free','调整后路线可用')]:
                    if isinstance(d.get(key),bool):extra.append(label+'：'+('是' if d[key] else '否'))
            elif d.get('error'):extra.append(short_error(d['error']))
        if name.startswith('navigation_route_preflight_') and isinstance(d.get('success'),bool):extra.append('导航预检记录：'+('完成' if d['success'] else '未完成'))
        if name.startswith('navigation_route_preflight_') and d.get('final_panda_base_xy') is not None:extra.append('最终底盘坐标：'+str(d['final_panda_base_xy']))
        if name.startswith('cup_preflight_') and isinstance(d.get('lift_m'),(int,float)):extra.append(f'杯子抬升 {d["lift_m"]:.3f} 米')
        if name.startswith('cup_preflight_') and isinstance(d.get('geometric_delivery_check'),bool):extra.append('几何送达检查：'+('通过' if d['geometric_delivery_check'] else '未通过'))
        if d.get('error') and not name.startswith('blocked_room_preflight_'):extra.append(short_error(d['error']))
        details=engineering(d) if not extra else '；'.join(extra)
        appendix.append(f'<article><h3>{esc(kind)} · {esc(f.parent.name)}</h3><p>{esc(details)}。</p><p>耗时：{number(d, ("wall_elapsed_s", "elapsed_s", "duration_s"), " 秒")}；模型调用：{number(d, ("model_calls", "model_call_count"), " 次")}。{esc(limitation)}</p><p><a href="{relative(f)}">查看结果记录</a></p>{video(f.parent)}</article>')
    stamp = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8),'Asia/Singapore')).strftime("%Y-%m-%d %H:%M:%S %z")
    passed=[tid for tid,records in formal.items() if any(path and (formal_state(d)[0].startswith('已完成') or formal_state(d)[0].startswith('缺失目标决策检查通过')) for d,path in records)]
    recorded=[tid for tid,records in formal.items() if any(path for _,path in records)]
    delivery_ids=('C01','C02','C03','C04','C05','C08','C09')
    delivery_passed=any(formal_state(d)[0].startswith('已完成') for tid in delivery_ids for d,path in formal[tid] if path)
    lead='已有完整取放或运输通过记录。' if delivery_passed else '截至本报告生成时，没有完整的端到端取放或运输任务通过。'
    current_note=f'<p><strong>{esc(lead)}</strong>正式登记 9 项；C07 保留为工程联调超时，不计入正式回合。C06 仅缺失目标决策检查通过，C10 仅通道阻断等待报告检查通过，均不代表完整运输通过。</p><p><strong>本报告持续更新。</strong>已有首次回合记录：{esc("、".join(recorded) or "暂无")}；按各项已记录的有限评分条件通过：{esc("、".join(passed) or "暂无")}（具体范围见各节，不等于完整项目通过）；超时后等待用户检查：{esc("、".join(sorted(holds)) or "暂无")}。其余任务尚未完成首轮测试。</p>'
    page = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>联调与首轮测试报告</title><style>body{{font:16px/1.7 "Microsoft YaHei",sans-serif;color:#203040;background:#f4f7fa;max-width:1000px;margin:auto;padding:24px}} section,details{{background:white;border-radius:8px;padding:18px 22px;margin:14px 0}}h1,h2,h3{{color:#163d5d}}h2{{font-size:1.18em}}h3{{font-size:1em}}article{{border-top:1px solid #ccd8e0;padding:8px 0}}video{{max-width:100%;width:640px;background:#111}}.muted{{color:#536575;font-size:.92em}}summary{{cursor:pointer;font-weight:bold}}a{{color:#075c9e}}</style></head><body><h1>联调与首轮测试报告</h1><p>生成时间：{esc(stamp)}。本页只读取已有结果，正在写入或无法解析的结果会跳过；重新运行脚本可刷新。</p><section><h2>阅读说明</h2><p>正式回合与工程联调分开。看图回答、脚本使用仿真真值目标，以及模型自行报告 DONE，均不能证明正式任务成功。已登记启动但完整结果尚未写入的项目记为进行中；没有启动证据的项目记为未测；不计算成功率。</p><p>C06 的看图预检不是正式回合。场景联调曾将香蕉与双盘向桌前移动 0.175 米；该调整和其他设置以各运行的结果记录为准。</p></section>{''.join(sections)}<details><summary>工程联调附录（{len(appendix)} 条完整结果）</summary><p>以下只说明工程诊断，不能计入正式测试。</p>{''.join(appendix) or '<p>暂无完整工程结果。</p>'}</details></body></html>'''
    page=page.replace('<section><h2>阅读说明</h2>','<section><h2>阅读说明</h2>'+current_note)
    OUTPUT.write_text(page, encoding="utf-8")
    class References(HTMLParser):
        def __init__(self):
            super().__init__(); self.paths = []
        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key in ("src", "href") and value:
                    self.paths.append(value)
    parser = References(); parser.feed(page)
    missing = [p for p in parser.paths if not (ROOT / unquote(p)).is_file()]
    if missing:
        raise SystemExit("引用文件不存在：" + ", ".join(missing))
    print(f"已生成 {OUTPUT.name}；检查 {len(parser.paths)} 个相对文件引用，均存在。")

if __name__ == "__main__":
    main()
