"""What is playing, in any app that shows up in Windows' own media controls (Spotify, a video in the browser)."""
import asyncio
import datetime as dt
import re
import time
from dataclasses import dataclass, field

BROWSERS = ("brave", "chrome", "msedge", "edge", "firefox", "vivaldi", "opera")
# Sites play inside a browser, so Windows only knows the browser's name
SITES = {"youtube", "youtubemusic", "netflix", "twitch", "soundcloud", "browser", "video", "thevideo"}
ACTIONS = {"play": "try_play_async", "pause": "try_pause_async", "next": "try_skip_next_async",
           "previous": "try_skip_previous_async"}
_sought = {}        # app id -> (where it was sent, when, the time of the report before that)


@dataclass
class Playing:
    app_id: str
    title: str
    artist: str
    playing: bool
    position: float         # seconds, when this was read
    length: float           # seconds, or 0 if it isn't known (a live stream)
    can_seek: bool
    rate: float = 1
    can_next: bool = True
    can_previous: bool = True
    at: float = field(default_factory=time.perf_counter)

    def where(self):
        """The position by now, without asking the app again."""
        gone = (time.perf_counter() - self.at) * self.rate if self.playing else 0
        return max(0, min(self.position + gone, self.length))


def plain(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def _is(session, app):
    own, app = plain(session.source_app_user_model_id), plain(app)
    return bool(app) and (app in own or app in SITES and any(b in own for b in BROWSERS))


def in_windows(app):
    """Whether Windows lists this app by its own name, so not a site or a title inside a browser."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    async def go():
        return [plain(s.source_app_user_model_id) for s in (await Manager.request_async()).get_sessions()]
    return bool(plain(app)) and any(plain(app) in own for own in asyncio.run(go()))


def _playing(session):
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status
    info = session.get_playback_info()
    return bool(info) and info.playback_status == Status.PLAYING


async def _find(app):
    """The session of this app. With none named, one that is playing, the one Windows would pick first."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    manager = await Manager.request_async()
    current, sessions = manager.get_current_session(), list(manager.get_sessions())
    if current:     # the one your media keys go to
        sessions.sort(key=lambda s: s.source_app_user_model_id != current.source_app_user_model_id)
    if app:
        sessions = [s for s in sessions if _is(s, app)]
    return next((s for s in sessions if _playing(s)), sessions[0] if sessions else None)


async def _read(session):
    about = await session.try_get_media_properties_async()
    line, info, playing = session.get_timeline_properties(), session.get_playback_info(), _playing(session)
    start, position = line.start_time.total_seconds(), line.position.total_seconds()
    length = max(0, line.end_time.total_seconds() - start)
    # Apps only report where they are now and then, so go on from the last report, or from our own skip if it's newer
    reported, now = line.last_updated_time, dt.datetime.now(dt.timezone.utc)
    to, when, then = _sought.get(session.source_app_user_model_id, (0, None, None))
    if when and reported == then:
        position, reported = start + to, when
    if playing and length:
        since = (now - reported).total_seconds()
        if 0 <= since < length:
            position += since * (info.playback_rate or 1)
    return Playing(session.source_app_user_model_id, about.title if about else "", about.artist if about else "",
                   playing, max(0, min(position - start, length)) if length else 0, length,
                   bool(length and info.controls.is_playback_position_enabled), info.playback_rate or 1,
                   info.controls.is_next_enabled, info.controls.is_previous_enabled)


def now(app=None):
    """What is playing or paused, else None."""
    async def go():
        session = await _find(app)
        return await _read(session) if session else None
    return asyncio.run(go())


def do(action, app=None):
    """One of ACTIONS. Whether the app took it, or None if nothing is there to control."""
    async def go():
        session = await _find(app)
        return await getattr(session, ACTIONS[action])() if session else None
    return asyncio.run(go())


def seek(seconds, app=None, by=False):
    """Go to a time, or move by some seconds. (what was playing before, where it went or None if it can't)."""
    async def go():
        session = await _find(app)
        if not session:
            return None, None
        was = await _read(session)
        if not was.can_seek:
            return was, None
        to = max(0, min(was.position + seconds if by else seconds, was.length))
        line = session.get_timeline_properties()
        took = await session.try_change_playback_position_async(
            int((line.start_time.total_seconds() + to) * 10_000_000))
        if took:
            _sought[was.app_id] = to, dt.datetime.now(dt.timezone.utc), line.last_updated_time
        return was, to if took else None
    return asyncio.run(go())
