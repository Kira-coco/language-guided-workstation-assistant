from pathlib import Path
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent
OUT = ROOT / '工位语音取物项目任务说明.docx'
doc = Document()
s = doc.sections[0]
s.page_width=Cm(21); s.page_height=Cm(29.7)
s.top_margin=Cm(1.8); s.bottom_margin=Cm(1.8)
s.left_margin=Cm(2); s.right_margin=Cm(2)
for name,size in [('Normal',11),('Title',21),('Heading 1',15)]:
    st=doc.styles[name]; st.font.name='Microsoft YaHei'; st.font.size=Pt(size)
    st._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'Microsoft YaHei')
    st.font.color.rgb=RGBColor(0,0,0)
doc.styles['Normal'].paragraph_format.line_spacing=1.25
doc.styles['Normal'].paragraph_format.space_after=Pt(6)
doc.styles['Heading 1'].paragraph_format.space_before=Pt(12)
doc.styles['Heading 1'].paragraph_format.space_after=Pt(6)
doc.styles['Title'].paragraph_format.space_after=Pt(10)

def p(text): return doc.add_paragraph(text)
def h(text): return doc.add_heading(text,level=1)
def steps(items):
    for i,text in enumerate(items,1):
        q=doc.add_paragraph(f'{i}. {text}')
        q.paragraph_format.left_indent=Cm(.55)
        q.paragraph_format.first_line_indent=Cm(-.55)
        q.paragraph_format.keep_together=True
def cue(text):
    q=doc.add_paragraph(); q.add_run(text).bold=True

doc.add_paragraph('工位语音取物项目任务说明',style='Title')
h('一、任务场景和交互目标')
p('我坐在工位阅读纸质论文，需要喝水、用荧光笔做标记，或者吃一点水果。杯子、荧光笔、香蕉和盘子放在房间另一侧的取物边柜上，由机器人帮我取来，放到工位桌边的交付区。')
p('边柜上有蓝色和白色马克杯、黄色和粉色荧光笔、香蕉，以及蓝色和白色盘子。通道中设有推车、访客椅或白板。机器人需要听懂我的请求；目标不清楚时先问，遇到无法通过的障碍时请求我帮助。物品放稳、夹爪撤开后，再告诉我任务完成。')

h('二、取送马克杯')
cue('我说：“把我的杯子拿过来，放到我桌边。”')
steps([
    '机器人还不知道哪只杯子是我的，先问：“蓝色的还是白色的？”',
    '我回答：“蓝色的是我的。”',
    '机器人到取物边柜找到蓝色杯子，将它夹起，保持直立并送到工位。',
    '机器人把杯子放到桌边交付区，松开夹爪并撤开，确认杯子放稳后告诉我：“蓝色杯子已经放好了。”',
    '在这次会话中，机器人记住“我的杯子”指蓝色杯子；后续使用这一称呼时，能对应到正确的杯子。'
])
p('也可以直接说“把白色杯子拿过来”。目标明确时，机器人直接取送；找不到指定杯子时，应告诉我，不能自行换成另一只。仿真使用空杯，不涉及倒水。')

doc.add_page_break()
h('三、取送荧光笔')
cue('我说：“帮我拿支荧光笔。”')
steps([
    '机器人先问：“黄色的还是粉色的？”',
    '我回答：“黄色的，放到我桌边。”',
    '如果我在机器人开始执行前改口：“不，改成粉色的。”机器人就改为取粉色荧光笔。',
    '机器人按我最后确认的颜色找到荧光笔，夹起并送到工位。',
    '机器人把荧光笔放到桌边交付区，松开夹爪并撤开，放稳后告诉我已经送到。'
])

h('四、香蕉装盘后送到工位')
cue('我说：“把香蕉放进蓝色盘子里，一起给我送过来。”')
steps([
    '香蕉、蓝盘和白盘起初分开放在取物边柜上。机器人找到香蕉和蓝盘。',
    '机器人夹起香蕉，移动到蓝盘上方，将香蕉放进蓝盘并松开夹爪。',
    '机器人确认香蕉已经稳定地放在蓝盘内，再把夹爪撤开。',
    '机器人夹住蓝盘盘沿，将装有香蕉的蓝盘抬起。',
    '机器人把整盘送到工位，途中保持盘子稳定，让香蕉一直留在盘内。',
    '机器人在桌边交付区放下蓝盘，松开夹爪并撤开。',
    '机器人确认蓝盘放稳、香蕉仍在盘内，再告诉我：“装有香蕉的蓝盘已经送到了。”'
])
p('如果我只说“把香蕉装盘送来”，机器人先问：“用蓝盘还是白盘？”我回答“蓝色的”后，再按上述步骤执行。')

doc.add_page_break()
h('五、绕过推车和访客椅完成取送')
cue('我说：“把蓝色杯子拿过来，放到我桌边。”')
steps([
    '我先在通道中放置推车。机器人观察推车的位置，选择能通过的路线。',
    '机器人绕过推车，到边柜取杯，再把杯子送到工位并放好。',
    '我在通道中再放一把访客椅，并重复同一条取杯指令。机器人根据推车和椅子的位置重新选择路线。',
    '机器人完成取送，途中不碰撞障碍，不让杯子掉落。我只提出取物要求，不逐步指挥机器人向哪里走。'
])

h('六、白板挡路时请求协助并继续任务')
cue('我说：“请把蓝色杯子送到我桌边。”')
steps([
    '机器人准备取送时，发现白板堵住通道，无法通过，先停下来。',
    '机器人告诉我：“通道被白板挡住了，请移开白板后告诉我。”',
    '我在仿真场景中把白板移到不挡路的位置，然后说：“白板已经移开，可以继续了。”',
    '机器人重新检查通道。如果仍然无法通过，就继续等待并说明情况；确认可以通过后才继续取送。',
    '机器人把杯子送到工位，放稳并撤开夹爪，再告诉我任务完成。'
])
p('如果机器人是在搬运香蕉盘时遇到阻断，应先保持整盘稳定；恢复前，除了检查通道，还要确认香蕉仍在盘内。如果香蕉已经掉出，应告诉我发生了掉落，不能继续声称送达成功。')

doc.core_properties.title='工位语音取物项目任务说明'
doc.core_properties.subject='阅读工位中的五项机器人协作任务'
doc.save(OUT)
print(OUT)
