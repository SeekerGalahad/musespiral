"""发布归因的纯计算（Domain，零 I/O）。"""

from .attribution import classify_title_style, compute_outlier_attribution

__all__ = ["classify_title_style", "compute_outlier_attribution"]
