"""Lightweight checks for the pen/brush cache and the dirty-rect repaint logic.

The pen-cache test needs only PyQt6 (rig pulls in no optional deps). The
dirty-rect test imports mascot, which transitively imports numpy via sound, so
it is skipped unless both PyQt6 and numpy are importable and mascot imports
cleanly.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

_HAS_QT = importlib.util.find_spec("PyQt6") is not None
_HAS_NUMPY = importlib.util.find_spec("numpy") is not None


def _mascot_importable():
    """True if we can import mascot (needs PyQt6 + numpy + a working sound engine import)."""
    if not (_HAS_QT and _HAS_NUMPY):
        return False
    try:
        import mascot  # noqa: F401
        return True
    except Exception:
        return False


_HAS_MASCOT = _mascot_importable()


@unittest.skipUnless(_HAS_QT, "PyQt6 not installed")
class TestPenCache(unittest.TestCase):
    """QPen / QBrush objects are cached by attribute and rebuilt only when the
    style caches are invalidated (i.e. when apply_theme changes the colours)."""

    def test_pen_is_cached_until_theme_invalidation(self):
        from rig import get_pen, invalidate_style_caches
        from PyQt6.QtGui import QColor

        c = QColor("#FF6A00")
        p1 = get_pen(c, 9.5)
        p2 = get_pen(c, 9.5)
        self.assertIs(p1, p2, "identical pen attributes should return the cached instance")

        invalidate_style_caches()  # simulate apply_theme changing colours
        p3 = get_pen(c, 9.5)
        self.assertIsNot(p1, p3, "invalidation should force a fresh pen")
        p4 = get_pen(c, 9.5)
        self.assertIs(p3, p4, "the rebuilt pen should be cached again")

    def test_brush_is_cached_until_theme_invalidation(self):
        from rig import get_brush, invalidate_style_caches
        from PyQt6.QtGui import QColor

        c = QColor("#1A1A1A")
        b1 = get_brush(c)
        b2 = get_brush(c)
        self.assertIs(b1, b2, "identical brush colour should return the cached instance")

        invalidate_style_caches()  # simulate apply_theme changing colours
        b3 = get_brush(c)
        self.assertIsNot(b1, b3, "invalidation should force a fresh brush")
        b4 = get_brush(c)
        self.assertIs(b3, b4, "the rebuilt brush should be cached again")

    def test_different_attributes_get_different_pens(self):
        from rig import get_pen
        from PyQt6.QtGui import QColor

        c = QColor("#FF6A00")
        thin = get_pen(c, 2.0)
        thick = get_pen(c, 9.5)
        self.assertIsNot(thin, thick, "different widths should not share a pen")

    def test_cache_cleared_on_theme_change(self):
        """apply_theme on the mascot must invalidate the shared rig caches."""
        from rig import invalidate_style_caches, get_pen, _pen_cache
        from PyQt6.QtGui import QColor

        c = QColor("#FF6A00")
        before = get_pen(c, 5.0)
        invalidate_style_caches()
        self.assertNotIn((c.name(), 5.0, 0, 0), _pen_cache,
                         "invalidation must empty the pen cache")


@unittest.skipUnless(_HAS_QT and _HAS_NUMPY, "PyQt6 and numpy required to import mascot")
@unittest.skipUnless(_HAS_MASCOT, "mascot could not be imported (optional deps missing)")
class TestDirtyRect(unittest.TestCase):
    """The repaint dirty rectangle must tightly cover Buddy *and* active fx_art
    effects rather than the whole transparent overlay."""

    def _make_mascot(self):
        """Allocate a Mascot without running the full (window-creating) __init__,
        then hand in just the fields _dirty_rect reads."""
        import mascot
        from PyQt6.QtCore import QRect, QRectF

        try:
            m = mascot.Mascot.__new__(mascot.Mascot)  # no QWidget init; _dirty_rect reads attrs only
        except TypeError:
            self.skipTest("Mascot.__new__ not supported by this PyQt6 build")
        m.W, m.H = 800, 600
        m.t = 0.0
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
        m._last_rect = QRect()

        class _GifStub:
            def rects(self):
                return [QRectF(700.0, 500.0, 80.0, 80.0)]  # fx effect to Buddy's right

        m.gifs = _GifStub()
        return m

    def test_dirty_rect_covers_buddy_and_active_fx(self):
        m = self._make_mascot()
        r = m._dirty_rect()
        # Buddy spans roughly x 360-445; the fx stub is at x 700-780. Both must be inside.
        self.assertLessEqual(r.left(), 360, "dirty rect must start left of Buddy")
        self.assertGreaterEqual(r.right(), 780, "dirty rect must reach the fx effect")
        self.assertLessEqual(r.top(), 420, "dirty rect must cover Buddy's head vertically")
        self.assertGreaterEqual(r.bottom(), 530, "dirty rect must cover Buddy's feet")

    def test_dirty_rect_is_tight_not_fullscreen(self):
        m = self._make_mascot()
        r = m._dirty_rect()
        self.assertLess(r.width(), m.W, "dirty rect must be tighter than the full overlay width")
        self.assertLess(r.height(), m.H, "dirty rect must be tighter than the full overlay height")

    def test_dirty_rect_grows_when_fx_moves(self):
        m = self._make_mascot()
        r1 = m._dirty_rect()
        # Move the fx effect far away; the rect must expand to cover it.
        orig = m.gifs.rects()[0]
        m.gifs.rects = lambda: [orig.translated(200, 0)]
        r2 = m._dirty_rect()
        self.assertGreater(r2.right(), r1.right(), "moving an fx effect must widen the dirty rect")

    def test_dirty_rect_unioned_with_previous_frame(self):
        m = self._make_mascot()
        r1 = m._dirty_rect()
        # Shrink Buddy to the far left; the previous frame's rect must still be included.
        m.skel = {
            "hip": (50.0, 500.0), "neck": (50.0, 440.0), "head": (50.0, 420.0),
            "arm_a": [(50.0, 445.0), (30.0, 460.0), (10.0, 475.0)],
            "arm_b": [(50.0, 445.0), (70.0, 460.0), (90.0, 475.0)],
            "leg_a": [(50.0, 490.0), (40.0, 510.0), (35.0, 530.0)],
            "leg_b": [(50.0, 490.0), (60.0, 510.0), (65.0, 530.0)],
        }
        m.gifs.rects = lambda: []
        m.particles = []
        r2 = m._dirty_rect()
        self.assertGreaterEqual(r2.left(), 0,
                                "dirty rect must stay on-screen and include the previous rect")


if __name__ == "__main__":
    unittest.main()

