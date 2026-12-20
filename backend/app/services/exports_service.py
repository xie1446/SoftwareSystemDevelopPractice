# -*- coding: utf-8 -*-
"""导出服务：CSV 流式输出与 XLSX，UTF-8-SIG，列序固定，首行带运行号、参数、数据版本与口径。"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

from ..core.errors import AppError
from ..repositories import runs as run_repo
from ..repositories import stats as stats_repo
from . import snapshot_store, stats_service

KINDS = ("summary", "details", "plans", "students", "reasons",
         "score_distribution", "inversion")
FORMATS = ("csv", "xlsx")

CALIBER = {
    "summary": "学校×批次汇总：有效名额=计划数+调入-调出；实际余额=有效名额-已录取；最低分/末位考生按实际投档录取日志重算",
    "details": "录取明细：按批次、计划、录取顺序输出，包含梯度区间、志愿序号、同分序号、总分",
    "plans": "计划级明细：最低录取分与末位考生为独立字段，无人录取统一显示“无”",
    "students": "全部考生及录取结果（未录取为空）",
    "reasons": "全部未录取考生淘汰原因下钻清单（按引擎判决原因码）",
    "score_distribution": "分数段分布（admitted/unadmitted）与梯度区间分布（按录取梯度档）",
    "inversion": "倒挂分析：同一高中二批子计划最低分 > 三批统招最低分，附二批与三批末位考生",
}


def _meta_line(run: dict, run_id: int, kind: str) -> str:
    data_version = f"year={run['year']},ver=V{run['ver']},data_hash={run.get('data_hash') or 'n/a'}"
    return ("# run_code=%s year=%s ver=%s scope=%s params=%s data_version=%s caliber=%s generated=%s\n"
            % (run["run_code"], run["year"], run["ver"], run["scope_batch"],
               run["param_json"], data_version, CALIBER.get(kind, ""),
               datetime.now().isoformat(timespec="seconds")))


def _collect(rcon, run: dict, run_id: int, kind: str):
    """返回 (列名列表, 数据行列表)。summary 列序保持旧口径 11 列以兼容既有测试。"""
    if kind == "summary":
        cols = ["year", "ver", "school_id", "batch", "plan_cnt", "eff_quota", "admitted",
                "remain", "min_score", "last_student", "last_score"]
        rows = run_repo.summary(rcon, run_id)
        return cols, [[row[col] for col in cols] for row in rows]
    if kind == "details":
        cols = ["run_id", "student_id", "student_name", "junior_name", "batch", "grad_no",
                "vol_no", "plan_id", "school_id", "school_name", "category", "junior_id",
                "seq_no", "total_score", "tie_no"]
        rows = rcon.execute(
            f"SELECT {','.join(cols)} FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no",
            (run_id,)).fetchall()
        return cols, [list(r) for r in rows]
    if kind == "plans":
        items = stats_repo.plan_stats(rcon, run_id)
        old_cols = ["year", "ver", "school_id", "batch", "plan_id", "category", "junior_id",
                    "init_quota", "transfer_in", "transfer_out", "eff_quota", "admitted",
                    "remain", "actual_remain", "rate"]
        new_cols = ["min_score", "min_score_tie_no", "last_student", "last_student_id",
                    "last_score", "last_total_score", "last_vol_no", "last_tie_no",
                    "last_student_tie_no", "last_grad_no", "last_seq_no"]
        cols = old_cols + new_cols
        rows = [[r.get(c) for c in cols] for r in items]
        return cols, rows
    if kind == "students":
        cols = ["student_id", "name", "junior_id", "total_score", "tie_no",
                "admitted_plan_id", "admitted_batch", "admitted_vol_no", "seq_no"]
        rows = rcon.execute(
            "SELECT s.student_id, s.name, s.junior_id, s.total_score, s.tie_no,"
            " a.plan_id, a.batch, a.vol_no, a.seq_no"
            " FROM student s LEFT JOIN admission a"
            "   ON a.student_id=s.student_id AND a.run_id=?"
            " WHERE s.year=? AND s.ver=? ORDER BY s.total_score DESC, s.tie_no, s.student_id",
            (run_id, run["year"], run["ver"])).fetchall()
        return cols, [list(r) for r in rows]
    if kind == "reasons":
        cols = ["student_id", "student_name", "junior_id", "total_score", "tie_no",
                "reason_code", "reason_title"]
        unadm = run_repo.unadmitted(rcon, run_id)
        codes = stats_service.engine.judge_many(
            rcon, run_id, [r["student_id"] for r in unadm])
        rows = []
        for r in unadm:
            code = codes[r["student_id"]]
            rows.append([r["student_id"], r["student_name"], r["junior_id"],
                         r["total_score"], r["tie_no"], code,
                         stats_service.REASON_TITLE.get(code, code)])
        return cols, rows
    if kind == "score_distribution":
        cols = ["kind", "label", "grad_no", "low", "high", "count", "admitted", "share"]
        ver = rcon.execute("SELECT base_l, base_g1, grad_step, grad_cnt FROM sys_version"
                           " WHERE year=? AND ver=?", (run["year"], run["ver"])).fetchone()
        rows = []
        buckets = stats_repo.score_buckets(rcon, run_id, 10)
        total = sum(b.get("admitted", 0) + b.get("unadmitted", 0) for b in buckets) or 1
        for b in buckets:
            low = b["bucket"]
            high = low + 9
            rows.append(["score", f"{low}-{high}", "", low, high,
                         b.get("admitted", 0) + b.get("unadmitted", 0),
                         b.get("admitted", 0),
                         round((b.get("admitted", 0) + b.get("unadmitted", 0)) / total, 4)])
        if ver:
            grads = stats_repo.gradient_buckets(
                rcon, run_id, ver["base_l"], ver["base_g1"], ver["grad_step"], ver["grad_cnt"])
        else:
            grads = []
        total_g = sum(g["admitted"] + g["unadmitted"] for g in grads) or 1
        for g in grads:
            rows.append(["gradient", g["label"], g["grad_no"], g["low"], g["high"],
                         g["admitted"] + g["unadmitted"], g["admitted"],
                         round((g["admitted"] + g["unadmitted"]) / total_g, 4)])
        return cols, rows
    # inversion
    items = stats_repo.inversion(rcon, run_id)
    cols = ["school_id", "school_name", "b2_min_score", "b3_min_score", "gap",
            "b2_last_student", "b2_last_student_id", "b2_last_score", "b2_last_vol_no",
            "b2_last_tie_no", "b3_last_student", "b3_last_student_id", "b3_last_score",
            "b3_last_vol_no", "b3_last_tie_no"]
    rows = []
    for item in items:
        row = []
        for c in cols:
            v = item.get(c)
            row.append("无" if v is None else v)
        rows.append(row)
    return cols, rows


def stream(con, run_id: int, kind: str):
    if kind not in KINDS:
        raise AppError("E-VAL-001", f"未知导出类型 {kind}，可选 {', '.join(KINDS)}")
    run = snapshot_store.ensure_queryable(con, run_id)
    # R-TJ-09 导出首行带运行号、参数快照、数据版本与口径；BOM 让 Excel 按 UTF-8 打开
    yield "\ufeff" + _meta_line(run, run_id, kind)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        cols, rows = _collect(rcon, run, run_id, kind)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    yield _line(buf)
    for row in rows:
        w.writerow(row)
        yield _line(buf)


def _col_letter(idx: int) -> str:
    s = ""
    while idx >= 0:
        s = chr(65 + idx % 26) + s
        idx = idx // 26 - 1
    return s


def _xlsx_bytes(rows: list[list]) -> bytes:
    """最小可用 XLSX（SpreadsheetML）生成器：不依赖第三方库，支持文本/数字/布尔。"""
    sheet_rows = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if val is None:
                continue
            if isinstance(val, bool):
                cells.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
            elif isinstance(val, (int, float)):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                txt = escape(str(val))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="export" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out.getvalue()


def build_xlsx(con, run_id: int, kind: str) -> bytes:
    """生成 XLSX：第 1 行为元信息（运行号/参数/数据版本/口径），第 2 行表头，其后数据。"""
    if kind not in KINDS:
        raise AppError("E-VAL-001", f"未知导出类型 {kind}，可选 {', '.join(KINDS)}")
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        cols, rows = _collect(rcon, run, run_id, kind)
    all_rows = [[_meta_line(run, run_id, kind).rstrip("\n")], cols] + list(rows)
    try:
        from openpyxl import Workbook
    except ImportError:
        return _xlsx_bytes(all_rows)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title=kind[:31])
    for row in all_rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _line(buf: io.StringIO) -> str:
    v = buf.getvalue()
    buf.seek(0)
    buf.truncate(0)
    return v


def filename(run, kind: str, fmt: str = "csv") -> str:
    ext = "xlsx" if fmt == "xlsx" else "csv"
    return f"{run['run_code']}_{kind}.{ext}"