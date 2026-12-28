"""Word export equality + timing check (throwaway DB, no repo writes).

usage: python export_check.py <backend dir> <out.json>            # record
       python export_check.py <backend dir> <out.json> <base.json> # record and compare
"""

import hashlib, json, os, pathlib, sys, tempfile, time, zipfile

backend, out = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve()
base = json.loads(pathlib.Path(sys.argv[3]).read_text()) if len(sys.argv) > 3 else None
tmp = tempfile.mkdtemp(prefix="crf-export-check-")
os.environ.update(
    CRF_DATABASE_PATH=f"{tmp}/a.db",
    CRF_STORAGE_UPLOAD_PATH=f"{tmp}/up",
    CRF_DISABLE_BACKGROUND_JOBS="1",
    CRF_AUTH_SECRET_KEY=os.urandom(24).hex(),
)
sys.path.insert(0, str(backend))
import src.config as c

c.CONFIG_FILE = pathlib.Path(tmp) / "none.yaml"
assert c.get_config().db_path.startswith(tmp)
from sqlalchemy.orm import Session
from src.database import get_engine, init_db
from src.models.codelist import CodeList, CodeListOption
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services.export_service import ExportService

init_db()
KINDS = {
    0: "单选",
    3: "单选（纵向）",
    6: "多选",
    9: "日期",
    12: "标签",
    15: "数值",
    18: "多选（纵向）",
}
with Session(get_engine()) as s:
    u = User(username="bench")
    s.add(u)
    s.flush()
    p = Project(name="p", version="1", owner_id=u.id, order_index=1, db_type="赛美斯")
    s.add(p)
    s.flush()
    cl = CodeList(project_id=p.id, name="c", code="C", order_index=1)
    s.add(cl)
    s.flush()
    for j in range(6):
        s.add(
            CodeListOption(
                codelist_id=cl.id, code=str(j), decode=f"选项{j}", order_index=j + 1
            )
        )
    forms = []
    for i in range(60):
        f = Form(
            project_id=p.id,
            name=f"表单{i}",
            code=f"F{i}",
            order_index=i + 1,
            paper_orientation=("auto", "portrait", "landscape")[i % 3],
        )
        s.add(f)
        s.flush()
        forms.append(f.id)
        for j in range(25):
            kind = KINDS.get(j, "文本")
            fd = FieldDefinition(
                project_id=p.id,
                variable_name=f"V{i}_{j}",
                label=f"字段{i}-{j}",
                field_type=kind,
                codelist_id=cl.id if "选" in kind else None,
                order_index=i * 25 + j + 1,
            )
            s.add(fd)
            s.flush()
            wide = (
                i % 3 == 2
            )  # 12-column inline block on landscape forms, 3 columns elsewhere
            s.add(
                FormField(
                    form_id=f.id,
                    field_definition_id=fd.id,
                    order_index=j + 1,
                    inline_mark=int(5 <= j <= (11 if wide else 7)),
                    bg_color="FFFF00" if j == 13 else None,
                    text_color="FF0000" if j == 13 else None,
                    default_value="a\nb" if j == 14 else None,
                )
            )
        s.add(
            FormField(
                form_id=f.id,
                is_log_row=1,
                order_index=26,
                bg_color="CCCCCC",
                text_color="0000FF",
            )
        )
    for i in range(15):
        v = Visit(project_id=p.id, name=f"访视{i}", code=f"V{i}", sequence=i + 1)
        s.add(v)
        s.flush()
        for k, f in enumerate(forms):
            if (i + k) % 3:
                s.add(VisitForm(visit_id=v.id, form_id=f, sequence=k + 1))
    s.commit()
    pid = p.id

result = {}
for kind in ("ecrf", "acrf"):
    path = f"{tmp}/{kind}.docx"
    with Session(get_engine()) as s:
        t = time.perf_counter()
        assert (
            ExportService(s).export_project_to_word(pid, path, annotated=kind == "acrf")
            is not False
        )
        seconds = round(time.perf_counter() - t, 2)
    with zipfile.ZipFile(path) as z:
        result[kind] = {
            "seconds": seconds,
            "parts": {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()},
        }
    print(kind, seconds, "s", len(result[kind]["parts"]), "parts")
out.write_text(json.dumps(result, indent=1))
if base:
    bad = {
        k: sorted(
            n
            for n in set(base[k]["parts"]) | set(result[k]["parts"])
            if base[k]["parts"].get(n) != result[k]["parts"].get(n)
        )
        for k in result
    }
    print("differing parts:", bad)
    sys.exit(any(bad.values()))
