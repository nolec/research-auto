"""Synthetic Korean DOCX for one bounded local conversion trial."""
import sys
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.oxml.ns import qn


CHAPTERS = [
    ('기록을 시작하는 날', '기록의 목적', '첫 기록'),
    ('하루를 돌아보는 방법', '하루의 변화', '저녁 기록'),
    ('작업을 작은 단위로 나누기', '작업의 범위', '작업 기록'),
    ('자료를 찾기 쉽게 정돈하기', '자료의 위치', '분류 기록'),
    ('자주 쓰는 절차를 다듬기', '반복 절차', '절차 기록'),
    ('다음 주를 준비하는 시간', '다음 날의 준비', '계획 기록'),
]


def build(destination):
    doc = Document()
    doc.core_properties.title = '작은 기록의 정리'
    doc.core_properties.author = '가상 원고 제작팀'
    doc.core_properties.language = 'ko'
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.top_margin = sec.bottom_margin = Inches(.85)
    sec.left_margin = sec.right_margin = Inches(.9)
    for name, size in [('Normal', 11), ('Title', 22), ('Heading 1', 17), ('Heading 2', 13)]:
        s = doc.styles[name]
        s.font.name = 'Apple SD Gothic Neo'
        s.font.size = Pt(size)
        s.font.color.rgb = RGBColor(0,0,0)
        s.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), 'Apple SD Gothic Neo')
        s.paragraph_format.space_after = Pt(7)
        s.paragraph_format.line_spacing = 1.25
    doc.styles['Title'].font.bold = True
    doc.add_paragraph('작은 기록의 정리', style='Title')
    doc.add_paragraph('하루의 작은 기록을 모으고 다시 찾아 읽는 방법을 살펴본다. 각 장은 기록을 남기기 위한 간단한 연습과 생각할 거리를 담았다.')
    for index, (chapter, topic, label) in enumerate(CHAPTERS, 1):
        doc.add_heading(f'{index}장 {chapter}', 1)
        for part in range(1,4):
            doc.add_heading(f'{part}절 {topic} 연습', 2)
            for case in range(1,6 if part < 3 else 5):
                p = doc.add_paragraph()
                p.add_run(f'{label} {index}-{part}-{case:02d}. ')
                p.add_run('관찰한 사실').bold = True
                p.add_run(f'과 그때 든 생각은 서로 구분한다. {topic}을 정리할 때는 처음에 보였던 모습과 시간이 지나 달라진 모습을 함께 적어 둔다. 사람이 기억할 수 있는 범위는 상황마다 달라지므로, 짧은 기록을 남겨 놓으면 나중에 어떤 판단을 했는지 차분하게 다시 확인할 수 있다. ')
                p.add_run('아직 모르는 부분').italic = True
                p.add_run('은 빈칸으로 두고, 새로운 사실을 확인한 뒤 채운다. 기록을 마친 다음에는 첫 문장과 마지막 문장을 읽으며 뜻이 바뀌지 않았는지 확인한다. 오늘 적은 내용에 이어서 내일 확인할 질문 하나를 남겨 보자. 숫자 123과 영문 Notes, 따옴표 “기록”, 괄호(연습), 기호 &도 함께 읽어 본다.')
    n = sum(len(p.text) for p in doc.paragraphs)
    if not 20000 <= n <= 30000:
        raise ValueError(f'Unexpected fixture length: {n}')
    if destination.exists():
        raise FileExistsError(destination)
    doc.save(destination)
    print(f'paragraphs={len(doc.paragraphs)} characters={n}')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
