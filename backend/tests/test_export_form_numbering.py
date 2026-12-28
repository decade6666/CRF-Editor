"""表单标题原生 Word 编号（numPr 引用文档内单层 decimal 列表）的聚焦回归。

正文标题文本必须是原始表单名，序号由 Word 原生编号呈现；目录缓存的展示文本
仍保留带序号的显示串。含 OOXML 定义校验、共享序列、空项目、双版式/aCRF、
Word 导入标题识别与 LibreOffice 真实渲染的编辑重算回归。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.models import Base
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.services import toc_pagination
from src.services.export_service import ExportService

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db_session:
        yield db_session

    engine.dispose()


def create_project(session: Session, name: str = "编号项目") -> Project:
    project = Project(name=name, version="v1.0")
    session.add(project)
    session.flush()
    return project


def create_form(
    session: Session,
    project_id: int,
    name: str,
    order_index: int,
    *,
    domain: str | None = None,
) -> Form:
    form = Form(project_id=project_id, name=name, code=f"{name}_CODE", order_index=order_index, domain=domain)
    session.add(form)
    session.flush()
    return form


def create_text_field(session: Session, project_id: int, variable_name: str) -> FieldDefinition:
    field_definition = FieldDefinition(
        project_id=project_id,
        variable_name=variable_name,
        label=variable_name,
        field_type="文本",
    )
    session.add(field_definition)
    session.flush()
    return field_definition


def attach_field(session: Session, form_id: int, field_definition_id: int, order_index: int, *, inline: bool = False):
    form_field = FormField(
        form_id=form_id,
        field_definition_id=field_definition_id,
        order_index=order_index,
        inline_mark=1 if inline else 0,
    )
    session.add(form_field)
    session.flush()
    return form_field


def export_document(session: Session, project_id: int, path: Path, *, annotated: bool = False) -> Document:
    ok = ExportService(session).export_project_to_word(project_id, str(path), annotated=annotated)
    assert ok is True
    return Document(path)


def heading_paragraphs(doc: Document) -> list:
    """按文档顺序返回 Heading 1 正文标题段落（跳过含域代码的目录条目段）。"""
    return [
        paragraph
        for paragraph in doc.paragraphs
        if paragraph.style is not None
        and paragraph.style.style_id == "Heading1"
        and not any(True for _ in paragraph._p.iter(qn("w:fldChar")))
    ]


def numpr_of(paragraph) -> tuple[int, int] | None:
    """返回段落 pPr 上的 (ilvl, numId)；无显式编号时返回 None。"""
    p_pr = paragraph._p.find(qn("w:pPr"))
    if p_pr is None:
        return None
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is None:
        return None
    ilvl = num_pr.find(qn("w:ilvl"))
    num_id = num_pr.find(qn("w:numId"))
    if ilvl is None or num_id is None:
        return None
    return int(ilvl.get(qn("w:val"))), int(num_id.get(qn("w:val")))


def numbering_tree(docx_path: Path) -> etree._Element:
    with zipfile.ZipFile(docx_path) as archive:
        return etree.fromstring(archive.read("word/numbering.xml"))


def form_abstract_num_for(tree: etree._Element, num_id: int) -> etree._Element:
    """按正文 numId 解析其引用的 abstractNum 定义（引用必须真实存在）。"""
    num = next(node for node in tree.xpath(f"//w:num[@w:numId='{num_id}']", namespaces=NS))
    abstract_id = num.find(qn("w:abstractNumId")).get(qn("w:val"))
    return next(node for node in tree.xpath(f"//w:abstractNum[@w:abstractNumId='{abstract_id}']", namespaces=NS))


def assert_single_level_decimal_definition(abstract: etree._Element) -> None:
    level = abstract.find(qn("w:lvl"))
    assert level is not None
    assert level.get(qn("w:ilvl")) == "0"
    assert level.find(qn("w:start")).get(qn("w:val")) == "1"
    assert level.find(qn("w:numFmt")).get(qn("w:val")) == "decimal"
    assert level.find(qn("w:suff")).get(qn("w:val")) == "space"
    assert level.find(qn("w:lvlText")).get(qn("w:val")) == "%1."
    # 编号标签字符格式：显式 rFonts 压过 Heading 1 的主题字体，使标签与标题文本同字体
    r_fonts = level.find(qn("w:rPr")).find(qn("w:rFonts"))
    assert r_fonts is not None
    assert r_fonts.get(qn("w:ascii")) == ExportService.FONT_ASCII
    assert r_fonts.get(qn("w:hAnsi")) == ExportService.FONT_ASCII
    assert r_fonts.get(qn("w:eastAsia")) == ExportService.FONT_EAST_ASIA


def split_scaffold_and_forms(doc: Document) -> tuple:
    """返回 (表单访视分布图脚手架标题段, 其余表单标题段列表)。

    按底层 XML 元素身份区分段落（python-docx 每次访问都会新建包装对象）。
    """
    headings = heading_paragraphs(doc)
    scaffold = next(
        (p for p in headings if p.text.strip() == "表单访视分布图" and numpr_of(p) is None),
        None,
    )
    assert scaffold is not None, "未找到无编号的表单访视分布图脚手架标题"
    return scaffold, [p for p in headings if p._p is not scaffold._p]


def test_export_form_title_uses_raw_name_with_native_numbering(session: Session, tmp_path: Path) -> None:
    project = create_project(session)
    create_form(session, project.id, "生命体征", 1)
    create_form(session, project.id, "实验室", 2)

    path = tmp_path / "native.docx"
    doc = export_document(session, project.id, path)

    scaffold, form_headings = split_scaffold_and_forms(doc)
    assert [p.text.strip() for p in form_headings] == ["生命体征", "实验室"]

    for heading in form_headings:
        numpr = numpr_of(heading)
        assert numpr is not None, f"表单标题缺少原生 numPr: {heading.text!r}"
        assert numpr[0] == 0

    assert numpr_of(scaffold) is None

    tree = numbering_tree(path)
    shared_num_id = numpr_of(form_headings[0])[1]
    assert_single_level_decimal_definition(form_abstract_num_for(tree, shared_num_id))


def test_export_forms_share_one_numbering_instance_across_many_forms(session: Session, tmp_path: Path) -> None:
    project = create_project(session)
    for index in range(1, 13):
        create_form(session, project.id, f"表单{index}", index)

    path = tmp_path / "many-forms.docx"
    doc = export_document(session, project.id, path)

    scaffold, form_headings = split_scaffold_and_forms(doc)
    assert len(form_headings) == 12

    num_ids = {numpr_of(heading)[1] for heading in form_headings}
    assert len(num_ids) == 1, "全部表单标题必须共享同一条编号实例"
    assert all(numpr_of(heading)[0] == 0 for heading in form_headings)

    tree = numbering_tree(path)
    shared_num_id = next(iter(num_ids))
    instances = tree.xpath(f"//w:num[@w:numId='{shared_num_id}']", namespaces=NS)
    assert len(instances) == 1, "共享 numId 只应定义一次"
    assert_single_level_decimal_definition(form_abstract_num_for(tree, shared_num_id))


def test_export_reused_service_instance_rebuilds_valid_numbering(session: Session, tmp_path: Path) -> None:
    project = create_project(session)
    create_form(session, project.id, "生命体征", 1)

    service = ExportService(session)
    paths = [tmp_path / "first.docx", tmp_path / "second.docx"]
    for path in paths:
        assert service.export_project_to_word(project.id, str(path)) is True

    for path in paths:
        doc = Document(path)
        scaffold, form_headings = split_scaffold_and_forms(doc)
        assert [p.text.strip() for p in form_headings] == ["生命体征"]

        num_ids = {numpr_of(heading)[1] for heading in form_headings}
        assert len(num_ids) == 1
        tree = numbering_tree(path)
        abstract = form_abstract_num_for(tree, next(iter(num_ids)))
        assert_single_level_decimal_definition(abstract)
        # 每份新文档的列表都从 1 重新计数
        assert abstract.find(qn("w:lvl")).find(qn("w:start")).get(qn("w:val")) == "1"


def test_export_preserves_numeric_prefix_names_and_flow_heading_collision(
    session: Session,
    tmp_path: Path,
) -> None:
    project = create_project(session)
    create_form(session, project.id, "1. 特殊量表", 1)
    create_form(session, project.id, "表单访视分布图", 2)

    path = tmp_path / "collision.docx"
    doc = export_document(session, project.id, path)

    scaffold, form_headings = split_scaffold_and_forms(doc)
    assert [p.text.strip() for p in form_headings] == ["1. 特殊量表", "表单访视分布图"]
    assert all(numpr_of(heading) is not None for heading in form_headings)

    collision = form_headings[1]
    assert collision.text.strip() == scaffold.text.strip()
    assert numpr_of(collision) is not None and numpr_of(scaffold) is None


def test_export_empty_project_keeps_no_numbered_heading(session: Session, tmp_path: Path) -> None:
    project = create_project(session)

    path = tmp_path / "empty.docx"
    doc = export_document(session, project.id, path)

    assert all(numpr_of(paragraph) is None for paragraph in doc.paragraphs)
    assert any(paragraph.text.strip() == "表单访视分布图" for paragraph in heading_paragraphs(doc))


def test_export_native_numbering_in_both_layout_families_and_annotated_mode(
    session: Session,
    tmp_path: Path,
) -> None:
    project = create_project(session)
    legacy_form = create_form(session, project.id, "纵版表单", 1)
    attach_field(session, legacy_form.id, create_text_field(session, project.id, "LEGACY_REG").id, 1)

    # 1 个普通字段 + 5 个连续 inline 字段 → mixed_landscape 版式
    mixed_form = create_form(session, project.id, "混排横向表单", 2, domain="QS")
    attach_field(session, mixed_form.id, create_text_field(session, project.id, "MIXED_REG").id, 1)
    for index in range(1, 6):
        attach_field(
            session,
            mixed_form.id,
            create_text_field(session, project.id, f"MIXED_INLINE_{index}").id,
            1 + index,
            inline=True,
        )

    path = tmp_path / "layouts.docx"
    doc = export_document(session, project.id, path, annotated=True)

    scaffold, form_headings = split_scaffold_and_forms(doc)
    assert [p.text.strip() for p in form_headings] == ["纵版表单", "混排横向表单"]
    assert all(numpr_of(heading) is not None for heading in form_headings)
    assert numpr_of(scaffold) is None


def test_export_toc_entries_keep_numbered_display_text_while_body_titles_stay_raw(
    session: Session,
    tmp_path: Path,
) -> None:
    project = create_project(session)
    create_form(session, project.id, "生命体征", 1)
    create_form(session, project.id, "实验室", 2)

    path = tmp_path / "toc-display.docx"
    doc = export_document(session, project.id, path)

    toc_display_texts: list[str] = []
    for paragraph in doc.paragraphs:
        for hyperlink in paragraph._p.findall(qn("w:hyperlink")):
            anchor = hyperlink.get(qn("w:anchor")) or ""
            if anchor.startswith("_Toc"):
                text = "".join(node.text or "" for node in hyperlink.iter(qn("w:t")))
                toc_display_texts.append(text)

    assert toc_display_texts == ["表单访视分布图", "1. 生命体征", "2. 实验室"]

    _, form_headings = split_scaffold_and_forms(doc)
    assert [p.text.strip() for p in form_headings] == ["生命体征", "实验室"]


def test_export_titles_recognized_by_word_import_title_detector(session: Session, tmp_path: Path) -> None:
    from src.services.docx_import_service import _is_form_title

    project = create_project(session)
    long_name = "长" * 31
    create_form(session, project.id, "生命体征", 1)
    create_form(session, project.id, long_name, 2)

    path = tmp_path / "import-recognition.docx"
    doc = export_document(session, project.id, path)

    recognized: dict[str, str | None] = {}
    for paragraph in heading_paragraphs(doc):
        numpr = numpr_of(paragraph)
        if numpr is not None:
            recognized[paragraph.text.strip()] = _is_form_title(paragraph._p)

    assert recognized["生命体征"] == "生命体征"
    # 既有 30 字符短名限制保持不变：超长原生标题不参与导入识别
    assert recognized[long_name] is None


def test_export_keeps_existing_numbering_definitions_and_abstract_before_num_order(
    session: Session,
    tmp_path: Path,
) -> None:
    """既有编号定义原样保留，恰好新增一条 abstractNum + 一条 num，且定义先于实例。"""
    project = create_project(session)
    create_form(session, project.id, "生命体征", 1)

    path = tmp_path / "definitions.docx"
    export_document(session, project.id, path)

    fresh_numbering = Document().part.numbering_part.element
    fresh_abstract = {el.get(qn("w:abstractNumId")) for el in fresh_numbering.findall(qn("w:abstractNum"))}
    fresh_nums = {el.get(qn("w:numId")) for el in fresh_numbering.findall(qn("w:num"))}

    tree = numbering_tree(path)
    exported_abstract = [el.get(qn("w:abstractNumId")) for el in tree.findall(qn("w:abstractNum"))]
    exported_nums = [el.get(qn("w:numId")) for el in tree.findall(qn("w:num"))]

    assert fresh_abstract <= set(exported_abstract), "既有 abstractNum 定义丢失"
    assert fresh_nums <= set(exported_nums), "既有 num 实例丢失"
    assert len(exported_abstract) == len(fresh_abstract) + 1, "应恰好新增一条 abstractNum"
    assert len(exported_nums) == len(fresh_nums) + 1, "应恰好新增一条 num"

    # 文档序：所有 abstractNum 必须先于所有 num
    child_tags = [etree.QName(child).localname for child in tree if isinstance(child.tag, str)]
    assert "abstractNum" in child_tags and "num" in child_tags
    assert max(i for i, tag in enumerate(child_tags) if tag == "abstractNum") < child_tags.index("num")


@pytest.mark.skipif(
    toc_pagination.find_libreoffice() is None,
    reason="需要 LibreOffice 渲染真实字体",
)
def test_native_number_label_font_matches_ascii_title_font(session: Session, tmp_path: Path) -> None:
    """渲染后正文标题的编号标签字体必须与 ASCII 标题文本字体一致。

    Heading 1 样式携带主题字体（asciiTheme=majorHAnsi → LibreOffice 下的
    Calibri）；若编号级别未显式声明 rFonts，标签会落到主题字体而与标题文本
    的 Times New Roman 不一致。只比较两个字体名彼此相等（不硬编码字体名），
    且只取 14pt 正文标题文本块（目录条目为 10.5pt，不参与比较）。
    """
    import pypdf

    project = create_project(session)
    create_form(session, project.id, "Vital Signs", 1)

    path = tmp_path / "label-font.docx"
    export_document(session, project.id, path)

    soffice = toc_pagination.find_libreoffice()
    pdf_path = toc_pagination._render_pdf(soffice, str(path), str(tmp_path))
    assert pdf_path, "LibreOffice 渲染失败"

    chunks: list[tuple[float, str, str]] = []

    def visitor(text: str, cm, tm, font_dict, font_size: float) -> None:
        if text.strip() and font_dict is not None:
            base_font = str(font_dict.get("/BaseFont") or "")
            # 去掉子集前缀（如 /BAAAAA+），仅比较基础字体名
            chunks.append((round(font_size, 1), text, re.sub(r"^/[A-Z]{6}\+", "", base_font)))

    for page in pypdf.PdfReader(pdf_path).pages:
        page.extract_text(visitor_text=visitor)

    heading_chunks = [(text, font) for size, text, font in chunks if size == 14.0]
    assert heading_chunks, "未在渲染结果中找到 14pt 正文标题"
    label_fonts = {font for text, font in heading_chunks if "1." in text}
    title_fonts = {font for text, font in heading_chunks if "Vital" in text}
    assert label_fonts, "未找到编号标签文本"
    assert title_fonts, "未找到标题文本"
    assert label_fonts == title_fonts, f"编号标签字体 {label_fonts} 与标题文本字体 {title_fonts} 不一致"


def _toc_entry_page_numbers(doc: Document) -> list[str]:
    """提取每条目录条目 PAGEREF 域的页码文本（页码是条目段落最后一个 w:t）。"""
    numbers: list[str] = []
    for paragraph in doc.paragraphs:
        has_toc_anchor = any(
            (hl.get(qn("w:anchor")) or "").startswith("_Toc") for hl in paragraph._p.findall(qn("w:hyperlink"))
        )
        if not has_toc_anchor:
            continue
        texts = [t.text or "" for t in paragraph._p.iter(qn("w:t"))]
        numbers.append(texts[-1] if texts else "")
    return numbers


@pytest.mark.skipif(
    toc_pagination.find_libreoffice() is None,
    reason="需要 LibreOffice 渲染真实页码",
)
def test_rendered_export_separates_scaffold_heading_from_same_named_form(
    session: Session,
    tmp_path: Path,
) -> None:
    """真实渲染导出：与固定标题同名的表单不得复用脚手架标题的页面。

    含自带数字前缀的表单名与同名表单的导出，其原生编号大纲键与写死的
    目录页码必须与渲染结果逐条一致。
    """
    project = create_project(session)
    create_form(session, project.id, "1. 特殊量表", 1)
    create_form(session, project.id, "表单访视分布图", 2)

    output_path = tmp_path / "rendered-collision.docx"
    ok = ExportService(session).export_project_to_word(
        project.id,
        str(output_path),
        bake_toc_page_numbers=True,
    )
    assert ok is True

    pages = toc_pagination.compute_heading_pages(str(output_path))
    expected_keys = ("表单访视分布图", "1. 1. 特殊量表", "2. 表单访视分布图")
    assert all(key in pages for key in expected_keys), f"大纲缺少预期键: {sorted(set(expected_keys) - set(pages))}"
    # 同名表单必须渲染在脚手架标题之后的页面
    assert pages["2. 表单访视分布图"] > pages["表单访视分布图"]

    # 目录条目（按目录顺序）页码与渲染页码逐条一致，且不得退化为回退值
    numbers = _toc_entry_page_numbers(Document(output_path))
    assert numbers == [str(pages[key]) for key in expected_keys]


@pytest.mark.skipif(
    toc_pagination.find_libreoffice() is None,
    reason="需要 LibreOffice 渲染真实重算标签",
)
def test_native_numbering_relabels_after_delete_move_insert_edits(session: Session, tmp_path: Path) -> None:
    project = create_project(session)
    for name in ("编号甲", "编号乙", "编号丙"):
        create_form(session, project.id, name, 0)

    base_path = tmp_path / "edit-base.docx"
    export_document(session, project.id, base_path)

    # 删除中间标题：剩余表单在同一编号序列内自动重排为 1.、2.
    deleted_path = tmp_path / "edit-deleted.docx"
    doc = Document(base_path)
    for paragraph in heading_paragraphs(doc):
        if paragraph.text.strip() == "编号乙":
            paragraph._p.getparent().remove(paragraph._p)
    doc.save(str(deleted_path))
    pages = toc_pagination.compute_heading_pages(str(deleted_path))
    assert "1. 编号甲" in pages
    assert "2. 编号丙" in pages
    assert "3. 编号丙" not in pages
    assert "2. 编号乙" not in pages

    # 移动标题：标签跟随新顺序重算
    moved_path = tmp_path / "edit-moved.docx"
    doc = Document(base_path)
    paragraphs = {p.text.strip(): p for p in heading_paragraphs(doc)}
    paragraphs["编号乙"]._p.addnext(paragraphs["编号甲"]._p)
    doc.save(str(moved_path))
    pages = toc_pagination.compute_heading_pages(str(moved_path))
    assert "1. 编号乙" in pages
    assert "2. 编号甲" in pages

    # 中间插入同序列新标题：后续编号整体后移重算
    inserted_path = tmp_path / "edit-inserted.docx"
    doc = Document(base_path)
    paragraphs = {p.text.strip(): p for p in heading_paragraphs(doc)}
    existing_num_id = numpr_of(paragraphs["编号甲"])[1]
    appended = doc.add_heading("编号丁", level=1)
    num_pr = appended._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val = 0
    num_pr.get_or_add_numId().val = existing_num_id
    paragraphs["编号乙"]._p.addprevious(appended._p)
    doc.save(str(inserted_path))
    pages = toc_pagination.compute_heading_pages(str(inserted_path))
    assert "1. 编号甲" in pages
    assert "2. 编号丁" in pages
    assert "3. 编号乙" in pages
    assert "4. 编号丙" in pages
