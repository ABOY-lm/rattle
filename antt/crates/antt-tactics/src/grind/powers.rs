// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Powers, opened to products by the form of their exponents.

use super::proof::{Of, P};
use super::splits::Split;
use super::terms::{Head, N};
use super::{Search, Try};
use crate::int::Int;
use crate::omega::kit::K;

/// `c ^ (a + b)` with a numeral `a` is opened only if `c ^ a` has no more bits than about this.
const BITS: i128 = 4_096;
/// How many factors are taken out of a power at a time.
const FACTORS: usize = 3;
/// Powers of one base are related if their exponents differ by no more; a number up to this has few values.
const APART: i128 = 8;

impl Search<'_, '_, '_> {
    fn base_and_exponent(&self, n: N) -> (N, N) {
        (self.kid(n, 0), self.kid(n, 1))
    }

    fn small(&self, n: N) -> Option<i128> {
        self.numeral(n)?.to_i128()
    }

    /// Whether anything was added.
    pub fn take_in_a_power(&mut self, n: N) -> bool {
        self.products.powers.push(n);
        self.by_its_own_form(n)
    }

    /// A numeral's power at a successor is opened at once; all else waits for its means.
    fn by_its_own_form(&mut self, n: N) -> bool {
        let (c, e) = self.base_and_exponent(n);
        let less = (self.numeral(c).filter(|it| it.is_pos())).map(|it| it - &Int::ONE);
        let (step, means) = (self.head(e) == Head::Suc, self.how.means);
        let open = self.numeral(e).is_none();
        let plain = open && self.operation(e) != Some(K::Add);
        if !self.call.for_search {
            let wants = &mut self.met.wants;
            wants.more |= step && less.is_none() && !self.ground;
            wants.exponents |= less.is_some() || !plain || step && self.ground;
            wants.widest |= open;
        }
        let due = means.exponents || step && (means.more || self.numeral(c).is_some());
        let added = due && self.opened(n, e);
        let Some(less) = less.filter(|_| means.exponents && self.products.of_powers.insert((n, n)))
        else {
            return added;
        };
        let (less, one) = (self.numeral_term(&less), self.numeral_term(&Int::ONE));
        let (at, says) = ([less, e].map(|it| self.term(it)), self.order(one, n));
        let ty = self.ty(says);
        let by = self.by(K::PowPos, &at, Of::Type(ty));
        self.know_an_order(one, n, by);
        true
    }

    /// A theorem of `arith` at these numbers, as a path.
    fn by_path(&mut self, k: K, at: &[N], [a, b]: [N; 2]) -> P {
        let at = Vec::from_iter(at.iter().map(|&it| self.term(it)));
        self.by(k, &at, Of::Path(a, b))
    }

    /// The path from `c ^ e` to what it is by the form of `e`.
    fn by_its_exponent(&mut self, c: N, e: N) -> Option<P> {
        let power = |s: &mut Self, k| s.operate(K::Pow, &[c, k]);
        if self.operation(e) == Some(K::Add) {
            let (a, b) = (self.kid(e, 0), self.kid(e, 1));
            let bits = (self.numeral(c)).map_or(0, |it| i128::from(it.bits().div_ceil(8) * 8));
            let cheap = |it| {
                self.small(it)
                    .is_some_and(|k| k <= BITS && bits * k <= BITS)
            };
            ([a, b]
                .iter()
                .all(|&it| self.numeral(it).is_none() || cheap(it)))
            .then_some(())?;
            let (whole, both) = (power(self, e), [power(self, a), power(self, b)]);
            let to = self.operate(K::Mul, &both);
            return Some(self.by_path(K::PowSum, &[c, a, b], [whole, to]));
        }
        // (the exponent and those below it, as far as successors show)
        let mut down = vec![e];
        while let Some(&k) = down.last().filter(|_| down.len() <= FACTORS) {
            down.push(match self.small(k) {
                Some(k @ 1..) if k <= FACTORS as i128 => self.numeral_term(&Int::from(k - 1)),
                None if self.head(k) == Head::Suc => self.kid(k, 0),
                _ => break,
            });
        }
        let last = down.pop()?;
        let (least, one) = (power(self, last), self.numeral_term(&Int::ONE));
        let first = match self.small(last) {
            Some(0) => self.by_path(K::PowNone, &[c], [least, one]),
            _ if down.is_empty() => return None,
            _ => self.refl(least),
        };
        let step = |(less, j): (P, N), &k: &N| {
            let (whole, (power, product)) = (power(self, k), self.ends_of(less));
            let [from, to] = [power, product].map(|it| self.operate(K::Mul, &[c, it]));
            let first = self.by_path(K::PowStep, &[c, j], [whole, from]);
            if from == to {
                return (first, k);
            }
            let then = self.along(from, &[(1, less)], to);
            (self.trans(&[first, then]), k)
        };
        Some(down.iter().rev().fold((first, last), step).0)
    }

    /// Opens the power, once, by the form of `e`, which is the same as its exponent.
    fn opened(&mut self, n: N, e: N) -> bool {
        let (c, own) = self.base_and_exponent(n);
        if self.products.opened_to.get(&n).is_some() || !self.products.of_powers.insert((n, e)) {
            return false;
        }
        let Some(mut path) = self.by_its_exponent(c, e) else {
            return false;
        };
        if own != e {
            let by = self.explain(own, e);
            path = self.at_the_exponent(n, by, path);
        }
        self.open_by(n, path);
        true
    }

    fn open_by(&mut self, n: N, path: P) {
        self.see_and_join(path);
        self.products.opened_to.insert(n, path);
        for (m, factors) in self.monomials() {
            self.without_powers(m, &factors);
        }
    }

    /// The path from the power along `by`, which begins at its exponent, and on along `then`.
    fn at_the_exponent(&mut self, n: N, by: P, then: P) -> P {
        let to = self.ends_of(then).0;
        let first = self.along(n, &[(1, by)], to);
        self.trans(&[first, then])
    }

    /// A late means. Whether anything was added.
    pub fn late_powers(&mut self) -> Try<bool> {
        let all = self.products.powers.so_far();
        let added = all.iter().filter(|&&n| self.by_its_own_form(n)).count() > 0;
        if added {
            return Ok(true);
        }
        if self.how.means.exponents && self.exponents_apart(&all, true)? {
            return Ok(true);
        }
        if !self.how.means.widest {
            return Ok(false);
        }
        let by_the_class = |&n: &N| {
            let form = (self.form(self.kid(n, 1))).filter(|&it| self.head(it) == Head::Suc);
            form.is_some_and(|it| self.opened(n, it))
        };
        Ok(all.iter().any(by_the_class) || self.exponents_apart(&all, false)?)
    }

    /// The next case for which `exponents_apart` asks. Else, for a numeral's power with a wrong value: its exponent is proved to be a
    /// numeral (`Ok`), or a split is asked for on a number that it names, which has few values or, under `Means::widest`, the value 0.
    pub fn a_small_exponent(&mut self) -> Try<Option<Result<(), Split>>> {
        if let Some(&(k, sum)) = self.products.apart.get(self.products.apart_asked.at()) {
            self.products.apart_asked.0 += 1;
            return Ok(Some(Err(Split::Equal(k, sum))));
        } else if !self.how.means.exponents {
            return Ok(None);
        }
        for n in self.products.powers.so_far() {
            let (c, e) = self.base_and_exponent(n);
            if self.numeral(c).is_none() || self.operated(n) == Some(self.value(n)) {
                continue;
            }
            let (most, sum) = (self.numeral_term(&Int::from(APART)), self.lin(e));
            let open = (sum.terms.iter().map(|it| it.0)).find(|&x| self.form(x).is_none());
            let value = self.value(open.unwrap_or(e));
            let (zero, value) = (value.is_zero(), self.numeral_term(&value));
            match open {
                Some(x) if zero && self.how.means.widest || self.follows_le(x, most)?.is_some() => {
                    return Ok(Some(Err(Split::Equal(x, value))));
                }
                None if !self.same(e, value)
                    && let Some(p) = self.follows_eq(e, value)? =>
                {
                    self.see_and_join(p);
                    return Ok(Some(Ok(())));
                }
                _ => {}
            }
        }
        Ok(None)
    }

    /// Relates two powers of one base whose exponents differ by a small number (or, for numerals, by any exponent of a power already in
    /// sight). If they only may, a case is asked for, once for each exponent.
    fn exponents_apart(&mut self, all: &[N], numerals_only: bool) -> Try<bool> {
        for &n in all {
            for &m in all {
                if self.products.opened_to.get(&n).is_some() {
                    break;
                }
                self.toil(1);
                let ((c, k), (base, j)) = (self.base_and_exponent(n), self.base_and_exponent(m));
                if numerals_only && (self.numeral(k).is_none() || self.numeral(j).is_none()) {
                    continue;
                }
                let key = (n, m, self.way.depth.0);
                if n == m || !self.same(c, base) || self.products.held_apart.contains(&key) {
                    continue;
                }
                let apart = &self.value(k) - &self.value(j);
                let in_sight = numerals_only
                    && apart.is_pos()
                    && all.iter().any(|&p| {
                        let (b, e) = self.base_and_exponent(p);
                        self.same(c, b) && self.numeral(e) == Some(&apart)
                    });
                if !in_sight && !matches!(apart.to_i128(), Some(1..=APART)) {
                    continue;
                }
                self.products.held_apart.insert(key);
                let apart = self.numeral_term(&apart);
                let sum = self.operate(K::Add, &[j, apart]);
                if let Some(by) = self.follows_eq(k, sum)? {
                    let then = if self.operation(sum) == Some(K::Add) {
                        self.by_its_exponent(c, sum)
                    } else {
                        // `j + apart` computed to a numeral (`sum`); apply `PowSum` directly at `(c, j, apart)`.
                        let power = |s: &mut Self, e| s.operate(K::Pow, &[c, e]);
                        let (whole, both) =
                            (power(self, sum), [power(self, j), power(self, apart)]);
                        let to = self.operate(K::Mul, &both);
                        Some(self.by_path(K::PowSum, &[c, j, apart], [whole, to]))
                    };
                    if let Some(then) = then {
                        let path = if self.same(k, sum) && k == sum {
                            then
                        } else {
                            self.at_the_exponent(n, by, then)
                        };
                        self.open_by(n, path);
                        return Ok(true);
                    }
                } else if !numerals_only && self.products.apart.iter().all(|it| it.0 != k) {
                    self.products.apart.push((k, sum));
                    return Ok(true);
                }
            }
        }
        Ok(false)
    }
}
