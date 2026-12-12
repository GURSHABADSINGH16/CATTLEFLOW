# The look of the whole program: colours and the style sheet.
# Change a colour here and it changes everywhere.

PALETTES = {
    "light": {
        "bg": "#f3f6f4",
        "surface": "#ffffff",
        "text": "#1f2933",
        "muted": "#6b7a74",
        "border": "#d3dcd7",
        "header": "#e6ede9",
        "accent": "#2e7d46",
        "accent_hover": "#256a3a",
        "accent_text": "#ffffff",
        "selection": "#cfe6d6",
        "sidebar": "#1d3a2a",
        "sidebar_text": "#d8eadf",
        "sidebar_hover": "#2a4f3a",
        "sidebar_active": "#2e7d46",
    },
    "dark": {
        "bg": "#111615",
        "surface": "#1a201e",
        "text": "#e4ebe7",
        "muted": "#93a29b",
        "border": "#2b3532",
        "header": "#222b28",
        "accent": "#3a9a5b",
        "accent_hover": "#46ad6b",
        "accent_text": "#ffffff",
        "selection": "#264a35",
        "sidebar": "#0b100e",
        "sidebar_text": "#c9d9cf",
        "sidebar_hover": "#18221e",
        "sidebar_active": "#2f8a50",
    },
}

_TEMPLATE = """
QWidget { font-family: "Segoe UI"; font-size: 15px; color: @text@; background: @bg@; }
QLabel { background: transparent; }
QLineEdit, QComboBox { background: @surface@; border: 1px solid @border@; border-radius: 6px; padding: 8px 10px; }
QLineEdit:focus, QComboBox:focus { border: 2px solid @accent@; }
QComboBox QAbstractItemView { background: @surface@; selection-background-color: @selection@; selection-color: @text@; }
QTableWidget { background: @surface@; border: 1px solid @border@; border-radius: 6px; gridline-color: @border@; selection-background-color: @selection@; selection-color: @text@; }
QHeaderView::section { background: @header@; color: @text@; border: none; padding: 8px; font-weight: 600; }
QTableCornerButton::section { background: @header@; border: none; }
QPushButton { background: @accent@; color: @accent_text@; border: none; border-radius: 6px; padding: 10px 18px; font-weight: 600; }
QPushButton:hover { background: @accent_hover@; }
QPushButton#secondary { background: @header@; color: @text@; }
QPushButton#secondary:hover { background: @border@; }
QTabWidget::pane { border: 1px solid @border@; border-radius: 6px; background: @bg@; }
QTabBar::tab { background: @header@; color: @text@; padding: 10px 18px; margin-right: 2px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: @accent@; color: @accent_text@; }
QLabel#title { font-size: 24px; font-weight: 700; }
QLabel#hint { color: @muted@; font-size: 13px; }
QLabel#total { font-size: 36px; font-weight: 700; }
QFrame#sidebar { background: @sidebar@; }
QFrame#sidebar QLabel { background: transparent; color: @sidebar_text@; }
QLabel#brand { font-size: 20px; font-weight: 700; color: #ffffff; padding: 6px 10px; }
QLabel#practice { font-size: 12px; font-weight: 700; color: #1f2933; background: #f2c94c; border-radius: 6px; padding: 6px 10px; }
QPushButton#nav { background: transparent; color: @sidebar_text@; text-align: left; padding: 12px 16px; border-radius: 8px; font-weight: 500; }
QPushButton#nav:hover { background: @sidebar_hover@; }
QPushButton#nav:checked { background: @sidebar_active@; color: #ffffff; font-weight: 700; }
QPushButton#navfoot { background: transparent; color: @sidebar_text@; text-align: left; padding: 10px 16px; border-radius: 8px; font-weight: 400; }
QPushButton#navfoot:hover { background: @sidebar_hover@; }
QScrollBar:vertical { background: @bg@; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: @border@; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: @surface@; color: @text@; border: 1px solid @border@; }
"""


def build_style(name="light"):
    """The style sheet text for 'light' or 'dark'."""
    colours = PALETTES.get(name, PALETTES["light"])
    text = _TEMPLATE
    for key, value in colours.items():
        text = text.replace("@" + key + "@", value)
    return text
