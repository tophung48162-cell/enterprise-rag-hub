from pathlib import Path
import pytest
from backend.parsing import parse_file,split_blocks,ParseError

def test_actual_formats(tmp_path):
    from docx import Document
    from openpyxl import Workbook
    import pymupdf
    word=Document(); word.add_paragraph('真实 Word 正文'); table=word.add_table(rows=1,cols=2);table.cell(0,0).text='报销';table.cell(0,1).text='600';word.save(tmp_path/'test.docx')
    blocks=parse_file(tmp_path/'test.docx');assert '真实 Word 正文' in blocks[0]['text'];assert blocks[1]['kind']=='table'
    book=Workbook();book.active.title='费用标准';book.active.append(['城市','标准']);book.active.append(['北京',600]);book.save(tmp_path/'test.xlsx')
    blocks=parse_file(tmp_path/'test.xlsx');assert '600' in blocks[0]['text'];assert '费用标准' in blocks[0]['location']
    pdf=pymupdf.open();pdf.new_page().insert_text((50,50),'Actual PDF content');pdf.new_page().insert_text((50,50),'Second page');pdf.save(tmp_path/'test.pdf');pdf.close()
    blocks=parse_file(tmp_path/'test.pdf');assert blocks[1]['page']==2 and 'Second page' in blocks[1]['text']
    (tmp_path/'test.csv').write_text('城市,标准\n北京,600',encoding='utf-8');assert '北京 | 600' in parse_file(tmp_path/'test.csv')[0]['text']

def test_scan_image_and_corruption(tmp_path):
    from PIL import Image
    import pymupdf
    Image.new('RGB',(40,40),'white').save(tmp_path/'test.png')
    with pytest.raises(ParseError,match='需要云端 OCR'):parse_file(tmp_path/'test.png')
    assert parse_file(tmp_path/'test.png',lambda b,m:'识别文字')[0]['text']=='识别文字'
    pdf=pymupdf.open();pdf.new_page();pdf.save(tmp_path/'scan.pdf');pdf.close()
    with pytest.raises(ParseError,match='需要云端 OCR'):parse_file(tmp_path/'scan.pdf')
    assert parse_file(tmp_path/'scan.pdf',lambda b,m:'扫描文字')[0]['page']==1
    (tmp_path/'bad.docx').write_bytes(b'not a docx')
    with pytest.raises(ParseError):parse_file(tmp_path/'bad.docx')

def test_source_and_repeated_rechunk_are_stable():
    blocks=[dict(text='abcdefghij',page=2,location='第 2 页',kind='text')]
    first=split_blocks(blocks,6,2)
    assert [c['text'] for c in first]==['abcdef','efghij']
    assert first==split_blocks(blocks,6,2)
    assert all(c['page']==2 for c in first)
