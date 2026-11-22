"""
Unit tests for the sign confirmation
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the src/ folder

import detect                                          # noqa: E402
from config import CONFIDENCE_THRESHOLD, CONFIRM_FRAMES, ALERT_COOLDOWN   # noqa: E402
from landmarks import NUM_FEATURES, extract_keypoints  # noqa: E402


def feed(confirmer, sign, confidence, frames):
    """Give the Confirmer the same prediction for a number of frames; return what it sent."""
    sent = []
    for _ in range(frames):
        result = confirmer.update(sign, confidence)
        if result:
            sent.append(result)
    return sent


# UT-01: a valid sign held long enough is accepted
def test_valid_sign_is_accepted():
    c = detect.Confirmer()
    assert feed(c, "Water", 0.95, CONFIRM_FRAMES) == ["Water"]


def test_sign_needs_full_streak():
    c = detect.Confirmer()
    assert feed(c, "Water", 0.95, CONFIRM_FRAMES - 1) == []


# UT-02: low confidence never creates a request
def test_low_confidence_is_rejected():
    c = detect.Confirmer()
    assert feed(c, "Water", 0.70, CONFIRM_FRAMES * 3) == []


def test_threshold_is_inclusive():
    c = detect.Confirmer()
    assert feed(c, "Water", CONFIDENCE_THRESHOLD, CONFIRM_FRAMES) == ["Water"]


# UT-03: Idle (no sign) never creates a request
def test_idle_is_ignored():
    c = detect.Confirmer()
    assert feed(c, "Idle", 0.99, 30) == []


def test_idle_breaks_the_streak():
    c = detect.Confirmer()
    feed(c, "Pain", 0.95, CONFIRM_FRAMES - 1)
    feed(c, "Idle", 0.99, 1)
    assert feed(c, "Pain", 0.95, CONFIRM_FRAMES - 1) == []


# UT-04: a held sign is sent only once
def test_held_sign_sent_once():
    c = detect.Confirmer()
    assert feed(c, "Pain", 0.95, 40) == ["Pain"]


# Same sign again inside the cooldown is not sent; after the cooldown it is
def test_cooldown(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(detect.time, "time", lambda: now[0])
    c = detect.Confirmer()
    assert feed(c, "Help", 0.95, CONFIRM_FRAMES) == ["Help"]
    feed(c, "Idle", 0.99, 5)                              # hands lowered
    now[0] += ALERT_COOLDOWN - 1
    assert feed(c, "Help", 0.95, CONFIRM_FRAMES) == []    # inside cooldown
    feed(c, "Idle", 0.99, 5)
    now[0] += 2
    assert feed(c, "Help", 0.95, CONFIRM_FRAMES) == ["Help"]


# UT-06: a message already waiting in the same room is not saved twice
@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """A fresh database in a temporary folder, so the real nursecall.db is never touched."""
    import database
    monkeypatch.setattr(database, "DATABASE_DIR", tmp_path)
    monkeypatch.setattr(database, "NURSECALL_DB", tmp_path / "nursecall.db")
    monkeypatch.setattr(database, "EVALUATION_DB", tmp_path / "evaluation.db")
    database.init_databases()
    return database


def test_duplicate_waiting_request_is_not_saved(temp_db):
    first = temp_db.add_request("12", "Water")
    assert first is not None
    assert temp_db.add_request("12", "Water") is None          # still waiting -> no new row
    assert temp_db.waiting_request("12", "Water") == first


def test_same_message_allowed_after_acknowledgement(temp_db):
    first = temp_db.add_request("12", "Water")
    assert temp_db.acknowledge(first)
    assert temp_db.add_request("12", "Water") not in (None, first)


def test_same_message_from_another_room_is_saved(temp_db):
    assert temp_db.add_request("12", "Water") is not None
    assert temp_db.add_request("14", "Water") is not None


def _delivered(db, request_id):
    import sqlite3
    with sqlite3.connect(db.NURSECALL_DB) as conn:
        return conn.execute("SELECT delivered FROM requests WHERE request_id = ?", (request_id,)).fetchone()[0]


def test_failed_reminder_keeps_earlier_delivery(temp_db):
    first = temp_db.add_request("12", "Help")
    temp_db.set_delivered(first, True)
    temp_db.set_delivered(first, False)
    assert _delivered(temp_db, first) == 1


def test_failed_first_send_is_not_delivered(temp_db):
    first = temp_db.add_request("12", "Help")
    temp_db.set_delivered(first, False)
    assert _delivered(temp_db, first) == 0
    temp_db.set_delivered(first, True)
    assert _delivered(temp_db, first) == 1


# UT-05: landmark extraction gives 258 features
def _point(x, y, z=0.0, visibility=1.0):
    return SimpleNamespace(x=x, y=y, z=z, visibility=visibility)


def _pose_result():
    points = [_point(0.5, 0.5) for _ in range(33)]
    points[11], points[12] = _point(0.4, 0.4), _point(0.6, 0.4)   # shoulders
    return SimpleNamespace(pose_landmarks=[points])


def _hand_result(side):
    hand = [_point(0.45, 0.6) for _ in range(21)]
    return SimpleNamespace(hand_landmarks=[hand],
                           handedness=[[SimpleNamespace(category_name=side)]])


def test_features_with_body_and_one_hand():
    v = extract_keypoints(_pose_result(), _hand_result("Right"))
    assert v.shape == (NUM_FEATURES,) == (258,)
    assert not v[132:195].any()      # left hand absent -> zeros
    assert v[195:].any()             # right hand present


def test_features_without_body_are_zeros():
    empty_pose = SimpleNamespace(pose_landmarks=[])
    v = extract_keypoints(empty_pose, _hand_result("Left"))
    assert v.shape == (258,) and not v.any()


def test_features_are_normalised_to_shoulders():
    v = extract_keypoints(_pose_result(), SimpleNamespace(hand_landmarks=[], handedness=[]))
    pose = v[:132].reshape(33, 4)
    assert np.allclose(pose[11, :2], [-0.5, 0.0])   # left shoulder
    assert np.allclose(pose[12, :2], [0.5, 0.0])    # right shoulder