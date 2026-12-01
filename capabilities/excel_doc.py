"""Excel document creation and editing using openpyxl."""

import os
import re
import subprocess
import logging

logger = logging.getLogger("iris.excel_doc")


def create_excel_doc(rows, headers=None, filename=None):
    """Create a new .xlsx file with formatted data and open it in Excel."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import PatternFill, Font
    except ImportError:
        return "openpyxl not installed. Run: pip install openpyxl"

    if not rows:
        return "No data rows provided."

    # Generate filename if not provided
    if not filename:
        if headers:
            name_parts = headers[:3]
        else:
            name_parts = rows[0][:3] if rows else ["data"]
        filename = "_".join(re.sub(r'[^a-z0-9]', '', str(p).lower()) for p in name_parts if p) + ".xlsx"
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"

    # Allow full absolute paths (used when editing in place)
    if os.path.isabs(filename):
        filepath = filename
    else:
        desktop = os.path.expanduser("~/Desktop")
        filepath = os.path.join(desktop, filename)

    wb = Workbook()
    ws = wb.active

    # Write headers if provided
    if headers:
        header_fill = PatternFill(fill_type="solid", fgColor="BDD7EE")
        for col_idx, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = Font(bold=True)
            cell.fill = header_fill
        data_start_row = 2
    else:
        data_start_row = 1

    # Write data rows
    for row_idx, row_data in enumerate(rows, start=data_start_row):
        for col_idx, value in enumerate(row_data, start=1):
            ws.cell(row=row_idx, column=col_idx, value=value)

    # Auto-size column widths
    for col in ws.columns:
        max_length = 0
        col_letter = col[0].column_letter
        for cell in col:
            try:
                if cell.value:
                    max_length = max(max_length, len(str(cell.value)))
            except:
                pass
        ws.column_dimensions[col_letter].width = max_length + 2

    wb.save(filepath)
    subprocess.run(["open", filepath])

    return f"Created and opened {filename} on your Desktop."


def read_excel_doc(filepath):
    """Read an .xlsx file and return its content as tab-separated text."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        return "openpyxl not installed. Run: pip install openpyxl"

    try:
        wb = load_workbook(filepath)
        ws = wb.active
        lines = []
        for row in ws.iter_rows(values_only=True):
            line = "\t".join(str(cell) if cell is not None else "" for cell in row)
            if line.strip():
                lines.append(line)
        text = "\n".join(lines)
        return text[:3000] if text else "Excel file is empty."
    except Exception as e:
        return f"Could not read file: {e}"


def edit_excel_doc(filepath, instruction, llm_caller):
    """Edit an existing .xlsx file using LLM and reopen it."""
    text = read_excel_doc(filepath)
    if "Could not read file" in text or "openpyxl not installed" in text:
        return text

    prompt = f"Here is a spreadsheet:\n\n{text}\n\nInstruction: {instruction}\n\nRewrite the full spreadsheet applying the instruction. Return ONLY a JSON object like:\n{{\"headers\": [\"Col1\", \"Col2\"], \"rows\": [[\"val1\", \"val2\"], [\"val3\", \"val4\"]]}}\nNo commentary, no markdown, just the JSON."

    try:
        response = llm_caller([{"role": "user", "content": prompt}])
        import json, re as _re
        text = response.strip()
        text = _re.sub(r'^```(?:json)?\s*', '', text, flags=_re.I)
        text = _re.sub(r'\s*```$', '', text).strip()
        m = _re.search(r'\{[\s\S]*\}', text)
        data = json.loads(m.group() if m else text)
        headers = data.get("headers")
        rows = data.get("rows", [])
    except Exception as e:
        return f"LLM edit failed: {e}"

    if not rows:
        return "LLM returned empty data."

    result = create_excel_doc(rows, headers, filepath)
    return result
