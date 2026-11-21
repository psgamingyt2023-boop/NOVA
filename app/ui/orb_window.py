import math
from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve, QPoint, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

class OrbCanvas(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.phase = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.timer.start(40)

    def advance(self):
        self.phase = (self.phase + 1) % 360
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        cx, cy = self.width()/2, self.height()/2
        r = min(self.width(), self.height()) * .34 * (1 + .018*math.sin(self.phase*.07))
        glow = QRadialGradient(cx, cy, r*1.7)
        glow.setColorAt(0, QColor(20,110,255,65))
        glow.setColorAt(.55, QColor(0,90,255,24))
        glow.setColorAt(1, QColor(0,0,0,0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPoint(int(cx),int(cy)), int(r*1.7), int(r*1.7))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(75,174,255,225), 3.2))
        p.drawEllipse(QPoint(int(cx),int(cy)), int(r), int(r))
        p.setPen(QPen(QColor(175,225,255,165), 1.2))
        p.drawEllipse(QPoint(int(cx),int(cy)), int(r*.84), int(r*.84))

class OrbWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(260,190)
        self.canvas = OrbCanvas(self)
        self.canvas.setGeometry(0,0,260,190)

    def show_animated(self):
        screen = self.screen()
        area = screen.availableGeometry()
        target = QPoint(area.x()+(area.width()-self.width())//2,
                        area.y()+int(area.height()*.60)-self.height()//2)
        start = QPoint(target.x(), area.bottom()+20)
        self.move(start)
        self.show()
        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(520)
        self.anim.setStartValue(start)
        self.anim.setEndValue(target)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.start()
