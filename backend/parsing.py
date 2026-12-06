"""Extract original content with source coordinates. No synthetic fallback."""
import csv
import io
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Callable, Optional

MAX_TEXT = 5_000_000
MAX_PAGES = 200
MAX_CELLS = 200_000

class ParseError(ValueError):
    pass

def check_archive(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            if sum(i.file_size for i in archive.infolist()) > 200 * 1024 * 1024:
                raise ParseError('文档解压后超过 200 MB，请拆分')

def table_text(rows):
    return '\n'.join(' | '.join(str(v).replace('\n', ' ') if v is not None else '' for v in row) for row in rows)

def parse_file(path: Path, ocr: Optional[Callable] = None):
    suffix = path.suffix.lower()
    blocks = []
    def add(text, page=None, location='', kind='text'):
        text = text.strip()
        if text:
            blocks.append(dict(text=text, page=page, location=location, kind=kind))
        if sum(len(b['text']) for b in blocks) > MAX_TEXT:
            raise ParseError('提取文字超过 500 万字符，请拆分文件')
    try:
        if suffix in ('.md', '.csv'):
            raw = path.read_bytes()
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = raw.decode('gb18030')
            if suffix == '.csv':
                rows = list(csv.reader(io.StringIO(text)))
                if sum(len(row) for row in rows) > MAX_CELLS:
                    raise ParseError('表格超过 20 万单元格，请拆分')
                for i in range(0, len(rows), 50):
                    add(table_text(rows[i:i+50]), location=f'行 {i+1}–{min(i+50,len(rows))}', kind='table')
            else:
                add(text, location='Markdown 正文')
        elif suffix == '.pdf':
            import pymupdf
            with pymupdf.open(path) as pdf:
                if pdf.needs_pass:
                    raise ParseError('PDF 已加密，请先解密')
                if len(pdf) > MAX_PAGES:
                    raise ParseError('PDF 超过 200 页，请拆分')
                for i, page in enumerate(pdf):
                    text = page.get_text(sort=True).strip()
                    add(text, i+1, f'第 {i+1} 页')
                    for j, table in enumerate(page.find_tables().tables):
                        add(table_text(table.extract()), i+1, f'第 {i+1} 页 · 表格 {j+1}', 'table')
                    if not text:
                        if not ocr:
                            raise ParseError(f'第 {i+1} 页需要云端 OCR，请启用并配置 OCR 模型')
                        image = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5))
                        add(ocr(image.tobytes('png'), 'image/png'), i+1, f'第 {i+1} 页 · OCR', 'ocr')
                    elif ocr:
                        for j, image_info in enumerate(page.get_images(full=True)):
                            image = pdf.extract_image(image_info[0])
                            add(ocr(image['image'], 'image/' + image['ext']), i+1, f'第 {i+1} 页 · 图片 {j+1}', 'ocr')
        elif suffix == '.docx':
            from docx import Document
            from docx.oxml.ns import qn
            from docx.table import Table
            from docx.text.paragraph import Paragraph
            check_archive(path)
            doc = Document(path)
            for i, element in enumerate(doc.element.body):
                if element.tag == qn('w:p'):
                    add(Paragraph(element, doc).text, location=f'段落 {i+1}')
                elif element.tag == qn('w:tbl'):
                    table = Table(element, doc)
                    add(table_text([[cell.text for cell in row.cells] for row in table.rows]), location=f'表格 {i+1}', kind='table')
            if ocr:
                for rel in doc.part.rels.values():
                    if 'image' in rel.reltype and not rel.is_external:
                        add(ocr(rel.target_part.blob, rel.target_part.content_type), location='Word 内嵌图片', kind='ocr')
        elif suffix == '.doc':
            if sys.platform != 'darwin':
                raise ParseError('旧版 DOC 需先转换为 DOCX；当前环境没有转换器')
            result = subprocess.run(['/usr/bin/textutil', '-convert', 'txt', '-stdout', str(path)], capture_output=True, timeout=60)
            if result.returncode:
                raise ParseError('DOC 转换失败，请转换为 DOCX 后上传')
            add(result.stdout.decode('utf-8'), location='DOC 正文（无可靠页码）')
        elif suffix in ('.xlsx', '.xls'):
            check_archive(path)
            count = 0
            if suffix == '.xlsx':
                from openpyxl import load_workbook
                book = load_workbook(path, read_only=True, data_only=True)
                try:
                    for page, sheet in enumerate(book.worksheets, 1):
                        pending, start = [], 1
                        for row_number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                            count += len(row)
                            if count > MAX_CELLS:
                                raise ParseError('表格超过 20 万单元格，请拆分')
                            pending.append(row)
                            if len(pending) == 50:
                                add(table_text(pending), None, f'{sheet.title} · 行 {start}–{row_number}', 'table'); pending = []; start = row_number+1
                        if pending:
                            add(table_text(pending), None, f'{sheet.title} · 行 {start}–{start+len(pending)-1}', 'table')
                finally:
                    book.close()
            else:
                import xlrd
                book = xlrd.open_workbook(path, on_demand=True)
                try:
                    for page, sheet in enumerate(book.sheets(), 1):
                        count += sheet.nrows * sheet.ncols
                        if count > MAX_CELLS:
                            raise ParseError('表格超过 20 万单元格，请拆分')
                        for start in range(0, sheet.nrows, 50):
                            add(table_text([sheet.row_values(i) for i in range(start,min(start+50,sheet.nrows))]), None, f'{sheet.name} · 行 {start+1}–{min(start+50,sheet.nrows)}', 'table')
                finally:
                    book.release_resources()
        else:
            from PIL import Image
            with Image.open(path) as image:
                image.verify()
            if not ocr:
                raise ParseError('图片需要云端 OCR，请配置 OCR 模型后启用')
            mime = {'.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.png':'image/png', '.webp':'image/webp'}[suffix]
            add(ocr(path.read_bytes(), mime), location='图片 OCR', kind='ocr')
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f'文件无法解析（{type(exc).__name__}），请检查格式与内容') from None
    if not blocks:
        raise ParseError('未提取到正文，文件可能为空、含图片或已损坏')
    return blocks

def split_blocks(blocks, size, overlap, strategy='structure'):
    if not 0 <= overlap < size:
        raise ParseError('重叠必须小于分块长度')
    chunks = []
    for block in blocks:
        text = block['text']
        start = 0
        while start < len(text):
            end = min(start+size, len(text))
            if end < len(text) and strategy != 'length':
                # Keep a table row/paragraph whole whenever it fits the target window.
                boundary = text.rfind('\n', start+size//2, end)
                if boundary > start+overlap:
                    end = boundary+1
            part = text[start:end].strip()
            if part:
                chunks.append(dict(text=part, page=block['page'], location=block['location'], kind=block['kind'], start=start))
            if end >= len(text):
                break
            next_start = end-overlap
            if strategy == 'table' and block['kind'] == 'table':
                line_start = text.rfind('\n', start+1, next_start)
                if line_start >= start:
                    next_start = line_start+1
            start = max(start+1, next_start)
    if len(chunks) > 20000:
        raise ParseError('分块超过 2 万条，请增大分块长度或拆分资料')
    return chunks
