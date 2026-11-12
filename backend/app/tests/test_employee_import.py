import pytest

from app.services.employee_import import parse_csv
from app.services.errors import ServiceError

HEADER = "employee_code,full_name,email,department,designation,manager_email\n"


def test_valid_rows_parsed_with_line_numbers():
    rows, errors = parse_csv((HEADER + "EMP001,Rahul Sharma,rahul@company.com,Engineering,Developer,\n").encode())
    assert errors == []
    line, row = rows[0]
    assert line == 2 and row.full_name == "Rahul Sharma" and row.manager_email is None


def test_bad_email_reported_with_row_number():
    rows, errors = parse_csv((HEADER + "EMP001,Rahul,not-an-email,,,\nEMP002,Priya,priya@company.com,,,\n").encode())
    assert [r.employee_code for _, r in rows] == ["EMP002"]
    assert errors[0].row == 2


def test_duplicates_inside_file_rejected():
    csv_text = HEADER + "EMP001,A,a@x.com,,,\nEMP002,B,A@x.com,,,\nEMP001,C,c@x.com,,,\n"
    rows, errors = parse_csv(csv_text.encode())
    assert len(rows) == 1 and {e.row for e in errors} == {3, 4}


def test_missing_required_column_fails_whole_file():
    with pytest.raises(ServiceError) as exc:
        parse_csv(b"full_name,email\nA,a@x.com\n")
    assert exc.value.status_code == 422 and "employee_code" in exc.value.detail


def test_utf8_bom_and_header_case_tolerated():
    data = "\ufeffEmployee_Code,Full_Name,Email\nEMP9,Zoë,zoe@x.com\n".encode("utf-8")
    rows, errors = parse_csv(data)
    assert not errors and rows[0][1].full_name == "Zoë"


def test_oversized_file_rejected():
    with pytest.raises(ServiceError) as exc:
        parse_csv(b"x" * (2 * 1024 * 1024 + 1))
    assert exc.value.status_code == 413
