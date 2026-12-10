import json, math, html
from pathlib import Path
import numpy as np
from banana_plate_geometry import _project

ROOT = Path(__file__).resolve().parent
RUNS = [('夹盘抬升', '1794428291514709100'), ('短距离带载移动', '1794428679445955700')]
def read(path): return json.loads(path.read_text(encoding='utf-8'))
def esc(value): return html.escape(str(value))
def examine(name, ident):
    folder=ROOT/('plate_contact_engineering_'+ident)
    result=read(folder/'result.json'); trace=read(folder/'physics_every_tick.json'); samples=read(folder/'support_samples.json'); monitor=read(folder/'plate_base_contact_monitor.json'); spheres=read(folder/'exact_collision_spheres_initial.json')
    assert result['model_calls']==0 and result['formal_attempt'] is False
    assert len(spheres)==15 and not monitor['overflow'] and not monitor['errors']
    start=result['initial_origins']['PlateBlue'][2]
    lifted=[a for a in trace if a['PlateBlue']['origin'][2]-start>.04]
    ms={s['step']:s for s in monitor['steps']}
    radius=[]; contacts=[]; tilts=[]
    for row in lifted:
        b=row['Banana']; p=row['PlateBlue']; proj=_project(spheres,(b['origin'],b['quaternion_wxyz']),(p['origin'],p['quaternion_wxyz']))
        radius.append(proj['max_radial_m']); q=p['quaternion_wxyz']; tilts.append(math.degrees(math.acos(max(-1.,min(1.,1-2*(q[1]**2+q[2]**2))))))
        record=ms.get(row['tick']); contacts.append(bool(record and record['point_count'] and record['max_normal_impulse']>1e-8))
    assert lifted and all(b['tick']-a['tick']==1 for a,b in zip(trace,trace[1:]))
    tail=trace[-121:]; assert len(tail)==121 and tail[-1]['tick']-tail[0]['tick']==120
    tail_s=[s for s in samples if tail[0]['tick']<=s['tick']<=tail[-1]['tick']]
    xyz=np.array([s['PlateBlue']['origin'] for s in tail]); bxyz=np.array([s['Banana']['origin'] for s in tail]); ev=result['physics_evaluation']
    data=dict(name=name,ident=ident,result=result,trace=trace,samples=samples,monitor=monitor,lifted=lifted,maxradius=max(radius),max_tilt=max(tilts),contact_count=sum(contacts),contact_missing=len(contacts)-sum(contacts),tail_range=np.ptp(xyz,axis=0),banana_range=np.ptp(bxyz,axis=0),tail_samples=tail_s,tail_valid=sum(bool(x.get('banana_relation_observation_valid') and x.get('banana_inside_supported')) for x in tail_s),max_lift=result['max_lift_m'],eval=ev)
    if 'short_base_move' in result:
        trajectory=read(folder/'short_base_trajectory.json'); a=np.array(trajectory[0]['xy']);b=np.array(trajectory[-1]['xy']);data.update(traj=trajectory,dx=b-a,distance=float(np.linalg.norm(b-a)))
    return data

def count_mount(ident):
    c=read(ROOT/('plate_contact_engineering_'+ident)/'contacts.json'); rec=[x for x in c['records'] if set((x['actor0'],x['actor1']))=={'/World/OfficialRobot/base_link','/World/OfficialRobot/panda_link0'}]; return len(rec),max((float(np.linalg.norm(p['impulse'])) for h in rec for p in h['points']), default=0.)

def card(d):
    r=d['result']; e=d['eval']; m=d['monitor']; folder='plate_contact_engineering_'+d['ident']; video=ROOT/folder/'simulation.mp4'
    videowidget=f'<video controls preload="metadata" src="{esc(folder)}/simulation.mp4"></video>' if video.is_file() else '<p class="pending">视频转码中，完成后刷新本页。</p>'
    extra=''
    if 'dx' in d:
        extra=f"<p>底盘实测平面位移：ΔX {d['dx'][0]:+.5f} m、ΔY {d['dx'][1]:+.5f} m，合位移 <strong>{d['distance']:.5f} m</strong>。运动仅在源区附近进行。底盘五次曲线的目标加速度上限为 0.15 m/s²，此值约束命令轨迹，不能视为实测车体加速度上限。</p>"
    return f'''<section><h2>{esc(d['name'])}</h2><p>工程序列：{esc(r['status'])}；各动作反馈：{esc('、'.join(x['kind']+' '+x['status'] for x in r['steps']))}。夹爪反馈表示动作停止，抓持另由物理评估确认。</p>{videowidget}{extra}
    <div class="metrics"><div><strong>{d['max_lift']['PlateBlue']*1000:.1f} mm</strong><span>盘子最大抬升</span></div><div><strong>{d['max_lift']['Banana']*1000:.1f} mm</strong><span>香蕉最大抬升</span></div><div><strong>{d['maxradius']*1000:.2f} mm</strong><span>抬升段逐物理步最大径向范围</span></div><div><strong>{d['max_tilt']:.2f}°</strong><span>抬升超过 40 mm 后最大盘面倾角</span></div></div>
    <p>盘内半径判据保持 <strong>106 mm</strong>；超过 40 mm 的抬升段共 {len(d['lifted'])} 个连续物理步，逐步投影 15 个原生香蕉碰撞球。盘底专用监测在其中 {d['contact_count']}/{len(d['lifted'])} 步记录到非零法向冲量接触；这是接触证据，不判断向上的受力方向。物理评估显示抓持确认：{esc(e['verified_held_lift'])}；运输期间盘内关系：{esc(e['banana_inside_during_plate_transport'])}。</p>
    <p>末尾 2.0 秒共 121 个物理采样点；盘子 XYZ 波动范围分别为 {', '.join(f'{v*1000:.3f}' for v in d['tail_range'])} mm；香蕉分别为 {', '.join(f'{v*1000:.3f}' for v in d['banana_range'])} mm。该区间 {d['tail_valid']}/{len(d['tail_samples'])} 个关系评估采样点有效且位于盘内。此时仍为持盘状态，并非在目标区释放后稳定两秒。</p>
    <p>专用盘底监测记录 {m['callback_count']} 次回调，溢出：{esc(m['overflow'])}，错误：{esc(m['errors'])}。通用详细接触日志溢出：{esc(r['contact_report_quality']['overflow'])}，不能用它声称所有接触均已完整记录。</p>
    <p class="source">原始记录：<a href="{esc(folder)}/result.json">结果</a> · <a href="{esc(folder)}/physics_every_tick.json">逐物理步状态</a> · <a href="{esc(folder)}/plate_base_contact_monitor.json">盘底接触监测</a> · <a href="{esc(folder)}/support_samples.json">关系评估采样</a></p></section>'''

def main():
    data=[examine(*x) for x in RUNS]; a,ai=count_mount('1794425472337035500');b,bi=count_mount('1794425861011540200')
    title='夹盘与带载移动联调记录'
    body=''.join(map(card,data))
    doc=f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>body{{font:16px/1.75 "Microsoft YaHei",sans-serif;color:#20303f;background:#f2f6f8;margin:0}}main{{max-width:1050px;margin:auto;padding:34px 22px 70px}}h1{{font-size:30px;margin-bottom:4px}}h2{{font-size:22px;color:#123b53}}section,.lead{{background:white;border:1px solid #dce7ec;border-radius:12px;padding:24px;margin:18px 0}}.lead{{border-left:5px solid #159388}}.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}}.metrics div{{background:#edf7f6;padding:12px;border-radius:8px}}strong{{color:#11655e}}.metrics strong,.metrics span{{display:block}}video{{display:block;width:100%;max-height:520px;background:#111}}.source,.pending{{font-size:14px;color:#536878}}a{{color:#006a91}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #d8e3e8;padding:8px;text-align:left}}@media(max-width:600px){{main{{padding:15px}}section,.lead{{padding:16px}}}}</style></head><body><main><h1>{title}</h1><p>工程诊断与组件验证 · 2026-11-12</p><div class="lead"><strong>当前结论：</strong>在预先装盘的准备场景中，机械臂完成了原盘近侧夹持与抬升，随后完成约 0.2 m 的源区短距离移动；盘和香蕉的关系在所记录范围内得到验证。两个探针均为零模型调用，不能证明模型自主组装、完整运往 D 区或释放成功。首轮正式测试及其结果保持原样。</div>
    <section><h2>场景与控制调整</h2><p>盘、香蕉和机器人碰撞几何保留原模型。香蕉采用预先装盘的 v3 初始条件：相对先前居中方案沿 X 负方向偏移 5 mm，并调整 Y 居中。这是准备好的初始场景，不计为机器人完成装盘。夹持位置改为机器人近侧盘沿，避开远侧方案中已观察到的手掌与香蕉、夹指与盘底接触。</p><p>仅对由固定关节路径连接的底座与 panda_link0 这一对刚体设置互相过滤；两者碰撞体仍启用，对环境和物体的碰撞保留。对照记录中，该对碰撞头数量由 {a} 变为 {b}，原始记录单接触点最大冲量模长为 {ai:.1f} N·s；过滤后的其他接触仍有记录。此项排除了固定安装部件间的自碰撞，不等于关闭机器人碰撞。</p><p>机械臂采用五次时间曲线，末端位置沿相同直线路径至相同目标；姿态采用球面插值，逆运动学位置容差由 2 mm 收紧为 0.2 mm，因此这是控制配置调整，不能称为完整轨迹或控制不变。设定的平移速度上限约束目标轨迹，不自动保证实际运动速度。</p><p>手指参数的有效读回为刚度 4000 N/m、阻尼 100、最大力 40 N。视频和数值来自预设动作工程试验，并非新的正式模型测试。</p></section>{body}
    <section><h2>尚未完成的验证</h2><p>短距离移动没有到达 D 区，也没有执行释放。完整任务仍需验证模型决策、真实轨迹、全程盘内关系、目标区释放和随后稳定状态；本记录不更改首轮结果，不提供总体准确率或费用结论。</p></section></main></body></html>'''
    (ROOT/'夹盘与带载移动联调记录.html').write_text(doc,encoding='utf8')
    review=['Independent component review',f'Previous fixed-pair collision records: {a}, max single-point impulse norm {ai:.6f} N s; filtered records: {b}.']
    for d in data: review.append(f"{d['ident']}: physics ticks {len(d['trace'])}; lifted >40mm ticks {len(d['lifted'])}; max sphere radius {d['maxradius']:.9f}m; max lift-phase tilt {d['max_tilt']:.6f}deg; dedicated contact present {d['contact_count']}/{len(d['lifted'])}; final 2s relation valid+inside {d['tail_valid']}/{len(d['tail_samples'])}; detailed recorder overflow {d['result']['contact_report_quality']['overflow']}; dedicated overflow {d['monitor']['overflow']}; eval success {d['eval']['success']}; actual base displacement {d.get('distance','not commanded')}m.")
    review.append('Sampling boundaries: sphere radius calculated each recorded physics tick when lift >40mm; relation evaluator samples every six ticks. Contact magnitudes do not establish upward force. Final 2s is held in air, not stable released in D. Video encoding not assessed by this builder.')
    (ROOT/'component_motion_review.txt').write_text('\n'.join(review)+'\n',encoding='utf8')
    print('\n'.join(review))
if __name__=='__main__': main()
