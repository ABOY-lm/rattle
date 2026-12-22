// SPDX-License-Identifier: Apache-2.0

use crate::ir::ElemType;

/// IEEE-754 unit roundoff `u` for floating-point element types (`rfcs/0000-ml-accelerators.md`).
pub fn unit_roundoff(elem: ElemType) -> Option<f64> {
    match elem {
        ElemType::F64 => Some(2.0_f64.powi(-53)),
        ElemType::F32 => Some(2.0_f64.powi(-24)),
        ElemType::F16 => Some(2.0_f64.powi(-11)),
        ElemType::BF16 => Some(2.0_f64.powi(-8)),
        ElemType::I32 | ElemType::I64 | ElemType::I1 => None,
    }
}

/// Order-independent summation bound factor `gamma_n = (n * u) / (1 - n * u)`.
///
/// Returns `None` when `u` is invalid or `n * u >= 1.0`.
pub fn gamma(n: usize, u: f64) -> Option<f64> {
    if !u.is_finite() || u < 0.0 {
        return None;
    }
    let nu = (n as f64) * u;
    if !nu.is_finite() || nu >= 1.0 {
        return None;
    }
    Some(nu / (1.0 - nu))
}

/// Worst-case error bound for a reduction or `dot_general` of `n` terms regardless of summation order.
pub fn dot_error_bound(n: usize, u: f64, sum_abs_products: f64) -> Option<f64> {
    if !sum_abs_products.is_finite() || sum_abs_products < 0.0 {
        return None;
    }
    let g = gamma(n, u)?;
    Some(g * sum_abs_products)
}

/// Returns `true` iff `|actual - exact| <= bound` for finite values.
pub fn within_bound(actual: f64, exact: f64, bound: f64) -> bool {
    actual.is_finite()
        && exact.is_finite()
        && bound.is_finite()
        && bound >= 0.0
        && (actual - exact).abs() <= bound
}
