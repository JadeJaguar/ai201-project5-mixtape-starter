# Project 5: Mixtape Bug Hunt - Submission

## AI Usage

I used AI mainly during codebase orientation and for checking my work, not for finding bugs or writing fixes for me.

Early on, I gave the AI models.py and asked it to explain what each model does and how the tables connect. This helped me understand the playlist_entries join table and its position column, which turned out to matter for Issue #5.

While writing my codebase map, I traced the rating flow myself by reading notification_service.py. I noticed that rate_song() never called create_notification(), while add_to_playlist() did. I asked the AI to confirm this against the real file, and it verified the exact lines, which turned out to be the root cause of Issue #4 before I had even started bug work.

For each bug I worked with the AI to build `flask shell` reproduction scripts with controlled inputs, especially useful for the date-dependent streak bug (#1) and the time-window feed bug (#2), where I fed the service functions fixed datetimes instead of waiting for a real Sunday or a specific time of day. I ran every script myself and confirmed the outputs.

Where verification mattered / AI was wrong: The most useful moment was Issue #3. The AI initially expected the search-duplicate bug to reproduce, but when I actually ran the reproduction it returned 1 result, not 3. Digging into why revealed that the app pins SQLAlchemy 2.0, whose legacy `Query` object de-duplicates single-entity results by primary key - masking the bug the code would otherwise produce. Because I couldn't reproduce it, I followed the brief's guidance and swapped #3 for #4. This is a concrete case where running the code
myself overrode the AI's initial assumption.

---

## Codebase Map

### Overview

Mixtape is a Flask and SQLAlchemy REST API for a social music app. It has a clean three layer structure. The layers are routes, services, and models. Routes handle HTTP requests. Services hold the business logic. Models handle the database. Every route calls a service function right away. Routes only parse input and format JSON output. All the real logic is in the services folder.

### Main files and their roles

| File | Responsibility |
|------|----------------|
| `app.py` | This is the Flask application factory. It sets up the SQLite database, starts SQLAlchemy, registers the four route blueprints (`/songs`, `/playlists`, `/users`, `/feed`), and creates the tables. |
| `models.py` | This file defines all the database models. These are `User`, `Tag`, `Song`, `ListeningEvent`, `Rating`, `Playlist`, and `Notification`. It also has three tables that connect other tables. These are `friendships` (a two way link between users), `song_tags`, and `playlist_entries` (this links playlists to songs, with a `position` column for order, and `added_by` and `added_at` fields). |
| `seed_data.py` | This file fills the database with test users, songs, playlists, and more. |

### Routes layer (the front doors)

- `routes/songs.py`: search for songs, get one song, rate a song, record a listen.
- `routes/playlists.py`: create a playlist, get playlist info, list playlist songs, add a song.
- `routes/users.py`: get a user profile, get the listening streak, get or read notifications.
- `routes/feed.py`: show friends who are listening now, and show the general activity feed.

### Services layer (the business logic, where the bugs live)

- `streak_service.py`: records listening events and updates the streak of consecutive days.
- `feed_service.py`: builds the recent friends feed (24 hour window) and the activity feed.
- `search_service.py`: searches songs by title or artist, and returns them with tags.
- `notification_service.py`: creates and fetches notifications. It also handles adding songs to playlists and rating songs.
- `playlist_service.py`: creates playlists and returns their songs in the right order.

### Data model notes

- A `Rating` has its own table, with a `UniqueConstraint(user_id, song_id)`. This means a user can only have one rating per song. If they rate it again, it updates the same row instead of adding a new one.
- The `playlist_entries` table has a `position` number. This means playlist order is set on purpose, not just based on when songs were added.
- All timestamps use timezone aware UTC time, from `datetime.now(timezone.utc)`.

### Data flow example: rating a song triggers a notification

1. The client sends `POST /songs/<song_id>/rate` with `{user_id, score}`.
2. `routes/songs.py:rate()` reads the request body and calls `notification_service.rate_song(user_id, song_id, score)`.
3. `rate_song()` checks that the score is between 1 and 5. It looks up the song and the rater. Then it either updates the existing `Rating` or adds a new one, and saves the change.
4. The `Rating` object is sent back to the client as JSON.

(Compare this with the working notification path. In the same service, `add_to_playlist()` calls `create_notification()` after adding the song. This alerts the person who first shared the song.)

### Patterns I noticed

- **Strict separation between routes, services, and models.** Routes never touch the database directly, except for a few simple `db.session.get` lookups.
- **Errors are raised as `ValueError`.** Services raise `ValueError` when something is not found or input is bad. Routes catch this error and turn it into a 400 or 404 JSON response.
- **`db.session.get(Model, id)` is used for lookups by primary key.** `db.session.query` is used for filtered searches.
- **Notifications are opt in for each action.** Any action that should send a notification must call `create_notification()` on its own. There is no automatic trigger.

## Bug Reproductions (Milestone 2)

### Issue #1 - Streak resets on Sunday
Set kenji's `last_listened_at` to Saturday night and `listening_streak` to 12.
Called `update_listening_streak()` with a Sunday morning timestamp.
Result: streak dropped to 1, expected 13.
Control check: same test but Monday to Tuesday instead of Saturday to Sunday.
Result: streak correctly went to 13.
This confirms the bug only triggers when the new listen falls on a Sunday.

### Issue #4 - No notification on rating
Found the song "Crown Heights Anthem" and its sharer.
Recorded the sharer's notification count before any action.
Called `rate_song()` with a different user rating the song.
Result: notification count stayed at 0, no notification created.
For contrast, called `add_to_playlist()` with the same song and user.
Result: notification count increased by 1, as expected.
This confirms the rating path is missing a call that the playlist path has.

### Issue #5 - Last song in playlist missing
Counted playlist entries directly in the database for "Friday Energy": 7 rows.
Called `get_playlist_songs()`, the function the API route uses.
Result: only 6 songs returned.
This confirms the service layer is dropping the most recently added song.

## Root Cause Analysis

### Issue #5 - The last song in a playlist never shows up

**How I reproduced it:** Counted playlist entries directly in the database for "Friday Energy" using the playlist_entries join table: 7 rows. Called get_playlist_songs(), the function the API route uses. It returned only 6 songs.

**How I found the root cause:** Opened services/playlist_service.py and read get_playlist_songs(), since that is the function the reproduction pointed to. The function builds a query that joins Song to playlist_entries, filters by playlist_id, and orders by position. This part looked correct. The return line was the only thing after the query, and it sliced the result with songs[:-1] before converting to dicts.

**The root cause:** songs[:-1] means every song except the last one. The query itself fetched all 7 songs correctly, in the correct order, but the return statement threw away the last item in the list before sending it back. Since the list was ordered by position ascending, the last item was always the most recently added song, which matches what darius reported: the newest song is always the one missing.

**My fix and side-effect check:** Changed the return line from songs[:-1] to songs, so no songs are dropped. I confirmed this in flask shell by comparing the database row count to the number of songs returned for 3 different playlists (Late Night Vibes, Friday Energy, Study Mode). All 3 matched exactly. Since the fix only removes a slice and does not touch the query, join, filter, or ordering, playlist order and other playlist functions are unaffected.

### Issue #4 - Missing notification when a friend rates my song

**How I reproduced it:** Found the song "Crown Heights Anthem" and its sharer. Recorded the sharer's notification count before any action. Called rate_song() with a different user rating the song, then checked the count again. It stayed at 0. For contrast, called add_to_playlist() with the same song and user, which correctly added a notification.

**How I found the root cause:** Opened services/notification_service.py and read rate_song() from top to bottom. It validates the score, looks up the song and rater, saves or updates the Rating, commits, and returns. There is no call to create_notification() anywhere in the function. Comparing it to add_to_playlist() in the same file, that function calls create_notification() right after saving, with a guard that skips notifying if the sharer is the one who took the action. rate_song() has no equivalent step.

**The root cause:** rate_song() never calls create_notification(). The playlist add path and the rating path both exist to notify a song's original sharer about friend activity, but only the playlist path actually does it. This is a missing step, not a broken one, the rating logic itself works and is saved correctly, it just never triggers the notification.

**My fix and side-effect check:** Added a call to create_notification() after the commit in rate_song(), using the same pattern as add_to_playlist(): same helper function, same "don't notify yourself" guard using song.shared_by != user_id. Verified with two flask shell tests: a different user rating the song correctly produced a notification with type "song_rated", and the sharer rating their own song correctly produced no notification. Also confirmed that rating the same song a second time still updates the existing Rating rather than creating a duplicate, and still sends a notification, consistent with prior behavior.

### Issue #1 - My listening streak keeps resetting

**How I reproduced it:** Set kenji's last_listened_at to Saturday night and listening_streak to 12. Called update_listening_streak() with a Sunday morning timestamp. The streak dropped to 1 instead of going to 13. As a control, I ran the same test with Monday to Tuesday instead, and the streak correctly went to 13, which confirmed the bug only happens when the new listen lands on a Sunday.

**How I found the root cause:** Opened services/streak_service.py and read update_listening_streak() from top to bottom. The function checks days_since_last, and when it equals 1, meaning a consecutive day, it should increment the streak. The condition on that branch was elif days_since_last == 1 and today.weekday() != 6. That second condition was the moment I was confident I had found the exact cause, not just a suspicious area, since it directly explained why only Sundays were affected.

**The root cause:** Python's datetime.weekday() returns 6 for Sunday. The code was checking today.weekday() != 6 as an extra condition before allowing the streak to increment, meaning it explicitly refused to increment the streak on any day that happened to be a Sunday. So even though the days_since_last == 1 check correctly identified a consecutive day, the extra Sunday check overrode it and fell through to the else branch, which resets the streak to 1. There is no legitimate reason a consecutive-day streak should be blocked from incrementing just because the new day is a Sunday.

**My fix and side-effect check:** Removed the and today.weekday() != 6 clause, leaving only the days_since_last == 1 check to control incrementing. Verified with 6 flask shell tests: Saturday to Sunday (the original bug, now correctly goes to 13), Monday to Tuesday, Friday to Saturday, same-day listening (correctly stays unchanged), a 3-day gap (correctly resets to 1), and a first-ever listen with no prior last_listened_at (correctly starts at 1). All 6 cases matched expected behavior, including the boundary cases around the fix, confirming the change only affects the previously broken Sunday case and does not change any other streak behavior.

### Issue #2 - Friends Listening Now shows people from yesterday

**How I reproduced it:** Cleared existing listening events to isolate the scenario. Added one event for darius at 11pm the previous day (yesterday evening) and one event for simone a few minutes ago (today). Called get_friends_listening_now() for nova, whose friends include both. Both darius and simone appeared in the results, even though darius's listen was from the day before.

**How I found the root cause:** Opened services/feed_service.py and read get_friends_listening_now(). It builds a cutoff using cutoff = datetime.now(timezone.utc) - RECENT_THRESHOLD, where RECENT_THRESHOLD is a fixed 24 hour timedelta. Any event with listened_at greater than or equal to that cutoff is included. I confirmed this was the cause by checking the math directly: an event from 11pm yesterday is only about 5 hours before 9am the next morning, well inside a rolling 24 hour window, so it passes the filter and gets included.

**The root cause:** The function used a rolling 24-hour window instead of a calendar-day boundary. cutoff was always "24 hours before this exact moment," which means an event from late last night stays inside the window until the same clock time today. The intended behavior, per the issue report, is that "listening now" should mean today, not "within the last 24 hours." A fixed rolling window has no concept of a day boundary, so events lingered well into the next morning.

**My fix and side-effect check:** Changed cutoff to be the start of the current UTC day, using now.replace(hour=0, minute=0, second=0, microsecond=0), instead of subtracting a 24 hour timedelta. Removed the now-unused RECENT_THRESHOLD constant. Verified with a flask shell test using three friends: one event from 11pm the previous day (correctly excluded), one event from a few minutes ago today (correctly included), and one event set to exactly midnight today, the new cutoff boundary itself (correctly included, since the filter uses >=). Also checked get_activity_feed() in the same file, since it lives alongside this function, and confirmed it does not use cutoff or RECENT_THRESHOLD at all, it returns the most recent N events regardless of time, so it is unaffected by this change.

## Regression Test (Stretch)

Added `tests/test_notifications.py` as a regression test for Issue #4. The repo already shipped tests covering Issues #1, #3, and #5, but there was no test for the rating-notification behavior. `test_rating_notifies_sharer` asserts that
rating another user's song creates exactly one `song_rated` notification for the sharer, this fails against the original code (0 notifications) and passes after the fix. `test_rating_own_song_does_not_notify` locks in the guard that prevents self-notifications. I confirmed the test fails when the fix is reverted and passes with it in place.

## Git Log Screenshot
![alt text](gitLogScreenshot.png)