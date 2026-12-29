"""One complete Gaussian 09 gas-phase, all-positive standard Freq output."""

import numpy as np

from . import _g09_rrho, _g09_thermo_balance, _g09_thermo_table
from ._g09_pair import InvalidPair
from ._g09_thermo_table import InvalidThermo


def parse(data):
    """Return verified public numeric fields. No source excerpt, geometry or path."""
    try:
        view, aux = _g09_thermo_table.read(data)
        _g09_thermo_balance.audit(view, aux)
        _g09_rrho.reconcile(view, aux)
    except (InvalidPair, InvalidThermo):
        raise
    except (
        ValueError,
        ArithmeticError,
        IndexError,
        KeyError,
        TypeError,
        StopIteration,
        np.linalg.LinAlgError,
    ):
        raise InvalidThermo(
            "无法按打印精度完成热化学核对。请检查原始单作业、数字格式和单位。"
        ) from None
    warnings = []
    if view["synthetic"]:
        warnings.append("虚构教学示例。仅演练读数与对账，不能作为计算或实验结果。")
    if view["low_count"]:
        warnings.append(
            f"有 {view['low_count']} 个正波数低于 100 cm⁻¹。低频振动熵对波数敏感，请回看位移、柔性和转动近似。"
        )
    if view["vibration_warning_line"]:
        warnings.append(
            f"原文第 {view['vibration_warning_line']} 行附近提示把部分运动按振动处理可能带来明显误差，请查阅原警告。"
        )
    warnings.extend(
        [
            "采用打印温压下的理想气体刚性转子、未缩放谐振子模型。未作受阻转子、溶液、标准态转换或非谐校正。",
            "分项复算只核对打印值和模型的一致性，不能认证程序执行、平衡构型、稳定性、活化自由能或反应路径。",
        ]
    )
    view["warnings"] = warnings
    return view
