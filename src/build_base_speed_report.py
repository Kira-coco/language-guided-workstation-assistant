"""Reader-facing report from actual, separate zero-model base-speed trials."""
import argparse,html,json,subprocess
from pathlib import Path

def esc(x): return html.escape(str(x))
def num(x,d=2):
    return '未记录' if not isinstance(x,(int,float)) else f'{x:.{d}f}'

def main():
    p=argparse.ArgumentParser();p.add_argument('--batch',type=Path,required=True);a=p.parse_args()
    root=a.batch.resolve(strict=True);records=[]
    for f in sorted(root.glob('*/result.json')):
        try:d=json.loads(f.read_text('utf8'))
        except (ValueError,OSError):continue
        if d.get('mode') not in ('empty','cup','plate'):continue
        d['_dir']=f.parent;records.append(d)
    titles={'empty':'空载','cup':'夹持空杯','plate':'夹持香蕉盘'}
    def video(d):
        folder=d['_dir'];raw=folder/'simulation_raw.mp4';target=folder/'simulation.mp4'
        if not target.exists() and raw.is_file():
            proc=subprocess.run(['ffmpeg','-v','error','-y','-threads','2','-i',str(raw),'-c:v','libx264','-threads','2','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-movflags','+faststart',str(target)],capture_output=True,text=True,encoding='utf8',errors='replace')
            if proc.returncode:(folder/'report_transcode_error.txt').write_text(proc.stderr,'utf8')
        if target.is_file():
            return '<video controls preload="metadata" src="'+esc(target.relative_to(root).as_posix())+'"></video><p class="small">真实仿真帧按物理时间播放，没有人为加速；启动和计算等待不计入画面时长。</p>'
        return '<p>没有可播放的完整视频，原始记录仍保留。</p>'
    best={}
    for mode in titles:
        passed=[d for d in records if d['mode']==mode and d.get('success') is True and d.get('navigation_completed') is True and d.get('profile')=='continuous']
        if passed:
            preferred=[d for d in passed if d.get('layout')=='L02' and not d.get('reverse')]
            best[mode]=max(preferred or passed,key=lambda x:(x.get('measured_base',{}).get('peak_speed_m_s',0),-x.get('navigation_sim_s',float('inf'))))
    baseline=next((d for d in records if d['mode']=='empty' and d.get('profile')=='segmented' and d.get('success') is True),None)
    rows='';bestrows='';clips=''
    for mode in titles:
        if mode not in best:
            bestrows+='<tr><td>'+titles[mode]+'</td><td colspan="5">尚未得到完整路线通过结果，不能给出已验证上限。</td></tr>';continue
        d=best[mode];m=d.get('measured_base',{});matches=[r for r in records if r['mode']==mode and r.get('profile')=='continuous' and r.get('requested_speed_m_s')==d.get('requested_speed_m_s') and r.get('requested_acceleration_m_s2')==d.get('requested_acceleration_m_s2')]
        count=sum(r.get('success') is True for r in matches)
        bestrows+=f'<tr><td>{titles[mode]}</td><td>{num(d.get("requested_speed_m_s"))} / {num(d.get("requested_acceleration_m_s2"))}</td><td>{num(m.get("peak_speed_m_s"))}</td><td>{num(m.get("average_speed_m_s"))}</td><td>{num(d.get("navigation_sim_s"))}</td><td>该档{count}/{len(matches)}趟通过</td></tr>'
        clips+='<section><h2>'+titles[mode]+'最快已通过档的实际视频</h2><p>'+esc(d.get('layout',''))+('，返向' if d.get('reverse') else '，正向')+'；设定速度 '+num(d.get('requested_speed_m_s'))+' 米／秒，加速度 '+num(d.get('requested_acceleration_m_s2'))+' 米／秒²。</p>'+video(d)+'</section>'
    for i,d in enumerate(records,1):
        m=d.get('measured_base',{});ok=d.get('success') is True
        result='通过' if ok else '未通过'
        if not d.get('navigation_completed') and not m:result+='，未完成底盘测试'
        detail=d.get('error','')
        rows+=f'<tr><td>{i}</td><td>{titles[d["mode"]]} {esc(d.get("layout",""))}<br>{"返向" if d.get("reverse") else "正向"}／{"原分段停走" if d.get("profile")=="segmented" else "连续路径"}</td><td>{num(d.get("requested_speed_m_s"))} / {num(d.get("requested_acceleration_m_s2"))}</td><td>{num(m.get("peak_speed_m_s"))}</td><td>{num(m.get("average_speed_m_s"))}</td><td>{num(d.get("navigation_sim_s"))}</td><td class="'+('ok' if ok else 'bad')+'">'+result+'</td><td><a href="'+esc((d['_dir']/'result.json').relative_to(root).as_posix())+'">记录</a>'+('<details><summary>停止原因</summary>'+esc(detail)+'</details>' if detail else '')+'</td></tr>'
    comparison=''
    if baseline and 'empty' in best:
        bt=baseline.get('navigation_sim_s');nt=best['empty'].get('navigation_sim_s')
        if isinstance(bt,(int,float)) and isinstance(nt,(int,float)) and bt>0:
            comparison=f'<p><b>同场景空载对照：</b>原方案全程 {bt:.2f} 秒，新方案 {nt:.2f} 秒，耗时减少 {(1-nt/bt)*100:.1f}%。这里同时改变了连续路径、速度前馈和限速配置，不能将全部提升归因于单个速度数字。</p>'
        clips='<section><h2>原分段停走方案对照视频</h2>'+video(baseline)+'</section>'+clips
    doc='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>小车速度实测报告</title><style>body{font:16px/1.75 "Microsoft YaHei",sans-serif;background:#f1f5f8;color:#203343;margin:0}main{max-width:1180px;margin:auto;padding:28px 20px 60px}h1{font-size:30px}h2{font-size:22px}.lead,section{background:white;border:1px solid #dce4e9;border-radius:12px;padding:22px;margin:18px 0}.lead{border-left:5px solid #16826e}table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:10px;border:1px solid #dce4e9;text-align:left;vertical-align:top}th{background:#edf4f7}.scroll{overflow:auto}.ok{color:#176643}.bad{color:#a04027}video{display:block;width:100%;max-height:620px;background:#111;border-radius:8px}.small,details{font-size:13px;color:#5b6e7b}a{color:#006a91}p{margin:8px 0}</style></head><body><main><h1>小车速度实测报告</h1><div class="lead"><p>本轮只测试小车在房间内的实际运动，不调用大模型。空载走完整通道并停靠；载物先真实夹起物品，再搬运到另一端。原有碰撞、手臂偏差、停靠和持物判据继续保留。</p><p>下表是本轮搜索范围内最快通过的配置，不等于未建模的实机极限。峰值是在直道上达到的最高速度；平均速度包含转弯、减速和停稳。</p>'''+comparison+'''</div><section><h2>最快通过结果</h2><div class="scroll"><table><tr><th>工况</th><th>设定速度／加速度<br>米／秒，米／秒²</th><th>实测峰值<br>米／秒</th><th>全程均速<br>米／秒</th><th>全程仿真时间<br>秒</th><th>同速度档复核</th></tr>'''+bestrows+'''</table></div><p class="small">复核可能包含不同布局和方向，具体见逐次记录；少量通过次数不代表统计可靠性。载物到站停稳不等于已验证松爪交付，杯子结果不自动代表荧光笔。</p></section>'''+clips+'''<section><h2>逐次实际记录</h2><div class="scroll"><table><tr><th>序号</th><th>工况</th><th>设定速度／加速度</th><th>实测峰速</th><th>全程均速</th><th>仿真秒</th><th>结果</th><th>证据</th></tr>'''+rows+'''</table></div></section><section><h2>人类速度与当前仿真范围</h2><p>健康成人室外通常步行平均约1.31米／秒，快走约1.72米／秒。它是人类步速参考，不是同一办公室搬盘任务的实测比较。<a href="https://pubmed.ncbi.nlm.nih.gov/33030707/">步行速度系统综述</a></p><p>当前Ridgeback原型官方最高速度为1.1米／秒。本工程使用原生平面关节驱动，未模拟轮胎与地面动力学；超过1.1米／秒的结果属于仿真扩展，不能称为原Ridgeback实机可用速度。<a href="https://docs.clearpathrobotics.com/docs_robots/indoor_robots/ridgeback/user_manual_ridgeback/">官方规格</a></p><p>连续路径只采用已通过碰撞检查的转角过渡，转弯降速；无法安全过渡的角仍保留停车。载物准备使用明确的工程标定位置，不冒充大模型自主抓取或装盘。</p><p class="small">全部新输出和进程临时目录位于D盘，原始结果、源码快照和失败记录均保留。</p></section></main></body></html>'''
    output=root/'小车速度实测报告.html';output.write_text(doc,'utf8')
    print(json.dumps({'output':str(output),'records':len(records),'best_modes':list(best)},ensure_ascii=False))

if __name__=='__main__':main()
