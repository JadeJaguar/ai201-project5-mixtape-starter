"""
tests/test_notifications.py — Mixtape

Regression tests for Issue #4: rating a song must notify the song's sharer.
Before the fix, rate_song() saved the rating but never created a notification,
so test_rating_notifies_sharer would fail (0 notifications instead of 1).
"""

import pytest
from app import create_app, db
from models import User, Song
from services.notification_service import rate_song, get_notifications


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def seed(app):
    """A song shared by one user, plus a second user who can rate it."""
    with app.app_context():
        sharer = User(username="sharer", email="sharer@example.com")
        rater = User(username="rater", email="rater@example.com")
        db.session.add_all([sharer, rater])
        db.session.flush()

        song = Song(title="Golden Hour", artist="Solange K", shared_by=sharer.id)
        db.session.add(song)
        db.session.commit()
        yield {"sharer": sharer, "rater": rater, "song": song}


def test_rating_notifies_sharer(app, seed):
    """Rating someone else's song creates a 'song_rated' notification for the sharer."""
    with app.app_context():
        sharer_id = seed["sharer"].id
        rater_id = seed["rater"].id
        song_id = seed["song"].id

        assert len(get_notifications(sharer_id)) == 0  # nothing yet

        rate_song(rater_id, song_id, 5)

        notifs = get_notifications(sharer_id)
        assert len(notifs) == 1                       # bug: this was 0
        assert notifs[0]["type"] == "song_rated"


def test_rating_own_song_does_not_notify(app, seed):
    """A user rating their own shared song should not notify themselves."""
    with app.app_context():
        sharer_id = seed["sharer"].id
        song_id = seed["song"].id

        rate_song(sharer_id, song_id, 4)

        assert len(get_notifications(sharer_id)) == 0
