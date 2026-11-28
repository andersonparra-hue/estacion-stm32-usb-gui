"""Tema oscuro unico de la GUI: paleta de Qt + hoja de estilo + colores de las graficas."""
from PySide6.QtGui import QColor, QFont, QPalette

BG, PANEL, INPUT = "#1c2030", "#252a3d", "#323853"
BORDER, TEXT, MUTED = "#3d4466", "#e8ebf5", "#9aa3c0"
ACCENT, ACCENT_HOVER = "#2f80ed", "#4a93f5"
OK, BAD, WARN, OFF = "#3ddc97", "#ff6b6b", "#ffca3a", "#5d6685"
PLOT_BG, PLOT_FG = "#161a27", "#cfd6ea"
CURVE_T, CURVE_F, PEAK = "#4fc3f7", "#ffb74d", "#69f0ae"

STYLE = f"""
QToolTip {{ background:{PANEL}; color:{TEXT}; border:1px solid {BORDER}; padding:4px; }}
QGroupBox {{ background:{PANEL}; border:1px solid {BORDER}; border-radius:8px;
             margin-top:16px; padding:14px 10px 10px 10px; font-weight:600; }}
QGroupBox::title {{ subcontrol-origin:margin; subcontrol-position:top left; left:12px; padding:0 6px;
                    color:{ACCENT_HOVER}; }}
QTabWidget::pane {{ border:1px solid {BORDER}; border-radius:8px; background:{BG}; top:-1px; }}
QTabBar::tab {{ background:{PANEL}; color:{MUTED}; padding:9px 22px; margin-right:3px;
                border:1px solid {BORDER}; border-bottom:none;
                border-top-left-radius:8px; border-top-right-radius:8px; }}
QTabBar::tab:selected {{ background:{ACCENT}; color:white; font-weight:600; }}
QTabBar::tab:hover:!selected {{ background:{INPUT}; color:{TEXT}; }}
QPushButton {{ background:{INPUT}; color:{TEXT}; border:1px solid {BORDER}; border-radius:6px;
               padding:6px 14px; min-height:20px; }}
QPushButton:hover {{ background:#3e4568; border-color:{ACCENT}; }}
QPushButton:pressed {{ background:{ACCENT}; }}
QPushButton:disabled {{ background:{PANEL}; color:{OFF}; border-color:{PANEL}; }}
QPushButton[primary="true"] {{ background:{ACCENT}; border-color:{ACCENT}; color:white; font-weight:600; }}
QPushButton[primary="true"]:hover {{ background:{ACCENT_HOVER}; }}
QPushButton[primary="true"]:disabled {{ background:{PANEL}; color:{OFF}; }}
QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit {{ min-height:24px; }}
QCheckBox {{ spacing:8px; min-height:22px; }}
QSplitter::handle {{ background:{BORDER}; height:3px; }}
QStatusBar {{ color:{MUTED}; }}
QScrollArea {{ border:none; background:transparent; }}
"""


def apply(app):
    app.setStyle("Fusion")
    f = QFont("Segoe UI", 10)
    app.setFont(f)
    p = QPalette()
    role = QPalette.ColorRole
    for r, c in [(role.Window, BG), (role.WindowText, TEXT), (role.Base, INPUT), (role.AlternateBase, PANEL),
                 (role.Text, TEXT), (role.Button, INPUT), (role.ButtonText, TEXT), (role.ToolTipBase, PANEL),
                 (role.ToolTipText, TEXT), (role.Highlight, ACCENT), (role.HighlightedText, "#ffffff"),
                 (role.PlaceholderText, MUTED), (role.Link, ACCENT_HOVER)]:
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.Disabled, r, QColor(OFF))
    app.setPalette(p)
    app.setStyleSheet(STYLE)
