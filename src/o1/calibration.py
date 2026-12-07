"""Calibrate only predictions from the declared B04/B05 temporal folds."""

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import softmax

from .models import decision_margin

MODES = ("全托管", "半托管", "自运营")


def apply_calibration(lgb, xgb, modes, weight, temperatures):
    logits = np.log(np.maximum(lgb, 1e-12))
    if xgb is not None:
        logits = weight * logits + (1 - weight) * np.log(np.maximum(xgb, 1e-12))
    temp = np.array([temperatures.get(mode, 1.0) for mode in modes])
    return softmax(logits / temp[:, None], axis=1)


def loss(p, labels):
    return -float(np.log(np.maximum(p[np.arange(len(p)), labels], 1e-12)).mean())


def cost(p, labels):
    allow = np.asarray([0, 0, 2, 3, 4])[labels]
    reject = np.asarray([12, 8, 2, 0, 0])[labels]
    return float(np.where(decision_margin(p) >= 0, allow, reject).mean())


def calibrate(folds, use_xgb, use_temperature):
    weight = 0.5 if use_xgb else 1.0
    temperatures = dict.fromkeys(MODES, 1.0)
    if not folds:
        return weight, temperatures, {"folds": [], "fallback_defaults": True}
    lgb = np.concatenate([fold[0] for fold in folds])
    xgb = np.concatenate([fold[1] for fold in folds]) if use_xgb else None
    modes = np.concatenate([fold[2] for fold in folds])
    labels = np.concatenate([fold[3] for fold in folds])
    baseline = apply_calibration(lgb, xgb, modes, weight, temperatures)
    steps = 2 if use_temperature and use_xgb else 1
    for _ in range(steps):
        if use_xgb:
            result = minimize_scalar(
                lambda w: loss(apply_calibration(lgb, xgb, modes, w, temperatures), labels),
                bounds=(0, 1), method="bounded", options={"xatol": 0.001},
            )
            weight = float(result.x)
        if use_temperature:
            for name in MODES:
                selected = modes == name
                if not selected.any():
                    continue
                alt = xgb[selected] if use_xgb else None
                result = minimize_scalar(
                    lambda t: loss(apply_calibration(lgb[selected], alt, modes[selected],
                                                     weight, {name: t}), labels[selected]),
                    bounds=(0.5, 2.5), method="bounded", options={"xatol": 0.001},
                )
                temperatures[name] = float(result.x)
    calibrated = apply_calibration(lgb, xgb, modes, weight, temperatures)
    return weight, temperatures, {
        "folds": [fold[4] for fold in folds], "fallback_defaults": False,
        "raw_logloss": loss(baseline, labels), "fitted_logloss": loss(calibrated, labels),
        "raw_cost": cost(baseline, labels), "fitted_cost": cost(calibrated, labels),
    }
