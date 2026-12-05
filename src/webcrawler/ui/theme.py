"""深色专业主题：配色常量与全局 QSS。"""
from __future__ import annotations

COLORS = {
    "bg": "#0e1117",
    "bg_alt": "#11161f",
    "sidebar": "#121821",
    "panel": "#151b26",
    "card": "#1a2130",
    "card_hover": "#1f2839",
    "card_soft": "#161d29",
    "border": "#27303f",
    "border_light": "#33405a",
    "text": "#e9eefb",
    "text_sub": "#8b96ab",
    "text_dim": "#5d687c",
    "accent": "#4f8cff",
    "accent_hover": "#6ba1ff",
    "accent_dim": "#2b4a85",
    "success": "#2fbf71",
    "warn": "#f0a93b",
    "danger": "#ef5b5b",
    "purple": "#8b7cf6",
    "cyan": "#31c1d6",
}


def qss(accent: str = "#4f8cff") -> str:
    c = dict(COLORS)
    c["accent"] = accent
    return f"""
* {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    outline: none;
}}
QWidget {{
    color: {c['text']};
    background: transparent;
}}
QMainWindow, #Root {{
    background: {c['bg']};
}}
#Sidebar {{
    background: {c['sidebar']};
    border-right: 1px solid {c['border']};
}}
#TopBar {{
    background: {c['bg_alt']};
    border-bottom: 1px solid {c['border']};
}}
#Page {{
    background: {c['bg']};
}}
#Card {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 12px;
}}
#CardSoft {{
    background: {c['card_soft']};
    border: 1px solid {c['border']};
    border-radius: 10px;
}}
#StatCard {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 12px;
}}
#StatCard:hover {{
    border: 1px solid {c['border_light']};
    background: {c['card_hover']};
}}
QLabel#PageTitle {{
    font-size: 22px;
    font-weight: 600;
    color: {c['text']};
}}
QLabel#PageDesc {{
    font-size: 13px;
    color: {c['text_sub']};
}}
QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {c['text']};
}}
QLabel#Muted {{
    color: {c['text_sub']};
    font-size: 12px;
}}
QLabel#Dim {{
    color: {c['text_dim']};
    font-size: 12px;
}}
QLabel#StatValue {{
    font-size: 26px;
    font-weight: 600;
    color: {c['text']};
}}
QLabel#StatLabel {{
    font-size: 12px;
    color: {c['text_sub']};
}}
QLabel#BrandName {{
    font-size: 15px;
    font-weight: 600;
    color: {c['text']};
}}
QLabel#BrandSub {{
    font-size: 11px;
    color: {c['text_dim']};
}}
QLabel#Badge {{
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
}}
QPushButton {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 8px;
    padding: 7px 16px;
    color: {c['text']};
}}
QPushButton:hover {{
    background: {c['card_hover']};
    border-color: {c['border_light']};
}}
QPushButton:pressed {{
    background: {c['panel']};
}}
QPushButton:disabled {{
    color: {c['text_dim']};
    background: {c['panel']};
    border-color: {c['border']};
}}
QPushButton#Primary {{
    background: {c['accent']};
    border: 1px solid {c['accent']};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: {c['accent_hover']};
    border-color: {c['accent_hover']};
}}
QPushButton#Primary:disabled {{
    background: {c['accent_dim']};
    border-color: {c['accent_dim']};
    color: #c8d6ee;
}}
QPushButton#Danger {{
    background: transparent;
    border: 1px solid #58343a;
    color: {c['danger']};
}}
QPushButton#Danger:hover {{
    background: #2a1c22;
    border-color: {c['danger']};
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid {c['border']};
}}
QPushButton#Ghost:hover {{
    background: {c['card']};
}}
QPushButton#LinkBtn {{
    background: transparent;
    border: none;
    color: {c['accent']};
    padding: 4px 6px;
}}
QPushButton#LinkBtn:hover {{
    color: {c['accent_hover']};
    text-decoration: underline;
}}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {c['bg_alt']};
    border: 1px solid {c['border']};
    border-radius: 8px;
    padding: 7px 10px;
    color: {c['text']};
    selection-background-color: {c['accent_dim']};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {c['accent']};
}}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{
    color: {c['text_dim']};
}}
QLineEdit#Search {{
    background: {c['card_soft']};
    padding-left: 12px;
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {c['card']};
    border: 1px solid {c['border_light']};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {c['accent_dim']};
    outline: none;
}}
QCheckBox, QRadioButton {{
    color: {c['text']};
    spacing: 8px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {c['border_light']};
    border-radius: 4px;
    background: {c['bg_alt']};
}}
QCheckBox::indicator:checked {{
    background: {c['accent']};
    border-color: {c['accent']};
}}
QCheckBox::indicator:hover {{
    border-color: {c['accent']};
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QRadioButton::indicator:checked {{
    background: {c['accent']};
    border-color: {c['accent']};
}}
QProgressBar {{
    background: #0b1119;
    border: 1px solid #222c3d;
    border-radius: 6px;
    height: 10px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    border-radius: 6px;
    background: {c['accent']};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2c374b;
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3b4a64;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #2c374b;
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QTableWidget, QTableView {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 10px;
    gridline-color: transparent;
    selection-background-color: {c['accent_dim']};
    selection-color: {c['text']};
    alternate-background-color: {c['card_soft']};
}}
QTableWidget::item, QTableView::item {{
    padding: 4px 6px;
    border: none;
}}
QHeaderView::section {{
    background: {c['card_soft']};
    color: {c['text_sub']};
    border: none;
    border-bottom: 1px solid {c['border']};
    padding: 9px 8px;
    font-weight: 600;
    font-size: 12px;
}}
QTableCornerButton::section {{
    background: {c['card_soft']};
    border: none;
}}
QListWidget#ImageGrid {{
    background: transparent;
    border: none;
}}
QListWidget#ImageGrid::item {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 10px;
    margin: 6px;
    color: {c['text']};
}}
QListWidget#ImageGrid::item:hover {{
    border-color: {c['border_light']};
    background: {c['card_hover']};
}}
QListWidget#ImageGrid::item:selected {{
    border: 1px solid {c['accent']};
    background: {c['card_hover']};
}}
QListWidget, QTreeWidget, QListView, QTreeView {{
    background: {c['card']};
    border: 1px solid {c['border']};
    border-radius: 10px;
    outline: none;
}}
QListWidget::item {{
    padding: 8px;
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background: {c['accent_dim']};
}}
QToolButton {{
    background: transparent;
    border: none;
    border-radius: 8px;
    color: {c['text_sub']};
    padding: 8px 12px;
    text-align: left;
}}
QToolButton:hover {{
    background: {c['panel']};
    color: {c['text']};
}}
QToolButton:checked {{
    background: {c['card']};
    color: {c['text']};
}}
QToolButton#NavBtn {{
    font-size: 13.5px;
    padding: 9px 12px;
    margin: 2px 10px;
}}
QToolButton#NavBtn:checked {{
    background: {c['card']};
    color: {c['accent']};
    font-weight: 600;
}}
QToolButton#IconOnly {{
    padding: 6px;
    border-radius: 8px;
}}
QToolButton#IconOnly:hover {{
    background: {c['card']};
}}
QMenu {{
    background: {c['card']};
    border: 1px solid {c['border_light']};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 22px 7px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {c['accent_dim']};
}}
QMenu::separator {{
    height: 1px;
    background: {c['border']};
    margin: 4px 8px;
}}
QToolTip {{
    background: {c['card']};
    color: {c['text']};
    border: 1px solid {c['border_light']};
    padding: 5px 8px;
    border-radius: 6px;
}}
QDialog {{
    background: {c['bg']};
}}
QMessageBox {{
    background: {c['bg']};
}}
QMessageBox QLabel {{
    color: {c['text']};
}}
QSplitter::handle {{
    background: transparent;
    width: 6px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {c['border']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {c['accent']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {c['text']};
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 6px;
}}
QGroupBox {{
    border: 1px solid {c['border']};
    border-radius: 10px;
    margin-top: 14px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {c['text_sub']};
}}
QTabWidget::pane {{
    border: 1px solid {c['border']};
    border-radius: 10px;
    background: {c['card']};
}}
QTabBar::tab {{
    background: transparent;
    color: {c['text_sub']};
    padding: 8px 16px;
    border-radius: 8px;
    margin-right: 4px;
}}
QTabBar::tab:selected {{
    background: {c['card']};
    color: {c['text']};
}}
"""
