"""
Milestone 4A — "The Virus" Boss Fight (Animator vs. Animation 5 inspired).

Procedural ViraBot spider-virus + Recycle Bin refusal mechanic.
All art is drawn procedurally with QPainter (no image files required).
Boss SFX fallbacks live in src/sound.py; custom assets/sfx/<name>.wav files
override the synth versions when present.
"""
import math
import random
import sys
import time

from PyQt6.QtCore import Qt, QRect, QRectF, QPointF
from PyQt6.QtGui import QPainter, QPen, QColor, QFont, QPainterPath, QFontMetricsF
from PyQt6.QtWidgets import QWidget

from platforms import IS_WIN
from rig import SCALE, get_pen, get_brush
from sound import SoundEngine

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    _user32 = ctypes.windll.user32


# --------------------------------------------------------------------------- colours
CORE_COLOR = QColor("#111111")      # jagged black core
CRIMSON = QColor("#FF1744")         # glowing crimson outline / eyes
CRIMSON_DARK = QColor("#B71C1C")
ACCESS_DENIED_BG = QColor("#FF1744")
ACCESS_DENIED_TEXT = QColor("#FFFFFF")

CORE_R = 26
LEG_LEN = 32
LEG_W = 5.0
BIN_W, BIN_H = 66, 84


def _crimson_pen(w=3.0):
    return get_pen(CRIMSON, w)


def _crimson_brush(alpha=255):
    c = QColor(CRIMSON)
    c.setAlpha(alpha)
    return get_brush(c)


# --------------------------------------------------------------------------- real desktop Recycle Bin detection
def _find_recycle_bin_position():
    """Find the real Windows Desktop Recycle Bin icon position.

    Walks: Progman -> WorkerW -> SHELLDLL_DefView -> SysListView32,
    then uses LVM_GETITEMPOSITION for the 'Recycle Bin' item.
    Returns (x, y) in screen coordinates, or None if detection fails.
    """
    if not IS_WIN:
        return None
    try:
        user32 = _user32

        progman = user32.FindWindowW("Progman", None)
        if not progman:
            return None

        # Tell Progman to create the WorkerW desktop window
        user32.SendMessageTimeoutW(progman, 0x0529, 0, 0, 0x0002, 1000, None)

        ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        workerws = []

        def enum_cb(hwnd, _lparam):
            if user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
                workerws.append(hwnd)
            return True

        user32.EnumWindows(ENUMPROC(enum_cb), 0)

        LVM_FINDITEM = 0x100D     # LVM_FINDITEMW
        LVM_GETITEMPOSITION = 0x1016

        class _LVITEM(ctypes.Structure):
            _fields_ = [
                ("mask", ctypes.c_uint),
                ("iItem", ctypes.c_int),
                ("iSubItem", ctypes.c_int),
                ("state", ctypes.c_uint),
                ("stateMask", ctypes.c_uint),
                ("pszText", ctypes.c_wchar_p),
                ("cchTextMax", ctypes.c_int),
                ("iImage", ctypes.c_int),
                ("lParam", ctypes.c_void_p),
            ]

        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        for workerw in workerws:
            defview = user32.FindWindowExW(workerw, None, "SHELLDLL_DefView", None)
            if not defview:
                continue
            listview = user32.FindWindowExW(defview, None, "SysListView32", None)
            if not listview:
                continue

            item = _LVITEM()
            item.mask = 0x0001          # LVIF_TEXT
            item.pszText = "Recycle Bin"
            item.cchTextMax = 256

            idx = user32.SendMessageW(
                listview, LVM_FINDITEM, -1,
                ctypes.cast(ctypes.pointer(item), ctypes.c_void_p),
            )
            if idx < 0:
                continue

            pt = _POINT()
            if user32.SendMessageW(listview, LVM_GETITEMPOSITION, idx, ctypes.byref(pt)):
                return (pt.x, pt.y)

    except Exception:
        pass
    return None


# =============================================================== ViraBot (spider virus)
class ViraBot:
    """Procedural spider-virus that crawls along the floor and window ledges."""

    def __init__(self, mascot: QWidget):
        self.m = mascot
        self.x = mascot.W * 0.5
        self.y = mascot.floor_y - 70
        self.vx = 78.0
        self.vy = 0.0
        self.facing = 1
        self.on_ground = False
        self.support = None          # (pid, x1, x2, y) platform tuple or None
        self.radius = CORE_R
        self.dead = False

        # animation / feel
        self.leg_t = 0.0
        self.leg_phase = [i * (math.pi / 3.0) for i in range(6)]
        self.glitch_t = 0.0          # digital corruption jitter (seconds remaining)
        self.flash_t = 0.0           # crimson flash after bin reject
        self.spawn_t = time.monotonic()

        # mouse grab state
        self.grabbed = False
        self.grab_offset = (0.0, 0.0)
        self.grab_last = (0.0, 0.0)
        self.grab_t = 0.0
        self.grab_vel = (0.0, 0.0)
        self.user_dragged = False    # True when user grabbed/flung ViraBot

    # ------------------------------------------------------------------ update
    def update(self, dt):
        if self.dead:
            return

        m = self.m

        # --- mouse grab takes over completely --------------------------------
        if self.grabbed:
            cx, cy = m.cursor
            self.x = cx + self.grab_offset[0]
            self.y = cy + self.grab_offset[1]
            now = time.monotonic()
            dt_g = now - self.grab_t
            if dt_g > 0:
                self.grab_vel = (
                    (cx - self.grab_last[0]) / max(dt_g, 0.001),
                    (cy - self.grab_last[1]) / max(dt_g, 0.001),
                )
            self.grab_last = (cx, cy)
            self.grab_t = now
            self.on_ground = False
            self.support = None
            self.vx = self.vy = 0.0
            self.leg_t += dt * 5.0        # legs dangle while held
            return

        # --- physics ----------------------------------------------------------
        if not self.on_ground:
            self.vy += 1100.0 * dt        # lighter than Buddy's gravity
            self.x += self.vx * dt
            self.y += self.vy * dt

            # land on any platform (floor or window ledge)
            best = None
            for p in m.platforms:
                pid, x1, x2, y = p
                if x1 - 6 <= self.x <= x2 + 6 and self.y + self.radius >= y - 2 and self.y + self.radius <= y + 10:
                    if best is None or y < best[3]:
                        best = p
            if best:
                self.y = best[3] - self.radius
                self.vy = 0.0
                self.on_ground = True
                self.support = best
        else:
            # crawling along a platform
            p = self.support
            if p is None or self.x < p[1] - 8 or self.x > p[2] + 8:
                # reached the edge: turn around and hop
                self.facing *= -1
                self.vx = self.facing * 60.0
                self.vy = -220.0
                self.on_ground = False
                self.support = None
            else:
                self.x += self.vx * dt
                self.y = p[3] - self.radius
                self.leg_t += dt * 7.0

        # --- digital glitch jitter -------------------------------------------
        if random.random() < dt * 2.5:
            self.glitch_t = 0.10
        if self.glitch_t > 0.0:
            self.glitch_t -= dt
            k = self.glitch_t / 0.10
            self.x += random.uniform(-6, 6) * k
            self.y += random.uniform(-6, 6) * k
            if self.glitch_t <= 0.0:
                m.sfx.play("virus_glitch", 0.35, 0.15)

        # --- screen bounds ----------------------------------------------------
        if self.x < self.radius:
            self.x = self.radius
            self.vx = abs(self.vx)
        elif self.x > m.W - self.radius:
            self.x = m.W - self.radius
            self.vx = -abs(self.vx)
        if self.y > m.floor_y - self.radius:
            self.y = m.floor_y - self.radius
            self.vy = 0.0
            self.on_ground = True
            self.support = None

    # ------------------------------------------------------------------ painting helpers
    def _core_path(self, cx, cy):
        """Jagged black-core QPainterPath: deterministic sin-based jaggedness."""
        path = QPainterPath()
        n = 20
        t = time.monotonic() - self.spawn_t
        for i in range(n + 1):
            a = i * 2 * math.pi / n
            rr = self.radius * (0.72 + 0.28 * math.sin(i * 2.9 + t * 4.0 + self.leg_t * 0.5))
            pt = QPointF(cx + math.cos(a) * rr, cy + math.sin(a) * rr)
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        return path

    def _leg_points(self, i):
        """Return (hip, knee, foot) for leg i (0..5)."""
        hip_ang = i * (math.pi / 3.0) + (0.0 if self.facing > 0 else math.pi)
        hip = QPointF(self.x + math.cos(hip_ang) * self.radius * 0.62,
                      self.y + math.sin(hip_ang) * self.radius * 0.62)

        # walk cycle: legs alternate reaching forward / planting back
        step = math.sin(self.leg_t + self.leg_phase[i])
        reach = 0.55 + 0.45 * max(0.0, step)          # how far the leg reaches out
        down = 0.6 + 0.4 * max(0.0, -step)             # how far it hangs down

        dir_x = math.cos(hip_ang) * self.facing
        dir_y = math.sin(hip_ang)

        knee = QPointF(hip.x() + dir_x * LEG_LEN * 0.55 * reach,
                       hip.y() + dir_y * LEG_LEN * 0.55 * reach + LEG_LEN * 0.35 * down)
        foot = QPointF(knee.x() + dir_x * LEG_LEN * 0.45 * reach,
                       knee.y() + dir_y * LEG_LEN * 0.45 * reach + LEG_LEN * 0.30 * down)
        return hip, knee, foot

    # ------------------------------------------------------------------ paint
    def paint(self, p: QPainter):
        if self.dead:
            return

        alpha = 255
        if self.flash_t > 0.0:
            alpha = int(255 * (0.35 + 0.65 * math.sin(self.flash_t * 60)))
        if self.glitch_t > 0.0:
            alpha = int(alpha * (0.6 + 0.4 * math.sin(time.monotonic() * 90)))

        cx, cy = self.x, self.y

        # --- legs first (drawn behind core) ----------------------------------
        p.save()
        p.setOpacity(alpha / 255.0)
        leg_pen = _crimson_pen(LEG_W)
        leg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for i in range(6):
            hip, knee, foot = self._leg_points(i)
            path = QPainterPath(hip)
            path.lineTo(knee)
            path.lineTo(foot)
            p.setPen(leg_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            # little joint dots
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_crimson_brush(220))
            p.drawEllipse(QPointF(knee.x(), knee.y()), 3.0, 3.0)
            p.drawEllipse(QPointF(foot.x(), foot.y()), 2.5, 2.5)
        p.restore()

        # --- core: jagged black fill + crimson outline -----------------------
        p.save()
        p.setOpacity(alpha / 255.0)
        path = self._core_path(cx, cy)
        p.setPen(_crimson_pen(4.0))
        p.setBrush(get_brush(CORE_COLOR))
        p.drawPath(path)
        # inner darker ring for depth
        inner = QPainterPath()
        n = 20
        t = time.monotonic() - self.spawn_t
        for i in range(n + 1):
            a = i * 2 * math.pi / n
            rr = (self.radius - 6) * (0.8 + 0.2 * math.sin(i * 3.1 + t * 3.0))
            pt = QPointF(cx + math.cos(a) * rr, cy + math.sin(a) * rr)
            if i == 0:
                inner.moveTo(pt)
            else:
                inner.lineTo(pt)
        inner.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(get_brush(QColor("#222222")))
        p.drawPath(inner)

        # --- eyes: two glowing crimson dots ----------------------------------
        eye_r = 5.0
        ex = cx - self.facing * 7
        ey = cy - 8
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_crimson_brush(255))
        p.drawEllipse(QPointF(ex - 4, ey), eye_r, eye_r)
        p.drawEllipse(QPointF(ex + 4, ey), eye_r, eye_r)
        # eye highlights
        p.setBrush(get_brush(QColor("#FFFFFF")))
        p.drawEllipse(QPointF(ex - 4 + 2, ey - 2), 1.8, 1.8)
        p.drawEllipse(QPointF(ex + 4 + 2, ey - 2), 1.8, 1.8)
        p.restore()

        # --- crimson aura pulse ----------------------------------------------
        if alpha > 200:
            p.save()
            p.setOpacity(0.18 + 0.12 * math.sin(time.monotonic() * 10))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_crimson_brush(90))
            p.drawEllipse(QPointF(cx, cy), self.radius + 14, self.radius + 14)
            p.restore()


# =============================================================== Recycle Bin (refusal zone)
class RecycleBin:
    """Interactive desktop Recycle Bin icon. ViraBot dragged into it gets spat back."""

    def __init__(self, mascot: QWidget):
        self.m = mascot
        real = _find_recycle_bin_position()
        if real is not None:
            self.x, self.y = float(real[0]), float(real[1])
        else:
            self.x, self.y = 48.0, 48.0   # default top-left desktop position
        self.w = BIN_W
        self.h = BIN_H
        self.rattle_t = 0.0          # seconds of violent shaking remaining
        self.flash_t = 0.0           # seconds of crimson flash remaining
        self.reject_t = 0.0          # seconds of ACCESS DENIED popup remaining
        self._rattle_seed = 0.0
        self._last_reject_t = 0.0    # strict cooldown timer

    def rect(self):
        return QRectF(self.x, self.y, self.w, self.h)

    def contains(self, cx, cy):
        r = self.rect()
        return (r.left() - 10 <= cx <= r.right() + 10 and
                r.top() - 10 <= cy <= r.bottom() + 10)

    def _cooldown_ok(self):
        """Strict 2.5s cooldown so reject can never re-trigger in a loop."""
        return (time.monotonic() - self._last_reject_t) > 2.5

    def trigger_reject(self, virabot: ViraBot):
        """Bin rattles, flashes crimson, spits ViraBot back out."""
        if not self._cooldown_ok():
            return
        self._last_reject_t = time.monotonic()
        self.rattle_t = 0.45
        self.flash_t = 0.35
        self.reject_t = 1.6
        self._rattle_seed = random.random() * 100
        self.m.sfx.play("bin_reject", 1.0, 0.3)

        # release any active grab
        virabot.grabbed = False
        virabot.user_dragged = False
        virabot.flash_t = 0.5

        # spit ViraBot toward the center of the screen
        cx = self.m.W * 0.5
        cy = self.m.floor_y * 0.5
        dx = cx - virabot.x
        dy = cy - virabot.y
        d = math.hypot(dx, dy) or 1.0
        nx, ny = dx / d, dy / d
        virabot.x = self.x + self.w / 2 + nx * (self.w + 40)
        virabot.y = self.y + self.h / 2 + ny * (self.h + 40)
        virabot.vx = nx * 180.0
        virabot.vy = ny * -180.0
        virabot.on_ground = False
        virabot.support = None
        virabot.facing = 1 if nx >= 0 else -1

    def _rattle_offset(self):
        if self.rattle_t <= 0.0:
            return 0.0, 0.0
        k = self.rattle_t / 0.45
        t = time.monotonic() + self._rattle_seed
        ox = math.sin(t * 70) * 6 * k
        oy = math.cos(t * 55) * 5 * k
        return ox, oy

    def paint(self, p: QPainter):
        """Draw only a subtle crimson glitch target ring around the real Recycle Bin
        icon when the user is actively dragging ViraBot near it."""
        try:
            bfm = self.m.boss_fight
        except (AttributeError, RuntimeError):
            bfm = None
        virabot = getattr(bfm, "virabot", None) if bfm is not None else None

        # Only show the target ring when ViraBot is grabbed and near the bin.
        dragging_near = False
        if virabot is not None and virabot.grabbed:
            dragging_near = self.contains(virabot.x, virabot.y)
        if not dragging_near:
            return

        ox, oy = self._rattle_offset()
        cx = self.x + self.w / 2 + ox
        cy = self.y + self.h / 2 + oy

        flash = self.flash_t > 0.0
        alpha = 255
        if flash:
            alpha = int(255 * (0.5 + 0.5 * math.sin(self.flash_t * 80)))
            p.setOpacity(alpha / 255.0)

        p.save()
        p.translate(ox, oy)

        # crimson glitch target ring: concentric pulsing circles
        ring_r = self.w * 0.9 + 4 * math.sin(time.monotonic() * 20)
        p.setPen(_crimson_pen(3.0 if flash else 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), ring_r, ring_r)
        p.drawEllipse(QPointF(cx, cy), ring_r * 0.55, ring_r * 0.55)

        # crosshair
        p.setPen(_crimson_pen(2.0 if flash else 1.0))
        p.drawLine(QPointF(cx - ring_r - 4, cy), QPointF(cx - ring_r * 0.55, cy))
        p.drawLine(QPointF(cx + ring_r * 0.55, cy), QPointF(cx + ring_r + 4, cy))
        p.drawLine(QPointF(cx, cy - ring_r - 4), QPointF(cx, cy - ring_r * 0.55))
        p.drawLine(QPointF(cx, cy + ring_r * 0.55), QPointF(cx, cy + ring_r + 4))

        p.restore()


# =============================================================== BossFightManager
class BossFightManager:
    """Owns the Virus boss fight: spawn/despawn, ViraBot, Recycle Bin, input."""

    def __init__(self, mascot: QWidget):
        self.m = mascot
        self.active = False
        self.virabot = None
        self.bin = None
        self.access_denied_t = 0.0
        self.spawn_t = 0.0

    # ------------------------------------------------------------------ lifecycle
    def toggle(self):
        if self.active:
            self.despawn()
        else:
            self.spawn()

    def spawn(self):
        if self.active:
            return
        self.active = True
        self.virabot = ViraBot(self.m)
        self.bin = RecycleBin(self.m)
        self.spawn_t = self.m.t
        self.access_denied_t = 0.0
        self.m.sfx.play("virus_spawn", 1.0, 0.5)
        self.m.sfx.play("virus_glitch", 0.6, 0.3)

    def despawn(self):
        self.active = False
        self.virabot = None
        self.bin = None
        self.access_denied_t = 0.0

    # ------------------------------------------------------------------ update / input
    def update(self, dt):
        if not self.active:
            return
        if self.virabot:
            self.virabot.update(dt)
            # collision with Recycle Bin — only when user dragged/flung ViraBot in,
            # never when ViraBot merely crawls past.
            if (self.bin and self.bin.contains(self.virabot.x, self.virabot.y)
                    and self.virabot.user_dragged):
                self.bin.trigger_reject(self.virabot)
                self.access_denied_t = 1.6
        if self.bin:
            self.bin.rattle_t = max(0.0, self.bin.rattle_t - dt)
            self.bin.flash_t = max(0.0, self.bin.flash_t - dt)
            self.bin.reject_t = max(0.0, self.bin.reject_t - dt)
        if self.access_denied_t > 0.0:
            self.access_denied_t -= dt

    def near_cursor(self, cx, cy):
        if not self.active or not self.virabot:
            return False
        return math.hypot(cx - self.virabot.x, cy - self.virabot.y) < 44.0

    def handle_drag(self, down, just_pressed, cx, cy):
        """Mouse-drag integration. Returns True if ViraBot consumed the input."""
        if not self.active or not self.virabot:
            return False
        if just_pressed and not self.virabot.grabbed and self.near_cursor(cx, cy):
            self.virabot.grabbed = True
            self.virabot.user_dragged = True
            self.virabot.grab_offset = (self.virabot.x - cx, self.virabot.y - cy)
            self.virabot.grab_last = (cx, cy)
            self.virabot.grab_t = time.monotonic()
            self.m.sfx.play("pencil_slash", 0.6, 0.2)
            return True
        if down and self.virabot.grabbed:
            return True
        if not down and self.virabot.grabbed:
            self._end_drag()
            return False
        return False

    def _end_drag(self):
        if not self.virabot or not self.virabot.grabbed:
            return
        vx, vy = self.virabot.grab_vel
        self.virabot.grabbed = False
        # keep user_dragged True for a short window so a flung ViraBot can still trigger reject
        self.virabot.vx = vx * 0.85
        self.virabot.vy = vy * 0.85
        self.virabot.on_ground = False
        self.virabot.support = None

    # ------------------------------------------------------------------ repaint region
    def dirty_rect(self):
        """Tight bounding rect around everything the boss fight draws."""
        if not self.active:
            return QRect()
        rects = []
        if self.virabot:
            pad = 16
            r = QRect(int(self.virabot.x - self.virabot.radius - pad),
                      int(self.virabot.y - self.virabot.radius - pad),
                      int(self.virabot.radius * 2 + 2 * pad),
                      int(self.virabot.radius * 2 + 2 * pad))
            rects.append(r)
        if self.bin:
            pad = 16
            br = self.bin.rect().toAlignedRect().adjusted(-pad, -pad, pad, pad)
            rects.append(br)
        if self.access_denied_t > 0.0 and self.bin:
            ar = QRect(int(self.bin.x - 10), int(self.bin.y - 72), 220, 56)
            rects.append(ar)
        if not rects:
            return QRect()
        result = rects[0]
        for r in rects[1:]:
            result = result.united(r)
        return result

    # ------------------------------------------------------------------ paint
    def paint(self, p: QPainter):
        if not self.active:
            return
        if self.bin:
            self.bin.paint(p)
        if self.access_denied_t > 0.0 and self.bin:
            self._paint_access_denied(p)
        if self.virabot:
            self.virabot.paint(p)

    def _paint_access_denied(self, p: QPainter):
        """Crimson 'ACCESS DENIED' glitch popup over the Recycle Bin."""
        k = self.access_denied_t / 1.6
        pop = 1.0 + 0.25 * math.sin(self.access_denied_t * 40)
        bx = self.bin.x + self.bin.w / 2
        by = self.bin.y - 14
        w = 220 * pop
        h = 40 * pop
        # Clamp popup inside screen bounds so text never clips off the edge.
        left = max(20.0, bx - w / 2.0)
        left = min(left, self.m.W - w - 20.0)
        top = max(20.0, by - h / 2.0)
        top = min(top, self.m.H - h - 20.0)
        r = QRectF(left, top, w, h)

        p.save()
        p.setOpacity(0.95 * k)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(get_brush(ACCESS_DENIED_BG))
        p.drawRoundedRect(r, 8, 8)

        # glitch: slice the text and offset each slice randomly
        text = "ACCESS DENIED"
        font = QFont("Segoe UI", int(16 * pop), QFont.Weight.Black)
        p.setFont(font)
        metrics = QFontMetricsF(font)
        total_w = metrics.horizontalAdvance(text)
        slice_w = total_w / 8
        base_x = bx - total_w / 2
        base_y = by + metrics.capHeight() / 2 - 2

        p.setPen(get_pen(ACCESS_DENIED_TEXT, 2.0))
        for i in range(8):
            gx = random.uniform(-3, 3) * (1.0 - k * 0.5)
            gy = random.uniform(-2, 2) * (1.0 - k * 0.5)
            seg = text[i]
            sw = metrics.horizontalAdvance(seg)
            p.drawText(QPointF(base_x + i * slice_w + gx, base_y + gy), seg)

        # crimson border
        p.setPen(_crimson_pen(3.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 8, 8)
        p.restore()