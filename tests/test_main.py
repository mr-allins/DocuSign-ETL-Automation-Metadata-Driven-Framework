from datetime import datetime

from main import compute_deadline


def test_limite_no_mesmo_dia():
    assert compute_deadline(datetime(2025, 12, 1, 8, 0), "21:00") == datetime(2025, 12, 1, 21, 0)


def test_limite_depois_da_meia_noite():
    assert compute_deadline(datetime(2025, 12, 1, 22, 0), "02:00") == datetime(2025, 12, 2, 2, 0)
