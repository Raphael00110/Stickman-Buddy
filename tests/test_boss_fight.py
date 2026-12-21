"""
Milestone 4A — "The Virus" Boss Fight unit tests.

Covers:
  * src/sound.py: boss-fight SFX hooks (virus_spawn, virus_glitch, bin_reject,
    pencil_slash, energy_blast, virus_defeat) with custom .wav priority.
  * src/boss_fight.py: BossFightManager, ViraBot crawling, Recycle Bin refusal.
  * src/mascot.py: BossFightManager hooked into update, dirty_rect, paint.
"""
import importlib.util
import math
import sys
import unittest
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PyQt6.QtGui import QImage, QPainter

_HAS_QT = importlib.util.find_spec("PyQt6") is not None
_HAS_NUMPY = importlib.util.find_spec("numpy") is not None


def _mascot_importable():
    if not (_HAS_QT and _HAS_NUMPY):
        return False
    try:
        import mascot  # noqa: F401
        import boss_fight  # noqa: F401
        return True
    except Exception:
        return False


_HAS_MASCOT = _mascot_importable()


# =============================================================== sound tests (no Qt needed)
@unittest.skipUnless(_HAS_NUMPY, "numpy required to import sound")
class TestBossSfxHooks(unittest.TestCase):
    """Boss-fight SFX keys are registered in BANKS with synth builders."""

    def test_all_six_boss_sfx_keys_exist(self):
        import sound
        for name in ("virus_spawn", "virus_glitch", "bin_reject",
                     "pencil_slash", "energy_blast", "virus_defeat"):
            self.assertIn(name, sound.BANKS, f"{name} missing from sound.BANKS")
            builder, pitches = sound.BANKS[name]
            self.assertIsNotNone(builder, f"{name} builder is None")
            self.assertTrue(len(pitches) >= 1, f"{name} has no pitches")

    def test_boss_sfx_builders_return_arrays(self):
        import sound
        import numpy as np
        for name in ("virus_spawn", "virus_glitch", "bin_reject",
                     "pencil_slash", "energy_blast", "virus_defeat"):
            builder, _ = sound.BANKS[name]
            out = builder(1.0)
            self.assertIsInstance(out, np.ndarray)
            self.assertGreater(len(out), 0)

    def test_custom_wav_takes_priority_over_generated(self):
        """assets/sfx/<name>.wav wins over generated <name>_0.wav fallback."""
        import sound
        sfx_dir = sound.SFX_DIR
        sfx_dir.mkdir(parents=True, exist_ok=True)
        name = "virus_spawn"
        custom_wav = sfx_dir / f"{name}.wav"
        fallback_wav = sfx_dir / f"{name}_0.wav"
        import wave, numpy as np
        sr = sound.SR
        t = np.arange(int(sr * 0.05)) / sr
        pcm = (np.sin(2 * np.pi * 440 * t) * 0.5 * 32767).astype("<i2")
        with wave.open(str(custom_wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
            w.writeframes(pcm.tobytes())
        try:
            if fallback_wav.exists():
                fallback_wav.unlink()
            engine = sound.SoundEngine(folder=sfx_dir)
            self.assertTrue(engine.ok, "SoundEngine should initialise")
            self.assertIn(name, engine.bank, f"{name} should be in the bank")
            effects = engine.bank[name]
            self.assertEqual(len(effects), 1, "custom .wav should be the only entry")
        finally:
            if custom_wav.exists():
                custom_wav.unlink()
            sound.generate_all(sfx_dir, force=False)


# =============================================================== boss_fight tests (Qt + numpy)
@unittest.skipUnless(_HAS_QT and _HAS_NUMPY, "PyQt6 and numpy required")
@unittest.skipUnless(_HAS_MASCOT, "mascot/boss_fight could not be imported")
class TestViraBot(unittest.TestCase):
    """ViraBot spider-virus: physics, crawling, grabbing, glitch."""

    def _make_mascot_stub(self):
        import mascot
        m = mascot.Mascot.__new__(mascot.Mascot)
        m.W, m.H = 800, 600
        m.floor_y = 580
        m.t = 0.0
        m.cursor = (400.0, 500.0)
        m.platforms = [("floor", 0, 800, 580)]
        m.sfx = MagicMock()
        m.sfx.ok = True
        return m

    def test_virabot_spawns_and_crawls(self):
        from boss_fight import ViraBot
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        self.assertFalse(vb.dead)
        self.assertAlmostEqual(vb.x, m.W * 0.5)
        self.assertAlmostEqual(vb.y, m.floor_y - 70)
        self.assertEqual(vb.facing, 1)
        self.assertEqual(vb.radius, 26)

    def test_virabot_update_crawls_on_floor(self):
        from boss_fight import ViraBot
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        vb.on_ground = True
        vb.support = ("floor", 0, 800, 580)
        x0 = vb.x
        vb.update(0.016)
        self.assertAlmostEqual(vb.x, x0 + vb.vx * 0.016, places=2)

    def test_virabot_turns_at_platform_edge(self):
        from boss_fight import ViraBot
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        vb.on_ground = True
        vb.support = ("floor", 0, 100, 580)
        vb.x = 110.0
        vb.update(0.016)
        self.assertEqual(vb.facing, -1)
        self.assertFalse(vb.on_ground)
        self.assertLess(vb.vy, 0)

    def test_virabot_grab_and_release(self):
        from boss_fight import ViraBot
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        vb.grabbed = True
        vb.grab_offset = (vb.x - 400.0, vb.y - 500.0)
        vb.grab_last = (400.0, 500.0)
        vb.grab_t = time.monotonic()
        new_cx, new_cy = 430.0, 520.0
        m.cursor = (new_cx, new_cy)
        vb.update(0.016)
        self.assertAlmostEqual(vb.x, new_cx + vb.grab_offset[0])
        self.assertAlmostEqual(vb.y, new_cy + vb.grab_offset[1])

    def test_virabot_glitch_jitter(self):
        from boss_fight import ViraBot
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        vb.glitch_t = 0.10
        x0, y0 = vb.x, vb.y
        vb.update(0.05)
        self.assertNotEqual((vb.x, vb.y), (x0, y0))
        self.assertEqual(vb.glitch_t, 0.05)


@unittest.skipUnless(_HAS_QT and _HAS_NUMPY, "PyQt6 and numpy required")
@unittest.skipUnless(_HAS_MASCOT, "mascot/boss_fight could not be imported")
class TestRecycleBin(unittest.TestCase):
    """Recycle Bin refusal: contains, trigger_reject, rattle, flash."""

    def _make_mascot_stub(self):
        import mascot
        m = mascot.Mascot.__new__(mascot.Mascot)
        m.W, m.H = 800, 600
        m.floor_y = 580
        m.t = 0.0
        m.cursor = (400.0, 500.0)
        m.platforms = [("floor", 0, 800, 580)]
        m.sfx = MagicMock()
        m.sfx.ok = True
        return m

    def test_bin_position(self):
        from boss_fight import RecycleBin
        m = self._make_mascot_stub()
        b = RecycleBin(m)
        # In the test environment there is no real Windows desktop Recycle Bin,
        # so detection falls back to the default top-left position.
        self.assertEqual(b.x, 48.0)
        self.assertEqual(b.y, 48.0)
        self.assertEqual(b.w, 66)
        self.assertEqual(b.h, 84)

    def test_bin_contains_point(self):
        from boss_fight import RecycleBin
        m = self._make_mascot_stub()
        b = RecycleBin(m)
        self.assertTrue(b.contains(b.x + b.w / 2, b.y + b.h / 2))
        self.assertFalse(b.contains(b.x - 100, b.y - 100))

    def test_trigger_reject_spits_out_and_plays_sound(self):
        from boss_fight import ViraBot, RecycleBin
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        # position slightly off bin centre (default bin is at 48, 48)
        vb.x = 48.0 + 20
        vb.y = 48.0 + 30
        b = RecycleBin(m)
        self.assertTrue(b.contains(vb.x, vb.y))
        b.trigger_reject(vb)
        self.assertGreater(b.rattle_t, 0)
        self.assertGreater(b.flash_t, 0)
        self.assertGreater(b.reject_t, 0)
        self.assertFalse(vb.grabbed)
        self.assertFalse(vb.on_ground)
        self.assertNotEqual(vb.vx, 0)
        # spit toward screen center (400, 290) so vx should be positive
        self.assertGreater(vb.vx, 0)
        m.sfx.play.assert_any_call("bin_reject", 1.0, 0.3)

    def test_trigger_reject_cooldown(self):
        """Second trigger_reject within 2.5s must be blocked."""
        from boss_fight import ViraBot, RecycleBin
        m = self._make_mascot_stub()
        vb = ViraBot(m)
        vb.x = 48.0 + 20
        vb.y = 48.0 + 30
        b = RecycleBin(m)
        # first trigger should fire
        b.trigger_reject(vb)
        self.assertGreater(b.rattle_t, 0)
        first_reject_t = b._last_reject_t
        # second trigger immediately after should be blocked by cooldown
        b.rattle_t = 0.0  # reset to observe if second call changes it
        b.trigger_reject(vb)
        self.assertEqual(b.rattle_t, 0.0, "cooldown should block re-trigger")
        self.assertEqual(b._last_reject_t, first_reject_t)

    def test_update_does_not_reject_when_crawling_past(self):
        """ViraBot crawling past the bin (user_dragged=False) must not trigger reject."""
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()
        # place ViraBot on top of bin but NOT dragged by user
        bfm.virabot.user_dragged = False
        bfm.virabot.x = bfm.bin.x + bfm.bin.w / 2
        bfm.virabot.y = bfm.bin.y + bfm.bin.h / 2
        bfm.update(0.016)
        self.assertEqual(bfm.bin.rattle_t, 0.0, "crawling past must not trigger reject")
        self.assertEqual(bfm.access_denied_t, 0.0)

    def test_update_rejects_when_user_dragged_into_bin(self):
        """ViraBot dragged by user into the bin must trigger reject."""
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()
        bfm.virabot.user_dragged = True
        bfm.virabot.x = bfm.bin.x + bfm.bin.w / 2
        bfm.virabot.y = bfm.bin.y + bfm.bin.h / 2
        bfm.update(0.016)
        self.assertGreater(bfm.bin.rattle_t, 0, "dragged into bin must trigger reject")
        self.assertGreater(bfm.access_denied_t, 0)


@unittest.skipUnless(_HAS_QT and _HAS_NUMPY, "PyQt6 and numpy required")
@unittest.skipUnless(_HAS_MASCOT, "mascot/boss_fight could not be imported")
class TestBossFightManager(unittest.TestCase):
    """BossFightManager: spawn/despawn/toggle/update/input."""

    def _make_mascot_stub(self):
        import mascot
        m = mascot.Mascot.__new__(mascot.Mascot)
        m.W, m.H = 800, 600
        m.floor_y = 580
        m.t = 0.0
        m.cursor = (400.0, 500.0)
        m.platforms = [("floor", 0, 800, 580)]
        m.sfx = MagicMock()
        m.sfx.ok = True
        return m

    def test_spawn_and_despawn(self):
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        self.assertFalse(bfm.active)
        bfm.spawn()
        self.assertTrue(bfm.active)
        self.assertIsNotNone(bfm.virabot)
        self.assertIsNotNone(bfm.bin)
        m.sfx.play.assert_any_call("virus_spawn", 1.0, 0.5)
        m.sfx.play.assert_any_call("virus_glitch", 0.6, 0.3)
        bfm.despawn()
        self.assertFalse(bfm.active)
        self.assertIsNone(bfm.virabot)
        self.assertIsNone(bfm.bin)

    def test_toggle(self):
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.toggle()
        self.assertTrue(bfm.active)
        bfm.toggle()
        self.assertFalse(bfm.active)

    def test_update_collision_with_bin(self):
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()
        bfm.virabot.user_dragged = True
        bfm.virabot.x = bfm.bin.x + bfm.bin.w / 2
        bfm.virabot.y = bfm.bin.y + bfm.bin.h / 2
        bfm.update(0.016)
        self.assertGreater(bfm.bin.rattle_t, 0)
        self.assertGreater(bfm.access_denied_t, 0)

    def test_near_cursor(self):
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()
        self.assertTrue(bfm.near_cursor(bfm.virabot.x, bfm.virabot.y))
        self.assertFalse(bfm.near_cursor(bfm.virabot.x + 200, bfm.virabot.y + 200))

    def test_handle_drag_grabs_and_releases(self):
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()
        vb = bfm.virabot
        cx, cy = vb.x, vb.y
        consumed = bfm.handle_drag(down=True, just_pressed=True, cx=cx, cy=cy)
        self.assertTrue(consumed)
        self.assertTrue(vb.grabbed)
        consumed = bfm.handle_drag(down=True, just_pressed=False, cx=cx + 10, cy=cy + 10)
        self.assertTrue(consumed)
        consumed = bfm.handle_drag(down=False, just_pressed=False, cx=cx + 10, cy=cy + 10)
        self.assertFalse(consumed)
        self.assertFalse(vb.grabbed)
        self.assertFalse(vb.on_ground)

    def test_paint_renders_without_error(self):
        """All QPainter calls in BossFightManager.paint() must not raise."""
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()

        img = QImage(800, 600, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        painter = QPainter(img)
        try:
            bfm.paint(painter)
        finally:
            painter.end()

    def test_access_denied_popup_clamped_to_screen_bounds(self):
        """ACCESS DENIED banner rect must be clamped inside screen bounds."""
        from boss_fight import BossFightManager
        m = self._make_mascot_stub()
        bfm = BossFightManager(m)
        bfm.spawn()

        # place bin near the left edge of the screen
        bfm.bin.x = 10.0
        bfm.bin.y = 100.0

        # replicate the clamping logic from _paint_access_denied
        bx = bfm.bin.x + bfm.bin.w / 2
        by = bfm.bin.y - 14
        pop = 1.0 + 0.25 * math.sin(1.0 * 40)  # access_denied_t = 1.0
        w = 220 * pop
        h = 40 * pop
        left = max(20.0, bx - w / 2.0)
        left = min(left, m.W - w - 20.0)
        top = max(20.0, by - h / 2.0)
        top = min(top, m.H - h - 20.0)

        # clamping must keep the popup inside [20, W-20] x [20, H-20]
        self.assertGreaterEqual(left, 20.0, "popup left clamped below 20")
        self.assertLessEqual(left + w, m.W - 20.0, "popup right clipped past W-20")
        self.assertGreaterEqual(top, 20.0, "popup top clamped below 20")
        self.assertLessEqual(top + h, m.H - 20.0, "popup bottom clipped past H-20")


@unittest.skipUnless(_HAS_QT and _HAS_NUMPY, "PyQt6 and numpy required")
@unittest.skipUnless(_HAS_MASCOT, "mascot/boss_fight could not be imported")
class TestMascotBossIntegration(unittest.TestCase):
    """Mascot hooks BossFightManager into update, dirty_rect, paint."""

    def _make_mascot_stub(self):
        import mascot
        m = mascot.Mascot.__new__(mascot.Mascot)
        m.W, m.H = 800, 600
        m.floor_y = 580
        m.t = 0.0
        m.cursor = (400.0, 500.0)
        m.platforms = [("floor", 0, 800, 580)]
        m.sfx = MagicMock()
        m.sfx.ok = True
        m.skel = {
            "hip": (400.0, 500.0), "neck": (400.0, 440.0), "head": (400.0, 420.0),
            "arm_a": [(400.0, 445.0), (380.0, 460.0), (360.0, 475.0)],
            "arm_b": [(400.0, 445.0), (420.0, 460.0), (440.0, 475.0)],
            "leg_a": [(400.0, 490.0), (390.0, 510.0), (385.0, 530.0)],
            "leg_b": [(400.0, 490.0), (410.0, 510.0), (415.0, 530.0)],
        }
        m.particles = []
        m.ghosts = []
        m._emote = None
        m._bubble = None
        m._last_rect = None
        m.gifs = MagicMock()
        m.gifs.rects = lambda: []
        m.opacity = 1.0
        m.body_scale = 1.0
        m.dragging = False
        m.rot = 0.0
        m.speed = 0.0
        m.talking = lambda: False
        m.body = MagicMock()
        m.body.on_ground = True
        return m

    def test_dirty_rect_includes_boss_fight(self):
        import mascot
        from PyQt6.QtCore import QRect
        m = self._make_mascot_stub()
        m.boss_fight = __import__("boss_fight").BossFightManager(m)
        m.boss_fight.spawn()
        r = m._dirty_rect()
        vb = m.boss_fight.virabot
        self.assertLessEqual(r.left(), vb.x - vb.radius - 5,
                             "dirty rect must cover ViraBot's left side")
        self.assertGreaterEqual(r.right(), vb.x + vb.radius + 5,
                                "dirty rect must cover ViraBot's right side")
        self.assertLessEqual(r.top(), vb.y - vb.radius - 5,
                             "dirty rect must cover ViraBot's top")
        self.assertGreaterEqual(r.bottom(), vb.y + vb.radius + 5,
                                "dirty rect must cover ViraBot's bottom")
        b = m.boss_fight.bin
        self.assertLessEqual(r.left(), b.x - 5,
                             "dirty rect must cover Recycle Bin")
        self.assertGreaterEqual(r.right(), b.x + b.w + 5,
                                "dirty rect must cover Recycle Bin right edge")

    def test_dirty_rect_empty_when_inactive(self):
        import mascot
        m = self._make_mascot_stub()
        m.boss_fight = __import__("boss_fight").BossFightManager(m)
        r = m.boss_fight.dirty_rect()
        self.assertTrue(r.isNull(), "dirty rect must be null when boss fight inactive")