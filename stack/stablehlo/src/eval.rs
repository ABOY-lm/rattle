// SPDX-License-Identifier: Apache-2.0

use crate::ir::{
    CompareDir, ConstantValue, ElemType, Error, Module, Op, ReduceOp, TensorType,
    validate_module,
};

#[derive(Clone, Debug, PartialEq)]
pub enum TensorData {
    Float(Vec<f64>),
    Int(Vec<i64>),
    Bool(Vec<bool>),
}

impl TensorData {
    fn len(&self) -> usize {
        match self {
            TensorData::Float(v) => v.len(),
            TensorData::Int(v) => v.len(),
            TensorData::Bool(v) => v.len(),
        }
    }

    fn as_floats(&self) -> Result<&[f64], Error> {
        match self {
            TensorData::Float(v) => Ok(v),
            _ => Err(Error::new("expected float tensor data")),
        }
    }

    fn as_ints(&self) -> Result<&[i64], Error> {
        match self {
            TensorData::Int(v) => Ok(v),
            _ => Err(Error::new("expected integer tensor data")),
        }
    }

    fn as_bools(&self) -> Result<&[bool], Error> {
        match self {
            TensorData::Bool(v) => Ok(v),
            _ => Err(Error::new("expected bool tensor data")),
        }
    }
}

/// Host tensor value for the CPU reference evaluator.
#[derive(Clone, Debug, PartialEq)]
pub struct TensorValue {
    pub ty: TensorType,
    pub data: TensorData,
}

impl TensorValue {
    pub fn f32(shape: Vec<usize>, values: Vec<f32>) -> Result<Self, Error> {
        let ty = TensorType::new(shape, ElemType::F32);
        let n = ty.numel()?;
        if values.len() != n {
            return Err(Error::new(format!(
                "expected {n} values for {}, got {}",
                ty.mlir_type(),
                values.len()
            )));
        }
        Ok(Self {
            ty,
            data: TensorData::Float(values.into_iter().map(|v| v as f64).collect()),
        })
    }

    pub fn f64(shape: Vec<usize>, values: Vec<f64>) -> Result<Self, Error> {
        let ty = TensorType::new(shape, ElemType::F64);
        let n = ty.numel()?;
        if values.len() != n {
            return Err(Error::new(format!(
                "expected {n} values for {}, got {}",
                ty.mlir_type(),
                values.len()
            )));
        }
        Ok(Self {
            ty,
            data: TensorData::Float(values),
        })
    }

    pub fn i64(shape: Vec<usize>, values: Vec<i64>) -> Result<Self, Error> {
        let ty = TensorType::new(shape, ElemType::I64);
        let n = ty.numel()?;
        if values.len() != n {
            return Err(Error::new(format!(
                "expected {n} values for {}, got {}",
                ty.mlir_type(),
                values.len()
            )));
        }
        Ok(Self {
            ty,
            data: TensorData::Int(values),
        })
    }

    pub fn bool(shape: Vec<usize>, values: Vec<bool>) -> Result<Self, Error> {
        let ty = TensorType::new(shape, ElemType::I1);
        let n = ty.numel()?;
        if values.len() != n {
            return Err(Error::new(format!(
                "expected {n} values for {}, got {}",
                ty.mlir_type(),
                values.len()
            )));
        }
        Ok(Self {
            ty,
            data: TensorData::Bool(values),
        })
    }

    pub fn as_floats(&self) -> Result<&[f64], Error> {
        self.data.as_floats()
    }

    pub fn as_ints(&self) -> Result<&[i64], Error> {
        self.data.as_ints()
    }

    pub fn as_bools(&self) -> Result<&[bool], Error> {
        self.data.as_bools()
    }
}

fn unravel(mut flat: usize, shape: &[usize]) -> Vec<usize> {
    let mut coords = vec![0usize; shape.len()];
    for i in (0..shape.len()).rev() {
        let d = shape[i];
        coords[i] = flat % d;
        flat /= d;
    }
    coords
}

fn ravel(coords: &[usize], shape: &[usize]) -> usize {
    let mut idx = 0usize;
    for (&c, &d) in coords.iter().zip(shape.iter()) {
        idx = idx * d + c;
    }
    idx
}

fn check_data_matches_elem(data: &TensorData, elem: ElemType) -> bool {
    match elem {
        ElemType::F32 | ElemType::F64 | ElemType::F16 | ElemType::BF16 => {
            matches!(data, TensorData::Float(_))
        }
        ElemType::I32 | ElemType::I64 => matches!(data, TensorData::Int(_)),
        ElemType::I1 => matches!(data, TensorData::Bool(_)),
    }
}

fn eval_binary_float(a: &[f64], b: &[f64], f: impl Fn(f64, f64) -> f64) -> TensorData {
    TensorData::Float(a.iter().zip(b.iter()).map(|(&x, &y)| f(x, y)).collect())
}

fn eval_binary_int(a: &[i64], b: &[i64], f: impl Fn(i64, i64) -> i64) -> TensorData {
    TensorData::Int(a.iter().zip(b.iter()).map(|(&x, &y)| f(x, y)).collect())
}

fn gather_by_index(data: &TensorData, indices: &[usize]) -> TensorData {
    match data {
        TensorData::Float(v) => TensorData::Float(indices.iter().map(|&i| v[i]).collect()),
        TensorData::Int(v) => TensorData::Int(indices.iter().map(|&i| v[i]).collect()),
        TensorData::Bool(v) => TensorData::Bool(indices.iter().map(|&i| v[i]).collect()),
    }
}

fn cmp_values<T: PartialOrd>(a: T, b: T, dir: CompareDir) -> bool {
    match dir {
        CompareDir::Eq => a == b,
        CompareDir::Ne => a != b,
        CompareDir::Lt => a < b,
        CompareDir::Le => a <= b,
        CompareDir::Gt => a > b,
        CompareDir::Ge => a >= b,
    }
}

/// Validate and evaluate `module` on the CPU reference interpreter.
pub fn eval_module(module: &Module, args: &[TensorValue]) -> Result<TensorValue, Error> {
    let types = validate_module(module)?;
    if args.len() != module.params.len() {
        return Err(Error::new(format!(
            "expected {} arguments, got {}",
            module.params.len(),
            args.len()
        )));
    }

    let mut values: Vec<TensorValue> = Vec::with_capacity(types.len());
    for (i, (arg, expected)) in args.iter().zip(module.params.iter()).enumerate() {
        if &arg.ty != expected {
            return Err(Error::new(format!(
                "argument {i} type mismatch (expected {}, got {})",
                expected.mlir_type(),
                arg.ty.mlir_type()
            )));
        }
        if !check_data_matches_elem(&arg.data, expected.elem)
            || arg.data.len() != expected.numel()?
        {
            return Err(Error::new(format!(
                "argument {i} buffer does not match {}",
                expected.mlir_type()
            )));
        }
        values.push(arg.clone());
    }

    let n_params = module.params.len();
    for (op_idx, op) in module.ops.iter().enumerate() {
        let out_ty = types[n_params + op_idx].clone();
        let n_out = out_ty.numel()?;
        let data = match op {
            Op::Constant { value, ty: _ } => match value {
                ConstantValue::SplatF64(v) => TensorData::Float(vec![*v; n_out]),
                ConstantValue::DenseF64(vals) => TensorData::Float(vals.clone()),
                ConstantValue::SplatI64(v) => TensorData::Int(vec![*v; n_out]),
                ConstantValue::SplatBool(v) => TensorData::Bool(vec![*v; n_out]),
            },
            Op::Add { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| x + y)
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    eval_binary_int(a, b, |x, y| x.wrapping_add(y))
                }
                _ => return Err(Error::new("unsupported operand types for add")),
            },
            Op::Subtract { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| x - y)
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    eval_binary_int(a, b, |x, y| x.wrapping_sub(y))
                }
                _ => return Err(Error::new("unsupported operand types for subtract")),
            },
            Op::Multiply { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| x * y)
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    eval_binary_int(a, b, |x, y| x.wrapping_mul(y))
                }
                _ => return Err(Error::new("unsupported operand types for multiply")),
            },
            Op::Divide { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| x / y)
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    let mut out = Vec::with_capacity(a.len());
                    for (&x, &y) in a.iter().zip(b.iter()) {
                        if y == 0 {
                            return Err(Error::new("integer division by zero"));
                        }
                        out.push(x.wrapping_div(y));
                    }
                    TensorData::Int(out)
                }
                _ => return Err(Error::new("unsupported operand types for divide")),
            },
            Op::Maximum { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| {
                        if x.is_nan() || y.is_nan() {
                            f64::NAN
                        } else if x >= y {
                            x
                        } else {
                            y
                        }
                    })
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    eval_binary_int(a, b, |x, y| x.max(y))
                }
                _ => return Err(Error::new("unsupported operand types for maximum")),
            },
            Op::Minimum { lhs, rhs } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => {
                    eval_binary_float(a, b, |x, y| {
                        if x.is_nan() || y.is_nan() {
                            f64::NAN
                        } else if x <= y {
                            x
                        } else {
                            y
                        }
                    })
                }
                (TensorData::Int(a), TensorData::Int(b)) => {
                    eval_binary_int(a, b, |x, y| x.min(y))
                }
                _ => return Err(Error::new("unsupported operand types for minimum")),
            },
            Op::Negate { input } => match &values[input.0].data {
                TensorData::Float(v) => TensorData::Float(v.iter().map(|&x| -x).collect()),
                TensorData::Int(v) => {
                    TensorData::Int(v.iter().map(|&x| x.wrapping_neg()).collect())
                }
                TensorData::Bool(_) => return Err(Error::new("negate does not support i1")),
            },
            Op::Exponential { input } => {
                let v = values[input.0].data.as_floats()?;
                TensorData::Float(v.iter().map(|&x| x.exp()).collect())
            }
            Op::Log { input } => {
                let v = values[input.0].data.as_floats()?;
                TensorData::Float(v.iter().map(|&x| x.ln()).collect())
            }
            Op::Tanh { input } => {
                let v = values[input.0].data.as_floats()?;
                TensorData::Float(v.iter().map(|&x| x.tanh()).collect())
            }
            Op::Compare {
                lhs,
                rhs,
                dir,
                kind: _,
            } => match (&values[lhs.0].data, &values[rhs.0].data) {
                (TensorData::Float(a), TensorData::Float(b)) => TensorData::Bool(
                    a.iter()
                        .zip(b.iter())
                        .map(|(&x, &y)| cmp_values(x, y, *dir))
                        .collect(),
                ),
                (TensorData::Int(a), TensorData::Int(b)) => TensorData::Bool(
                    a.iter()
                        .zip(b.iter())
                        .map(|(&x, &y)| cmp_values(x, y, *dir))
                        .collect(),
                ),
                (TensorData::Bool(a), TensorData::Bool(b)) => TensorData::Bool(
                    a.iter()
                        .zip(b.iter())
                        .map(|(&x, &y)| cmp_values(x, y, *dir))
                        .collect(),
                ),
                _ => return Err(Error::new("mismatched operand types for compare")),
            },
            Op::Select {
                pred,
                on_true,
                on_false,
            } => {
                let p = values[pred.0].data.as_bools()?;
                match (&values[on_true.0].data, &values[on_false.0].data) {
                    (TensorData::Float(a), TensorData::Float(b)) => TensorData::Float(
                        p.iter()
                            .enumerate()
                            .map(|(i, &c)| if c { a[i] } else { b[i] })
                            .collect(),
                    ),
                    (TensorData::Int(a), TensorData::Int(b)) => TensorData::Int(
                        p.iter()
                            .enumerate()
                            .map(|(i, &c)| if c { a[i] } else { b[i] })
                            .collect(),
                    ),
                    (TensorData::Bool(a), TensorData::Bool(b)) => TensorData::Bool(
                        p.iter()
                            .enumerate()
                            .map(|(i, &c)| if c { a[i] } else { b[i] })
                            .collect(),
                    ),
                    _ => return Err(Error::new("mismatched branch types for select")),
                }
            }
            Op::Reshape { input, .. } => values[input.0].data.clone(),
            Op::Transpose { input, permutation } => {
                let src = &values[input.0];
                let mut indices = Vec::with_capacity(n_out);
                for flat in 0..n_out {
                    let out_coords = unravel(flat, &out_ty.shape);
                    let mut in_coords = vec![0usize; src.ty.rank()];
                    for (out_axis, &in_axis) in permutation.iter().enumerate() {
                        in_coords[in_axis] = out_coords[out_axis];
                    }
                    indices.push(ravel(&in_coords, &src.ty.shape));
                }
                gather_by_index(&src.data, &indices)
            }
            Op::BroadcastInDim {
                input,
                broadcast_dims,
                ..
            } => {
                let src = &values[input.0];
                let mut indices = Vec::with_capacity(n_out);
                for flat in 0..n_out {
                    let out_coords = unravel(flat, &out_ty.shape);
                    let in_coords: Vec<usize> =
                        broadcast_dims.iter().map(|&d| out_coords[d]).collect();
                    indices.push(ravel(&in_coords, &src.ty.shape));
                }
                gather_by_index(&src.data, &indices)
            }
            Op::Slice {
                input,
                starts,
                strides,
                ..
            } => {
                let src = &values[input.0];
                let mut indices = Vec::with_capacity(n_out);
                for flat in 0..n_out {
                    let out_coords = unravel(flat, &out_ty.shape);
                    let in_coords: Vec<usize> = out_coords
                        .iter()
                        .enumerate()
                        .map(|(i, &c)| starts[i] + c * strides[i])
                        .collect();
                    indices.push(ravel(&in_coords, &src.ty.shape));
                }
                gather_by_index(&src.data, &indices)
            }
            Op::Concatenate { inputs, dim } => {
                let mut offsets = Vec::with_capacity(inputs.len());
                let mut acc = 0usize;
                for &id in inputs {
                    offsets.push(acc);
                    acc += values[id.0].ty.shape[*dim];
                }
                match &values[inputs[0].0].data {
                    TensorData::Float(_) => {
                        let mut out = Vec::with_capacity(n_out);
                        for flat in 0..n_out {
                            let mut coords = unravel(flat, &out_ty.shape);
                            let c = coords[*dim];
                            let (idx, off) = find_concat_owner(&offsets, c);
                            coords[*dim] = c - off;
                            let src = &values[inputs[idx].0];
                            out.push(src.data.as_floats()?[ravel(&coords, &src.ty.shape)]);
                        }
                        TensorData::Float(out)
                    }
                    TensorData::Int(_) => {
                        let mut out = Vec::with_capacity(n_out);
                        for flat in 0..n_out {
                            let mut coords = unravel(flat, &out_ty.shape);
                            let c = coords[*dim];
                            let (idx, off) = find_concat_owner(&offsets, c);
                            coords[*dim] = c - off;
                            let src = &values[inputs[idx].0];
                            out.push(src.data.as_ints()?[ravel(&coords, &src.ty.shape)]);
                        }
                        TensorData::Int(out)
                    }
                    TensorData::Bool(_) => {
                        let mut out = Vec::with_capacity(n_out);
                        for flat in 0..n_out {
                            let mut coords = unravel(flat, &out_ty.shape);
                            let c = coords[*dim];
                            let (idx, off) = find_concat_owner(&offsets, c);
                            coords[*dim] = c - off;
                            let src = &values[inputs[idx].0];
                            out.push(src.data.as_bools()?[ravel(&coords, &src.ty.shape)]);
                        }
                        TensorData::Bool(out)
                    }
                }
            }
            Op::DotGeneral {
                lhs,
                rhs,
                dims,
                precision: _,
            } => {
                let lv = &values[lhs.0];
                let rv = &values[rhs.0];

                let lhs_free: Vec<usize> = (0..lv.ty.rank())
                    .filter(|a| !dims.lhs_batching.contains(a) && !dims.lhs_contracting.contains(a))
                    .collect();
                let rhs_free: Vec<usize> = (0..rv.ty.rank())
                    .filter(|a| !dims.rhs_batching.contains(a) && !dims.rhs_contracting.contains(a))
                    .collect();
                let contract_shape: Vec<usize> =
                    dims.lhs_contracting.iter().map(|&a| lv.ty.shape[a]).collect();
                let mut contract_len: usize = 1;
                for &d in &contract_shape {
                    contract_len *= d;
                }

                if out_ty.elem.is_float() {
                    let la = lv.data.as_floats()?;
                    let ra = rv.data.as_floats()?;
                    let mut out = vec![0.0_f64; n_out];
                    for (flat, slot) in out.iter_mut().enumerate() {
                        let out_coords = unravel(flat, &out_ty.shape);
                        let nb = dims.lhs_batching.len();
                        let nl = lhs_free.len();

                        let mut lc = vec![0usize; lv.ty.rank()];
                        let mut rc = vec![0usize; rv.ty.rank()];
                        for b in 0..nb {
                            lc[dims.lhs_batching[b]] = out_coords[b];
                            rc[dims.rhs_batching[b]] = out_coords[b];
                        }
                        for i in 0..nl {
                            lc[lhs_free[i]] = out_coords[nb + i];
                        }
                        for i in 0..rhs_free.len() {
                            rc[rhs_free[i]] = out_coords[nb + nl + i];
                        }

                        let mut acc = 0.0_f64;
                        for k_flat in 0..contract_len {
                            let kc = unravel(k_flat, &contract_shape);
                            for (j, &k_val) in kc.iter().enumerate() {
                                lc[dims.lhs_contracting[j]] = k_val;
                                rc[dims.rhs_contracting[j]] = k_val;
                            }
                            acc += la[ravel(&lc, &lv.ty.shape)] * ra[ravel(&rc, &rv.ty.shape)];
                        }
                        *slot = acc;
                    }
                    TensorData::Float(out)
                } else {
                    let la = lv.data.as_ints()?;
                    let ra = rv.data.as_ints()?;
                    let mut out = vec![0_i64; n_out];
                    for (flat, slot) in out.iter_mut().enumerate() {
                        let out_coords = unravel(flat, &out_ty.shape);
                        let nb = dims.lhs_batching.len();
                        let nl = lhs_free.len();

                        let mut lc = vec![0usize; lv.ty.rank()];
                        let mut rc = vec![0usize; rv.ty.rank()];
                        for b in 0..nb {
                            lc[dims.lhs_batching[b]] = out_coords[b];
                            rc[dims.rhs_batching[b]] = out_coords[b];
                        }
                        for i in 0..nl {
                            lc[lhs_free[i]] = out_coords[nb + i];
                        }
                        for i in 0..rhs_free.len() {
                            rc[rhs_free[i]] = out_coords[nb + nl + i];
                        }

                        let mut acc = 0_i64;
                        for k_flat in 0..contract_len {
                            let kc = unravel(k_flat, &contract_shape);
                            for (j, &k_val) in kc.iter().enumerate() {
                                lc[dims.lhs_contracting[j]] = k_val;
                                rc[dims.rhs_contracting[j]] = k_val;
                            }
                            let prod = la[ravel(&lc, &lv.ty.shape)]
                                .wrapping_mul(ra[ravel(&rc, &rv.ty.shape)]);
                            acc = acc.wrapping_add(prod);
                        }
                        *slot = acc;
                    }
                    TensorData::Int(out)
                }
            }
            Op::Reduce {
                input,
                init,
                dims,
                op: reduce_op,
            } => {
                let src = &values[input.0];
                let kept_axes: Vec<usize> = (0..src.ty.rank())
                    .filter(|a| !dims.contains(a))
                    .collect();
                let red_shape: Vec<usize> = dims.iter().map(|&a| src.ty.shape[a]).collect();
                let mut red_len: usize = 1;
                for &d in &red_shape {
                    red_len *= d;
                }

                if out_ty.elem.is_float() {
                    let src_f = src.data.as_floats()?;
                    let init_v = values[init.0].data.as_floats()?[0];
                    let mut out = vec![init_v; n_out];
                    for (flat, slot) in out.iter_mut().enumerate() {
                        let out_coords = unravel(flat, &out_ty.shape);
                        let mut in_coords = vec![0usize; src.ty.rank()];
                        for (oi, &ia) in kept_axes.iter().enumerate() {
                            in_coords[ia] = out_coords[oi];
                        }
                        let mut acc = init_v;
                        for r_flat in 0..red_len {
                            let rc = unravel(r_flat, &red_shape);
                            for (ri, &rv) in rc.iter().enumerate() {
                                in_coords[dims[ri]] = rv;
                            }
                            let x = src_f[ravel(&in_coords, &src.ty.shape)];
                            acc = match reduce_op {
                                ReduceOp::Add => acc + x,
                                ReduceOp::Maximum => {
                                    if acc.is_nan() || x.is_nan() {
                                        f64::NAN
                                    } else if acc >= x {
                                        acc
                                    } else {
                                        x
                                    }
                                }
                            };
                        }
                        *slot = acc;
                    }
                    TensorData::Float(out)
                } else {
                    let src_i = src.data.as_ints()?;
                    let init_v = values[init.0].data.as_ints()?[0];
                    let mut out = vec![init_v; n_out];
                    for (flat, slot) in out.iter_mut().enumerate() {
                        let out_coords = unravel(flat, &out_ty.shape);
                        let mut in_coords = vec![0usize; src.ty.rank()];
                        for (oi, &ia) in kept_axes.iter().enumerate() {
                            in_coords[ia] = out_coords[oi];
                        }
                        let mut acc = init_v;
                        for r_flat in 0..red_len {
                            let rc = unravel(r_flat, &red_shape);
                            for (ri, &rv) in rc.iter().enumerate() {
                                in_coords[dims[ri]] = rv;
                            }
                            let x = src_i[ravel(&in_coords, &src.ty.shape)];
                            acc = match reduce_op {
                                ReduceOp::Add => acc.wrapping_add(x),
                                ReduceOp::Maximum => acc.max(x),
                            };
                        }
                        *slot = acc;
                    }
                    TensorData::Int(out)
                }
            }
            Op::Convert { input, target_elem } => match (&values[input.0].data, target_elem) {
                (TensorData::Float(v), e) if e.is_float() => TensorData::Float(v.clone()),
                (TensorData::Int(v), e) if e.is_float() => {
                    TensorData::Float(v.iter().map(|&x| x as f64).collect())
                }
                (TensorData::Bool(v), e) if e.is_float() => {
                    TensorData::Float(v.iter().map(|&x| if x { 1.0 } else { 0.0 }).collect())
                }
                (TensorData::Float(v), e) if e.is_integer() => {
                    TensorData::Int(v.iter().map(|&x| x as i64).collect())
                }
                (TensorData::Int(v), e) if e.is_integer() => TensorData::Int(v.clone()),
                (TensorData::Bool(v), e) if e.is_integer() => {
                    TensorData::Int(v.iter().map(|&x| i64::from(x)).collect())
                }
                (TensorData::Float(v), ElemType::I1) => {
                    TensorData::Bool(v.iter().map(|&x| x != 0.0).collect())
                }
                (TensorData::Int(v), ElemType::I1) => {
                    TensorData::Bool(v.iter().map(|&x| x != 0).collect())
                }
                (TensorData::Bool(v), ElemType::I1) => TensorData::Bool(v.clone()),
                _ => return Err(Error::new("unsupported convert pair")),
            },
        };
        values.push(TensorValue { ty: out_ty, data });
    }

    Ok(values[module.result.0].clone())
}

fn find_concat_owner(offsets: &[usize], coord: usize) -> (usize, usize) {
    let mut chosen = 0usize;
    for (i, &off) in offsets.iter().enumerate() {
        if off <= coord {
            chosen = i;
        } else {
            break;
        }
    }
    (chosen, offsets[chosen])
}
