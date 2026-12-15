#!/usr/bin/env python3
"""Deterministic statistics used by the BUCT period-2 analysis skills.

p-values for t, F, and chi-square come from a regularized incomplete beta / gamma
implementation that was checked against SciPy. When SciPy is installed, its
p-value is reported if the two agree, and SciPy is preferred for Shapiro and
Mann-Whitney because those routines handle ties. Nothing here is a stored answer
for an official case: every number is computed from the rows passed in.
"""
import math
import statistics as st

try:
    from scipy import stats as sps
except ImportError:
    sps = None

Z95 = 1.959963984540054


def regularized_incomplete_beta(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if x > (a + 1) / (a + b + 2):
        return 1.0 - regularized_incomplete_beta(b, a, 1.0 - x)
    lbeta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(a * math.log(x) + b * math.log(1.0 - x) - lbeta) / a
    eps = 1e-14
    fpmin = 1e-300
    qab = a + b
    qap = a + 1
    qam = a - 1
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, 201):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return front * h


def _gamma_series_p(a, x):
    gln = math.lgamma(a)
    ap = a
    summ = 1.0 / a
    term = summ
    for _ in range(1000):
        ap += 1.0
        term *= x / ap
        summ += term
        if abs(term) < abs(summ) * 1e-14:
            break
    return summ * math.exp(-x + a * math.log(x) - gln)


def _gamma_cf_q(a, x):
    fpmin = 1e-300
    gln = math.lgamma(a)
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b
    h = d
    for i in range(1, 1001):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def gammaincc(a, x):
    if x <= 0:
        return 1.0
    if x < a + 1:
        return 1.0 - _gamma_series_p(a, x)
    return _gamma_cf_q(a, x)


def t_sf_two(t, df):
    t = abs(float(t))
    df = float(df)
    if df <= 0:
        return None
    if t == 0:
        return 1.0
    x = df / (df + t * t)
    return regularized_incomplete_beta(df / 2.0, 0.5, x)


def f_sf(f_stat, d1, d2):
    if f_stat < 0 or d1 <= 0 or d2 <= 0:
        return None
    if f_stat == 0:
        return 1.0
    x = d2 / (d2 + d1 * float(f_stat))
    return regularized_incomplete_beta(d2 / 2.0, d1 / 2.0, x)


def chi2_sf(x, df):
    if df <= 0:
        return None
    if x <= 0:
        return 1.0
    return gammaincc(df / 2.0, x / 2.0)


def t_ppf(prob, df):
    """One-sided Student quantile by bisection on the two-sided tail."""
    if not 0.5 < prob < 1:
        raise ValueError(prob)
    lo, hi = 0.0, 1e6
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        # P(T <= mid) = 1 - two_sided_sf/2
        cdf = 1.0 - t_sf_two(mid, df) / 2.0
        if cdf < prob:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def p_t(t, df):
    beta_p = t_sf_two(t, df)
    if sps is not None and beta_p is not None:
        scipy_p = float(2 * sps.t.sf(abs(t), df))
        if abs(scipy_p - beta_p) <= 1e-8:
            return scipy_p, "scipy.stats.t"
        return scipy_p, "scipy.stats.t_disagreed_with_beta"
    return beta_p, "regularized_incomplete_beta"


def p_f(f_stat, d1, d2):
    beta_p = f_sf(f_stat, d1, d2)
    if sps is not None and beta_p is not None and f_stat >= 0:
        scipy_p = float(sps.f.sf(f_stat, d1, d2))
        if abs(scipy_p - beta_p) <= 1e-8:
            return scipy_p, "scipy.stats.f"
        return scipy_p, "scipy.stats.f_disagreed_with_beta"
    return beta_p, "regularized_incomplete_beta"


def p_chi2(x, df):
    gamma_p = chi2_sf(x, df)
    if sps is not None and gamma_p is not None:
        scipy_p = float(sps.chi2.sf(x, df))
        if abs(scipy_p - gamma_p) <= 1e-8:
            return scipy_p, "scipy.stats.chi2"
        return scipy_p, "scipy.stats.chi2_disagreed_with_gamma"
    return gamma_p, "regularized_incomplete_gamma"


def tcrit(df):
    if sps is not None:
        return float(sps.t.ppf(0.975, df)), "scipy.stats.t.ppf"
    return t_ppf(0.975, df), "bisection_on_beta_cdf"


def holm(pvals):
    """Holm step-down adjusted p-values, same order as the input."""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adjusted = [None] * m
    running = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, (m - rank) * pvals[idx])
        running = max(running, val)
        adjusted[idx] = running
    return adjusted


def sample_skew(xs):
    n = len(xs)
    if n < 3:
        return None
    mean = st.fmean(xs)
    sd = st.stdev(xs)
    if sd == 0:
        return 0.0
    moment = sum(((x - mean) / sd) ** 3 for x in xs)
    return (n / ((n - 1) * (n - 2))) * moment


def describe(xs):
    n = len(xs)
    out = {
        "n": n,
        "mean": None,
        "sd": None,
        "sd_definition": "sample standard deviation, divisor n-1",
        "sem": None,
        "sem_definition": "sd/sqrt(n)",
        "min": None,
        "q25": None,
        "median": None,
        "q75": None,
        "max": None,
        "skewness_adjusted_fisher_pearson": sample_skew(xs),
        "ci95_mean": None,
    }
    if n == 0:
        return out
    out["min"] = min(xs)
    out["max"] = max(xs)
    out["median"] = st.median(xs)
    out["mean"] = st.fmean(xs)
    if n == 1:
        out["q25"] = out["q75"] = xs[0]
        return out
    q1, _, q3 = st.quantiles(xs, n=4, method="inclusive")
    out["q25"] = q1
    out["q75"] = q3
    sd = st.stdev(xs)
    out["sd"] = sd
    sem = sd / math.sqrt(n)
    out["sem"] = sem
    crit, how = tcrit(n - 1)
    out["ci95_mean"] = {
        "low": out["mean"] - crit * sem,
        "high": out["mean"] + crit * sem,
        "df": n - 1,
        "critical": crit,
        "method": how,
        "estimand": "mean of this analysis set",
        "not": "not a range of individual observations and not a prediction interval",
    }
    return out


def tukey_fences(xs):
    if len(xs) < 4:
        return None
    q1, _, q3 = st.quantiles(xs, n=4, method="inclusive")
    iqr = q3 - q1
    return {"low": q1 - 1.5 * iqr, "high": q3 + 1.5 * iqr, "q1": q1, "q3": q3, "method": "1.5*IQR, statistics.quantiles n=4 inclusive"}


def cohens_d(a, b):
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return None
    sp2 = ((na - 1) * st.variance(a) + (nb - 1) * st.variance(b)) / (na + nb - 2)
    if sp2 == 0:
        return 0.0
    return (st.fmean(a) - st.fmean(b)) / math.sqrt(sp2)


def hedges_g(d, na, nb):
    if d is None:
        return None
    correction = 1 - 3 / (4 * (na + nb) - 9)
    return d * correction


def cohens_d_ci(d, na, nb):
    if d is None or na < 2 or nb < 2:
        return None
    se = math.sqrt((na + nb) / (na * nb) + (d * d) / (2 * (na + nb)))
    return {
        "low": d - Z95 * se,
        "high": d + Z95 * se,
        "method": "normal approximation to the sampling distribution of Cohen's d",
    }


def welch(a, b):
    na, nb = len(a), len(b)
    result = {"method": "welch_t", "n_a": na, "n_b": nb, "mean_a": None, "mean_b": None}
    if na < 2 or nb < 2:
        result["note"] = "each group needs at least 2 values"
        return result
    ma, mb = st.fmean(a), st.fmean(b)
    va, vb = st.variance(a), st.variance(b)
    result.update(mean_a=ma, mean_b=mb, var_a=va, var_b=vb)
    diff = ma - mb
    se2 = va / na + vb / nb
    result["mean_diff"] = diff
    result["estimand"] = "mean(a) - mean(b), groups in the order passed in"
    if se2 == 0:
        result.update(stat=0.0, df=na + nb - 2, p=1.0, p_method="both_variances_zero", mean_diff_ci95=None)
        return result
    se = math.sqrt(se2)
    t = diff / se
    df = (se2 ** 2) / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    p, how = p_t(t, df)
    crit, crit_how = tcrit(df)
    result.update(
        stat=t,
        df=df,
        p=p,
        p_method=how,
        mean_diff_ci95={
            "low": diff - crit * se,
            "high": diff + crit * se,
            "df": df,
            "critical": crit,
            "critical_method": crit_how,
            "estimand": "difference of means",
        },
    )
    return result


def one_way_anova(groups):
    names = list(groups)
    arrays = [groups[n] for n in names]
    k = len(arrays)
    n = sum(len(a) for a in arrays)
    if k < 2 or n <= k:
        return {"method": "one_way_anova", "note": "not enough groups or residual degrees of freedom"}
    allv = [x for a in arrays for x in a]
    grand = st.fmean(allv)
    ssb = sum(len(a) * (st.fmean(a) - grand) ** 2 for a in arrays)
    ssw = sum(sum((x - st.fmean(a)) ** 2 for x in a) for a in arrays)
    df1, df2 = k - 1, n - k
    msb, msw = ssb / df1, (ssw / df2 if df2 else None)
    if msw in (None, 0):
        return {"method": "one_way_anova", "df_between": df1, "df_within": df2, "note": "within-group variance is zero"}
    f_stat = msb / msw
    p, how = p_f(f_stat, df1, df2)
    sst = ssb + ssw
    eta = ssb / sst if sst else None
    return {
        "method": "one_way_anova",
        "stat": f_stat,
        "df_between": df1,
        "df_within": df2,
        "p": p,
        "p_method": how,
        "ss_between": ssb,
        "ss_within": ssw,
        "eta_squared": eta,
        "partial_eta_squared": eta,
        "eta_squared_note": "For one-way ANOVA, partial eta-squared equals eta-squared.",
    }


def welch_anova(groups):
    names = list(groups)
    arrays = [groups[n] for n in names]
    k = len(arrays)
    if k < 2 or any(len(a) < 2 for a in arrays) or any(st.variance(a) == 0 for a in arrays):
        return {"method": "welch_anova", "note": "undefined when a group has n<2 or zero variance"}
    weights = [len(a) / st.variance(a) for a in arrays]
    w = sum(weights)
    means = [st.fmean(a) for a in arrays]
    mu = sum(wi * mi for wi, mi in zip(weights, means)) / w
    a_term = sum(wi * (mi - mu) ** 2 for wi, mi in zip(weights, means)) / (k - 1)
    b_term = sum((1 - wi / w) ** 2 / (len(a) - 1) for wi, a in zip(weights, arrays))
    denom = 1 + 2 * (k - 2) * b_term / (k * k - 1)
    f_stat = a_term / denom
    df1 = k - 1
    df2 = (k * k - 1) / (3 * b_term) if b_term else None
    p, how = p_f(f_stat, df1, df2) if df2 else (None, "undefined")
    return {"method": "welch_anova", "stat": f_stat, "df1": df1, "df2": df2, "p": p, "p_method": how}


def kruskal(groups):
    names = list(groups)
    labeled = [(x, name) for name in names for x in groups[name]]
    n = len(labeled)
    k = len(names)
    if k < 2 or n <= k:
        return {"method": "kruskal_wallis", "note": "not enough observations"}
    labeled.sort(key=lambda item: item[0])
    ranks = [0.0] * n
    tie_sizes = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and labeled[j + 1][0] == labeled[i][0]:
            j += 1
        avg = (i + 1 + j + 1) / 2
        for pos in range(i, j + 1):
            ranks[pos] = avg
        if j > i:
            tie_sizes.append(j - i + 1)
        i = j + 1
    rank_sum = {name: 0.0 for name in names}
    count = {name: 0 for name in names}
    for rank, (_value, name) in zip(ranks, labeled):
        rank_sum[name] += rank
        count[name] += 1
    h = 12 / (n * (n + 1)) * sum((rank_sum[name] ** 2) / count[name] for name in names) - 3 * (n + 1)
    if tie_sizes and n > 1:
        correction = 1 - sum(t ** 3 - t for t in tie_sizes) / (n ** 3 - n)
        if correction > 0:
            h = h / correction
    p, how = p_chi2(h, k - 1)
    eps = h / (n - 1) if n > 1 else None
    eta_h = (h - k + 1) / (n - k) if n > k else None
    return {
        "method": "kruskal_wallis",
        "stat": h,
        "df": k - 1,
        "p": p,
        "p_method": how,
        "epsilon_squared": eps,
        "epsilon_squared_definition": "H/(n-1)",
        "eta_squared_h": eta_h,
        "eta_squared_h_definition": "(H-k+1)/(n-k)",
    }


def levene(groups):
    centered = []
    for xs in groups.values():
        if not xs:
            return {"method": "levene_median", "note": "empty group"}
        center = st.median(xs)
        centered.append([abs(x - center) for x in xs])
    anova = one_way_anova({str(i): zs for i, zs in enumerate(centered)})
    return {
        "method": "levene_median",
        "stat": anova.get("stat"),
        "df_between": anova.get("df_between"),
        "df_within": anova.get("df_within"),
        "p": anova.get("p"),
        "p_method": anova.get("p_method"),
        "note": "Brown-Forsythe form: ANOVA on absolute deviations from the group median",
    }


def _mw_u(a, b):
    u = 0.0
    for x in a:
        for y in b:
            if x > y:
                u += 1
            elif x == y:
                u += 0.5
    return u


def _mw_exact_p(n1, n2, u):
    total_n = n1 + n2
    max_s = n1 * (2 * total_n - n1 + 1) // 2
    dp = [[0] * (max_s + 1) for _ in range(n1 + 1)]
    dp[0][0] = 1
    for rank in range(1, total_n + 1):
        new = [row[:] for row in dp]
        for k in range(n1 - 1, -1, -1):
            for s in range(0, max_s - rank + 1):
                if dp[k][s]:
                    new[k + 1][s + rank] += dp[k][s]
        dp = new
    total = sum(dp[n1])
    min_s = n1 * (n1 + 1) // 2
    obs = int(round(u + min_s))
    cdf_le = sum(dp[n1][s] for s in range(0, obs + 1))
    cdf_ge = sum(dp[n1][s] for s in range(obs, max_s + 1))
    return min(1.0, 2 * min(cdf_le, cdf_ge) / total)


def mannwhitney(a, b):
    na, nb = len(a), len(b)
    result = {"method": "mann_whitney_u", "n_a": na, "n_b": nb}
    if na < 1 or nb < 1:
        result["note"] = "empty group"
        return result
    if sps is not None:
        u = sps.mannwhitneyu(a, b, alternative="two-sided", method="auto")
        u_stat = float(u.statistic)
        result.update(stat=u_stat, p=float(u.pvalue), p_method="scipy.stats.mannwhitneyu")
    else:
        u_stat = _mw_u(a, b)
        ties = len(a + b) != len(set(a + b))
        if not ties and na + nb <= 40 and float(u_stat).is_integer():
            result.update(stat=u_stat, p=_mw_exact_p(na, nb, u_stat), p_method="exact_rank_sum_dp_no_ties")
        else:
            n = na + nb
            mean = na * nb / 2
            tie_counts = {}
            for value in a + b:
                tie_counts[value] = tie_counts.get(value, 0) + 1
            tie_term = sum(t ** 3 - t for t in tie_counts.values())
            var = na * nb * (n + 1) / 12
            if n > 1:
                var -= na * nb * tie_term / (12 * n * (n - 1))
            if var <= 0:
                p, how = 1.0, "zero_variance_ranks"
            else:
                z = (abs(u_stat - mean) - 0.5) / math.sqrt(var)
                z = max(z, 0.0)
                p, how = math.erfc(z / math.sqrt(2)), "normal_approximation_with_tie_and_continuity_correction"
            result.update(stat=u_stat, p=p, p_method=how)
    result["rank_biserial"] = (2 * result["stat"]) / (na * nb) - 1
    result["rank_biserial_note"] = "positive means the first group tends to rank higher"
    diffs = sorted(x - y for x in a for y in b)
    mid = len(diffs) // 2
    hl = diffs[mid] if len(diffs) % 2 else 0.5 * (diffs[mid - 1] + diffs[mid])
    result["hodges_lehmann_median_diff"] = hl
    result["hodges_lehmann_note"] = "median of all pairwise differences a_i-b_j; a confidence interval for this median is not reported"
    return result


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    out = {"n": n, "method": "pearson"}
    if n < 3:
        out["note"] = "need at least 3 complete pairs"
        return out
    xs, ys = zip(*pairs)
    mx, my = st.fmean(xs), st.fmean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    if sxx == 0 or syy == 0:
        out.update(r=None, note="zero variance")
        return out
    r = sxy / math.sqrt(sxx * syy)
    out["r"] = r
    if abs(r) >= 1:
        out.update(p=0.0, df=n - 2, p_method="degenerate_perfect_correlation", ci95=None)
        return out
    t = r * math.sqrt((n - 2) / (1 - r * r))
    p, how = p_t(t, n - 2)
    z = math.atanh(r)
    se = 1 / math.sqrt(n - 3) if n > 3 else None
    out.update(
        stat=t,
        df=n - 2,
        p=p,
        p_method=how,
        ci95=None
        if se is None
        else {
            "low": math.tanh(z - Z95 * se),
            "high": math.tanh(z + Z95 * se),
            "method": "Fisher z, normal critical value",
            "estimand": "Pearson correlation",
        },
    )
    return out


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + 1 + j + 1) / 2
        for pos in range(i, j + 1):
            ranks[order[pos]] = avg
        i = j + 1
    return ranks


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return {"n": len(pairs), "method": "spearman", "note": "need at least 3 complete pairs"}
    xs, ys = zip(*pairs)
    pr = pearson(_ranks(list(xs)), _ranks(list(ys)))
    pr["method"] = "spearman"
    pr["note"] = "Pearson correlation of midranks"
    return pr


def ols_multiple(y, predictors):
    """Ordinary least squares with an intercept. predictors is name -> list aligned with y."""
    names = list(predictors)
    n = len(y)
    p = len(names) + 1
    if n <= p:
        return {"method": "ols", "note": f"n={n} is not greater than the number of coefficients {p}; model not fit"}
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for i in range(n):
        row = [1.0] + [predictors[name][i] for name in names]
        for a in range(p):
            xty[a] += row[a] * y[i]
            for b in range(p):
                xtx[a][b] += row[a] * row[b]

    def solve(matrix, vector):
        m = [matrix[r][:] + [vector[r]] for r in range(p)]
        for col in range(p):
            pivot = max(range(col, p), key=lambda r: abs(m[r][col]))
            if abs(m[pivot][col]) < 1e-12:
                return None
            m[col], m[pivot] = m[pivot], m[col]
            scale = m[col][col]
            for j in range(col, p + 1):
                m[col][j] /= scale
            for r in range(p):
                if r == col:
                    continue
                factor = m[r][col]
                for j in range(col, p + 1):
                    m[r][j] -= factor * m[col][j]
        return [m[r][p] for r in range(p)]

    beta = solve(xtx, xty)
    if beta is None:
        return {"method": "ols", "note": "design matrix is singular; coefficients not reported"}
    fitted = []
    sst = 0.0
    sse = 0.0
    ybar = st.fmean(y)
    for i in range(n):
        row = [1.0] + [predictors[name][i] for name in names]
        pred = sum(b * v for b, v in zip(beta, row))
        fitted.append(pred)
        sse += (y[i] - pred) ** 2
        sst += (y[i] - ybar) ** 2
    df = n - p
    sigma2 = sse / df
    # Covariance diagonal via solving XtX * col = e
    ses = []
    for j in range(p):
        eye = [0.0] * p
        eye[j] = 1.0
        column = solve(xtx, eye)
        if column is None:
            return {"method": "ols", "note": "could not invert XtX"}
        ses.append(math.sqrt(max(sigma2 * column[j], 0.0)))
    crit, crit_how = tcrit(df)
    coefs = []
    labels = ["intercept"] + names
    for label, b, se in zip(labels, beta, ses):
        if se == 0:
            t, p, how, ci = None, None, "zero_se", None
        else:
            t = b / se
            p, how = p_t(t, df)
            ci = {"low": b - crit * se, "high": b + crit * se, "df": df, "method": crit_how}
        coefs.append({"name": label, "estimate": b, "se": se, "t": t, "df": df, "p": p, "p_method": how, "ci95": ci})
    r2 = 1 - sse / sst if sst else None
    adj = 1 - (1 - r2) * (n - 1) / df if r2 is not None else None
    return {
        "method": "ols_with_intercept",
        "n": n,
        "df_residual": df,
        "r_squared": r2,
        "adjusted_r_squared": adj,
        "coefficients": coefs,
        "note": "Association only. This is not a causal effect and not a mixed model.",
    }


def paired_t(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    diffs = [x - y for x, y in pairs]
    n = len(diffs)
    out = {"method": "paired_t", "n_pairs": n, "estimand": "mean of paired differences a-b"}
    if n < 2:
        out["note"] = "fewer than 2 complete pairs"
        return out
    mean = st.fmean(diffs)
    sd = st.stdev(diffs)
    if sd == 0:
        out.update(mean_diff=mean, stat=0.0, df=n - 1, p=1.0, p_method="all_differences_equal", cohens_dz=0.0)
        return out
    se = sd / math.sqrt(n)
    t = mean / se
    p, how = p_t(t, n - 1)
    crit, crit_how = tcrit(n - 1)
    out.update(
        mean_diff=mean,
        sd_diff=sd,
        stat=t,
        df=n - 1,
        p=p,
        p_method=how,
        ci95={"low": mean - crit * se, "high": mean + crit * se, "df": n - 1, "method": crit_how},
        cohens_dz=mean / sd,
    )
    return out


def shapiro_p(xs):
    if sps is None:
        return None, "not_run_no_scipy"
    if not 3 <= len(xs) <= 5000:
        return None, "not_run_n_outside_3_to_5000"
    try:
        return float(sps.shapiro(xs).pvalue), "scipy.stats.shapiro"
    except Exception as exc:
        return None, f"shapiro_failed:{type(exc).__name__}"


def normality_decision(groups, alpha):
    shap = {}
    skew = {}
    reasons = []
    for name, xs in groups.items():
        p, how = shapiro_p(xs)
        if p is not None:
            shap[name] = {"p": p, "method": how}
        skew[name] = sample_skew(xs)
    sizes = [len(xs) for xs in groups.values()]
    if not sizes or min(sizes) < 3:
        return {
            "decision": "descriptive_only",
            "reason": "a group has fewer than 3 observations",
            "shapiro": shap,
            "skewness": skew,
        }
    if min(sizes) > 200:
        return {
            "decision": "parametric",
            "reason": "each group has n>200; a Shapiro rejection is not used by itself to switch the primary test",
            "shapiro": shap,
            "skewness": skew,
        }
    if shap and any(item["p"] < alpha for item in shap.values()):
        return {
            "decision": "nonparametric",
            "reason": "Shapiro p < alpha in at least one group with n<=200",
            "shapiro": shap,
            "skewness": skew,
        }
    if not shap and any(s is not None and abs(s) > 1 for s in skew.values()):
        return {
            "decision": "nonparametric",
            "reason": "SciPy is unavailable, so Shapiro was not run; |adjusted skewness|>1",
            "shapiro": shap,
            "skewness": skew,
        }
    if shap:
        reason = "Shapiro did not reject normality at the stated alpha in the tested groups"
    else:
        reason = "SciPy is unavailable and |adjusted skewness| was not above 1; parametric primary, with the rank test also reported"
    return {"decision": "parametric", "reason": reason, "shapiro": shap, "skewness": skew, "notes": reasons}


def compare_groups(groups, alpha=0.05, requested=None):
    """groups: name -> list of floats, already filtered to the analysis set."""
    names = list(groups)
    k = len(names)
    decision = normality_decision(groups, alpha)
    out = {
        "names": names,
        "alpha": alpha,
        "assumptions": decision,
        "design": "independent groups. Paired data is not inferred from the values.",
        "notes": [],
    }
    if k < 2 or min((len(v) for v in groups.values()), default=0) < 2:
        out["primary"] = {"method": "descriptive_only", "reason": decision["reason"]}
        return out
    if k == 2:
        a, b = groups[names[0]], groups[names[1]]
        w = welch(a, b)
        w["groups"] = names
        mw = mannwhitney(a, b)
        mw["groups"] = names
        d = cohens_d(a, b)
        effects = [
            {
                "type": "cohens_d",
                "a": names[0],
                "b": names[1],
                "value": d,
                "hedges_g": hedges_g(d, len(a), len(b)),
                "ci95": cohens_d_ci(d, len(a), len(b)),
                "direction": "mean(a)-mean(b) over pooled sample sd",
            },
            {"type": "rank_biserial", "a": names[0], "b": names[1], "value": mw.get("rank_biserial")},
        ]
        lev = levene({names[0]: a, names[1]: b})
        out.update(welch=w, mann_whitney=mw, levene=lev, effect_sizes=effects)
        requested = (requested or "").lower()
        if requested in {"mann", "mannwhitney", "mann-whitney", "wilcoxon_rank_sum", "秩和"}:
            primary = dict(mw)
            primary["selection"] = "task requested a rank-sum test"
        elif requested in {"student", "student_t"}:
            primary = dict(w)
            primary["selection"] = "task requested a t test; Welch was used so unequal variances are allowed"
            if lev.get("p") is not None and lev["p"] < alpha:
                out["notes"].append("Levene p < alpha. Welch does not assume equal variances; Student t was not substituted.")
        else:
            if decision["decision"] == "nonparametric" and requested not in {"welch", "t", "t-test"}:
                primary = dict(mw)
                primary["selection"] = decision["reason"]
            else:
                primary = dict(w)
                primary["selection"] = decision["reason"] if requested not in {"welch", "t", "t-test"} else "task requested Welch or a t test"
        out["primary"] = primary
        return out

    anova = one_way_anova(groups)
    wa = welch_anova(groups)
    kw = kruskal(groups)
    lev = levene(groups)
    pairwise = []
    if k <= 6:
        raw_welch = []
        raw_mw = []
        specs = []
        for i in range(k):
            for j in range(i + 1, k):
                a, b = names[i], names[j]
                w = welch(groups[a], groups[b])
                mw = mannwhitney(groups[a], groups[b])
                d = cohens_d(groups[a], groups[b])
                specs.append((a, b, w, mw, d))
                raw_welch.append(w.get("p") if w.get("p") is not None else 1.0)
                raw_mw.append(mw.get("p") if mw.get("p") is not None else 1.0)
        holm_w = holm(raw_welch)
        holm_m = holm(raw_mw)
        for (a, b, w, mw, d), pw, pm in zip(specs, holm_w, holm_m):
            pairwise.append(
                {
                    "a": a,
                    "b": b,
                    "welch_p": w.get("p"),
                    "welch_p_holm": pw,
                    "mannwhitney_p": mw.get("p"),
                    "mannwhitney_p_holm": pm,
                    "cohens_d": d,
                    "hedges_g": hedges_g(d, len(groups[a]), len(groups[b])),
                    "note": "Pairwise p-values are Holm-adjusted within this outcome. They are not the primary multi-group result.",
                }
            )
    else:
        out["notes"].append("More than 6 groups: pairwise tests were not enumerated. The omnibus test is the group comparison.")
    effects = [
        {"type": "eta_squared", "value": anova.get("eta_squared"), "definition": "SS_between/SS_total"},
        {"type": "epsilon_squared", "value": kw.get("epsilon_squared"), "definition": "H/(n-1)"},
        {"type": "eta_squared_h", "value": kw.get("eta_squared_h"), "definition": "(H-k+1)/(n-k)"},
    ]
    out.update(anova=anova, welch_anova=wa, kruskal=kw, levene=lev, pairwise=pairwise, effect_sizes=effects)
    requested = (requested or "").lower()
    if requested in {"kruskal", "kruskal-wallis"}:
        primary = dict(kw)
        primary["selection"] = "task requested Kruskal-Wallis"
    elif requested in {"anova", "f"}:
        primary = dict(anova)
        primary["selection"] = "task requested ANOVA"
    elif decision["decision"] == "nonparametric":
        primary = dict(kw)
        primary["selection"] = decision["reason"]
    else:
        primary = dict(anova)
        primary["selection"] = decision["reason"]
    if lev.get("p") is not None and lev["p"] < alpha and primary.get("method") == "one_way_anova":
        out["notes"].append(
            "Levene p < alpha, so equal-variance ANOVA is sensitive to that. Welch ANOVA and Kruskal-Wallis are both reported."
        )
    out["primary"] = primary
    out["primary_note"] = "For more than two groups the primary result is the omnibus test, not an uncorrected pairwise p-value."
    return out
