#fair.py
import warnings
from typing import Dict, List, Optional, Union

import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors


# ====================== 辅助函数 ======================
def kl_divergence(p: np.ndarray, q: np.ndarray, eps: float = 1e-10) -> float:
    p = np.clip(p, eps, 1.0)
    q = np.clip(q, eps, 1.0)
    return float(np.sum(p * np.log(p / q)))


def js_divergence(p: np.ndarray, q: np.ndarray) -> float:
    m = 0.5 * (p + q)
    return 0.5 * kl_divergence(p, m) + 0.5 * kl_divergence(q, m)


def _round_feature(v, nd: int = 4):
    """特征值展示用：数值转 float 并保留 nd 位小数，缺失/非数值保持 None"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return round(f, nd)


_BIN_MAX_NUNIQUE = 10 


def _bin_subgroup_col(series, n_bins: int = 5) -> pd.Series:
    """对数值子组列做自动等频分箱。
    连续/高基数的数值列若直接按原始值分组，每组样本极少、往往只含单一标签，
    CDDL 会因大量子组被跳过而失去意义。这里将此类列按排序分位等频切成
    n_bins 段
    """
    num = pd.to_numeric(series, errors="coerce")
    if num.nunique() <= _BIN_MAX_NUNIQUE:
        return series.astype(str)
    n_bins = max(2, min(int(n_bins), num.nunique()))
    try:
        return pd.qcut(num, n_bins, duplicates="drop").astype(str)
    except (ValueError, TypeError):
        return series.astype(str)

def _privileged_mask(sensitive_series: pd.Series, privileged_group) -> pd.Series:
    """
    按配置判定特权群体成员（布尔掩码），支持三种形式：
    - 标量：series == value（如 "M"、40）
    - 值列表：series.isin(values)（多取值并集）
    - 阈值规则：{"op": ">=", "value": 40}，op ∈ {>=, >, <=, <, ==, !=}
      （用于连续值敏感属性如 age 划分特权/非特权群体）
    """
    if isinstance(privileged_group, dict):
        op = privileged_group.get("op")
        value = privileged_group.get("value")
        if op not in (">=", ">", "<=", "<", "==", "!="):
            raise ValueError(f"不支持的阈值规则 op：{op!r}，可选 {('>=', '>', '<=', '<', '==', '!=')}")
        if not pd.api.types.is_numeric_dtype(sensitive_series):
            raise ValueError(
                f"阈值规则({op} {value})仅适用于数值型敏感列，当前列类型：{sensitive_series.dtype}"
            )
        if op == ">=":
            return sensitive_series >= value
        if op == ">":
            return sensitive_series > value
        if op == "<=":
            return sensitive_series <= value
        if op == "<":
            return sensitive_series < value
        if op == "==":
            return sensitive_series == value
        return sensitive_series != value
    if isinstance(privileged_group, (list, tuple, set)):
        return sensitive_series.isin(privileged_group)
    return sensitive_series == privileged_group


class DataFairnessEvaluator:
    """
    四个评测指标：
    - CI（类别不均衡）：(n_privileged − n_unprivileged) / n_total
    - JS_divergence：特权组与非特权组标签分布的 JS 散度
    - CDDL：条件性标签分布差异（子组由 subgroup_cols 划分）
    - Consistency：KNN 近邻标签一致性
    """

    def __init__(
        self,
        k_neighbor: int = 5,                # Consistency 的邻居数（evaluate 未显式传 k 时使用）
        consistency_sample_frac: float = 1.0,  # Consistency 子采样比例，1.0 表示全量
        random_state: int = 42
    ):
        self.k = k_neighbor
        if not isinstance(consistency_sample_frac, (int, float)) or isinstance(consistency_sample_frac, bool):
            raise ValueError(f"consistency_sample_frac 必须为数值，当前：{consistency_sample_frac!r}")
        if consistency_sample_frac <= 0:
            raise ValueError(f"consistency_sample_frac 必须 > 0，当前：{consistency_sample_frac!r}")
        self.sample_frac = min(1.0, float(consistency_sample_frac))
        self.random_state = random_state

    def _validate_inputs(self, df, sensitive_col, privileged_group, label_col, feature_cols):
        if sensitive_col not in df.columns:
            raise ValueError(f"敏感列 '{sensitive_col}' 不存在")
        if label_col not in df.columns:
            raise ValueError(f"标签列 '{label_col}' 不存在")
        if sensitive_col == label_col:
            # 自比自会让 CI 恒为 ±1、JS 恒为 ln2，指标看着正常其实全是必然值
            raise ValueError(
                f"敏感列 '{sensitive_col}' 不能同时用作标签列"
                "（敏感属性是分组依据，标签是被比较的结果，两者相同时所有指标都失去意义）"
            )
        if not feature_cols:
            # None 会裸抛 TypeError，[] 会把 0 列矩阵喂给 sklearn，都提前拦下
            raise ValueError("feature_cols 不能为空：Consistency 需要至少一个数值特征列")
        for col in feature_cols:
            if col not in df.columns:
                raise ValueError(f"特征列 '{col}' 不存在")
            if not pd.api.types.is_numeric_dtype(df[col]):
                raise ValueError(f"特征列 '{col}' 必须为数值类型")
            if df[col].isna().all():
                raise ValueError(f"特征列 '{col}' 全为缺失值，请先填充或剔除该列")
        self._validate_privileged_group(df[sensitive_col], privileged_group)

        label_vals = df[label_col]
        if not pd.api.types.is_numeric_dtype(label_vals):
            raise ValueError(f"标签列 '{label_col}' 必须为数值类型（0/1 二分类）")
        if label_vals.isna().any():
            raise ValueError(f"标签列 '{label_col}' 含缺失值，请先填充")
        unique_vals = set(pd.unique(label_vals))
        if not unique_vals.issubset({0, 1}):
            raise ValueError(
                f"标签列 '{label_col}' 必须仅包含 0/1 二分类值，当前取值：{sorted(unique_vals)}"
            )
        if len(unique_vals) < 2:
            raise ValueError(
                f"标签列 '{label_col}' 必须同时包含 0 和 1 两类（当前仅含 {sorted(unique_vals)}），"
                "单类标签无法评测公平性"
            )

    def _validate_privileged_group(self, sensitive_series, privileged_group):
        """
        校验 privileged_group:
        - 标量：须出现在敏感列取值中
        - 值列表：全部取值须出现在敏感列中
        - 阈值规则 dict{"op","value"}：敏感列须为数值类型
        """
        if isinstance(privileged_group, dict):
            if "op" not in privileged_group or "value" not in privileged_group:
                raise ValueError(f"阈值规则必须包含 op 与 value，当前：{privileged_group}")
            if privileged_group.get("op") not in (">=", ">", "<=", "<", "==", "!="):
                raise ValueError(
                    f"不支持的阈值规则 op：{privileged_group.get('op')!r}，"
                    f"可选 {('>=', '>', '<=', '<', '==', '!=')}"
                )
            if not pd.api.types.is_numeric_dtype(sensitive_series):
                raise ValueError(
                    f"阈值规则 {privileged_group} 仅适用于数值型敏感列，当前列类型：{sensitive_series.dtype}"
                )
            value = privileged_group.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
                raise ValueError(
                    f"阈值规则的 value 必须为数值，当前：{value!r}（{type(value).__name__}）"
                )
        elif isinstance(privileged_group, (list, tuple, set)):
            unique_vals = set(sensitive_series.dropna().unique())
            missing = [v for v in privileged_group if v not in unique_vals]
            if missing:
                raise ValueError(f"特权值 {missing} 不在敏感列中")
        else:
            if privileged_group not in sensitive_series.unique():
                raise ValueError(f"特权值 '{privileged_group}' 不在敏感列中")

    # ---------- CI----------
    def calc_ci(self, df, sensitive_col, privileged_group):
        """
        CI = (n_A - n_D) / n_total
        其中 n_A 为特权组样本数，n_D 为非特权组样本数。
        """
        n_total = len(df)
        if n_total == 0:
            return np.nan
        n_priv = _privileged_mask(df[sensitive_col], privileged_group).sum()
        n_unpriv = n_total - n_priv
        return float((n_priv - n_unpriv) / n_total)

    # ----------JS ----------
    def calc_js_label_dist(self, df, sensitive_col, privileged_group, label_col):
        mask_priv = _privileged_mask(df[sensitive_col], privileged_group)
        df_priv = df[mask_priv]
        df_unpriv = df[~mask_priv]
        if len(df_priv) == 0 or len(df_unpriv) == 0:
            return np.nan
        labels = df[label_col].fillna("__MISSING__").astype(str)
        all_labels = sorted(set(labels))
        p_priv = df_priv[label_col].fillna("__MISSING__").astype(str).value_counts().reindex(all_labels, fill_value=0).values
        p_unpriv = df_unpriv[label_col].fillna("__MISSING__").astype(str).value_counts().reindex(all_labels, fill_value=0).values
        p_priv = p_priv / p_priv.sum()
        p_unpriv = p_unpriv / p_unpriv.sum()
        return js_divergence(p_priv, p_unpriv)

    # ---------- CDDL ----------
    def calc_cddl(
        self,
        df,
        sensitive_col,
        privileged_group,
        label_col,
        subgroup_cols: Optional[List[str]] = None,
        subgroup_n_bins: int = 5,
    ):
        """
        CDDL（Conditional Demographic Disparity in Labels）：
        - 把样本按 subgroup_cols（非敏感分组属性，如部门、年龄段）划分子组
        - 每个子组内计算 DD_i = D_i - A_i：
            D_i = P(S=privileged | Y=0, 子组i)，即标签为 0 的样本中特权群体占比
            A_i = P(S=privileged | Y=1, 子组i)，即标签为 1 的样本中特权群体占比
        - 按子组规模加权汇总：CDDL = (1/n) * Σ_i n_i * DD_i
        数值子组列若取值数超过 _BIN_MAX_NUNIQUE（连续/高基数），会自动等频分箱为
        subgroup_n_bins 段（如把连续年龄切成若干年龄段），避免每组样本过少导致
        子组因只有单一标签被跳过而失去意义；低基数列保留原始值。
        若未提供 subgroup_cols，则退化为整体单组，即全局
            DD = P(S=privileged | Y=0) - P(S=privileged | Y=1)
        注意：label_col 应为 0/1 二分类标签。
        """
        total_n = len(df)
        if total_n == 0:
            return np.nan

        if subgroup_cols:
            for c in subgroup_cols:
                if c not in df.columns:
                    raise ValueError(f"分组列 '{c}' 不存在")
                if c == sensitive_col:
                    raise ValueError(
                        f"敏感列 '{c}' 不能同时用作子组划分列（子组应为与敏感属性相对独立的分组属性）"
                    )
                if c == label_col:
                    raise ValueError(f"标签列 '{c}' 不能用作子组划分列")
            sub_df = df.copy()
            for c in subgroup_cols:
                sub_df[c] = _bin_subgroup_col(sub_df[c], n_bins=subgroup_n_bins)
            for c in subgroup_cols:
                sub_df[c] = sub_df[c].fillna("__MISSING__")
            groups = sub_df.groupby(subgroup_cols, dropna=False)
        else:
            groups = [(None, df)]

        cddl_sum = 0.0
        for _, sub in groups:
            ni = len(sub)
            if ni == 0:
                continue
            sub0 = sub[sub[label_col] == 0]
            sub1 = sub[sub[label_col] == 1]
            if len(sub0) == 0 or len(sub1) == 0:
                continue
            D = _privileged_mask(sub0[sensitive_col], privileged_group).sum() / len(sub0)
            A = _privileged_mask(sub1[sensitive_col], privileged_group).sum() / len(sub1)
            cddl_sum += ni * (D - A)
        return float(cddl_sum / total_n)

    # ---------- Consistency ----------
    def calc_consistency(
            self,
            df,
            label_col,
            feature_cols,
            k=5,
            distance_scale_factor=0.8,  # 自适应距离限制的缩放因子，默认 0.8
            min_neighbors=2,
            return_details=False,
            threshold=0.8,
            max_pairs_return=100
    ):
        """
        使用 KNN 计算一致性，距离限制自适应计算：
        distance_limit = median(第k个最近邻距离) * distance_scale_factor
        注意：k 会被限制为不超过 n-1（NearestNeighbors 要求邻居数 <= 样本数）。
        """
        X = df[feature_cols].values
        y = df[label_col].values
        n = len(X)

        if n <= 1:
            cons = 1.0
            if return_details:
                return {
                    "consistency": cons,
                    "inconsistent_pairs_count": 0,
                    "inconsistent_pairs": [],
                    "inconsistent_samples_count": 0,
                    "inconsistent_samples": [],
                    "inconsistent_by_label": {},
                }
            return cons

        y_unique = set(pd.unique(y))
        single_class = len(y_unique) < 2

        k = max(1, min(int(k), n - 1))

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            nn = NearestNeighbors(n_neighbors=k + 1)
            nn.fit(X)
            distances, indices = nn.kneighbors(X)  # (n, k+1)，第一列是自身

        # 取每个样本到第 k 个最近邻的距离
        kth_dist = distances[:, k]
        median_dist = np.median(kth_dist)
        distance_limit = median_dist * distance_scale_factor

        # 构建每个样本的有效邻居（排除自身，且距离 <= distance_limit）
        all_neighbors = []
        for i in range(n):
            neighbor_idxs = indices[i][1:] 
            dists = distances[i][1:]
            filtered = [(idx, d) for idx, d in zip(neighbor_idxs, dists) if d <= distance_limit]
            all_neighbors.append([idx for idx, d in filtered])
        total_diff = 0.0
        inconsistent_samples = [] if return_details else None
        all_pairs = set() if (return_details and not single_class) else None

        for i in range(n):
            neighbor_idxs = all_neighbors[i]
            if len(neighbor_idxs) < min_neighbors:
                neighbor_avg = y[i]
            else:
                neighbor_avg = np.mean(y[neighbor_idxs])

            diff = abs(y[i] - neighbor_avg)
            total_diff += diff

            if return_details:
                if diff > threshold:
                    inconsistent_samples.append(i)
                if all_pairs is not None and neighbor_idxs:
                    yi = y[i]
                    for j in neighbor_idxs:
                        if y[j] != yi:
                            pair = (int(i), int(j)) if i < j else (int(j), int(i))
                            all_pairs.add(pair)

        if single_class:
            inconsistent_samples = []

        cons = 1 - (total_diff / n) if n > 0 else 1.0

        if return_details:
            inconsistent_by_label = {}
            for idx in inconsistent_samples:
                lbl = y[idx]
                lbl_key = int(lbl) if isinstance(lbl, (np.integer, np.floating)) else lbl
                inconsistent_by_label[lbl_key] = inconsistent_by_label.get(lbl_key, 0) + 1

            inconsistent_samples = [int(i) for i in inconsistent_samples]
            sorted_pairs = sorted(all_pairs) if all_pairs is not None else []
            return {
                "consistency": float(cons),
                "inconsistent_samples_count": len(inconsistent_samples),
                "inconsistent_samples": inconsistent_samples,
                "inconsistent_pairs_count": len(all_pairs) if all_pairs is not None else 0,
                "inconsistent_pairs": sorted_pairs[:max_pairs_return],
                "inconsistent_by_label": inconsistent_by_label,
            }
        else:
            return float(cons)

    # ---------- 统一评测入口 ----------
    def evaluate(
        self,
        df: pd.DataFrame,
        sensitive_col: str,
        privileged_group: Union[str, int],
        label_col: str,
        feature_cols: List[str],
        subgroup_cols: Optional[List[str]] = None,
        compute_cddl: bool = True,
        subgroup_n_bins: int = 5,
        k: Optional[int] = None,
        distance_scale_factor: Optional[float] = None,
        threshold: Optional[float] = None,
        return_consistency_details: bool = False,
        max_pairs_return: int = 200,
    ) -> Dict[str, float]:
        """
        返回四个指标：CI, JS_divergence, CDDL, Consistency
        :param subgroup_cols: CDDL 的子组划分列（非敏感分组属性）。
            提供时按子组计算 CDDL；None 且 compute_cddl=True 时退化为整体单组 DD；
            compute_cddl=False 时不计算 CDDL（返回 None）
        :param compute_cddl: 是否计算 CDDL（默认 True）。产品路径上未选择子组划分列时应传 False，
            避免算出一个没有子组含义的全局 CDDL
        :param subgroup_n_bins: 数值子组列的自动等频分箱段数（默认 5，仅对高基数数值列生效）
        :param k: Consistency 的邻居数，None 时用构造参数 k_neighbor
        :param distance_scale_factor: Consistency 的自适应距离缩放因子，None 时用默认 0.8
        :param threshold: Consistency 详情中"不一致"的阈值，None 时用默认 0.8
        :param return_consistency_details: 为 True 时额外返回 Consistency_details（不一致样本对等），
            用于前端向用户展示 Consistency 检测到的标签冲突样本对
        :param max_pairs_return: 不一致样本对返回明细条数上限（详情模式下；默认 200）。
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError(f"df 必须为 pandas DataFrame，当前：{type(df).__name__}")
        if df.empty:
            # 空表无样本可评：四个指标均未定义，返回 NaN 而非抛错/假公平
            empty = {
                "CI": np.nan,
                "JS_divergence": np.nan,
                "CDDL": np.nan,
                "Consistency": np.nan,
            }
            if return_consistency_details:
                empty["Consistency_details"] = {
                    "inconsistent_samples_count": 0,
                    "inconsistent_pairs_count": 0,
                    "inconsistent_pairs": [],
                    "inconsistent_by_label": {},
                    "pair_rows": [],
                }
            return empty

        self._validate_inputs(df, sensitive_col, privileged_group, label_col, feature_cols)

        results = {}
        results["CI"] = round(self.calc_ci(df, sensitive_col, privileged_group), 4)
        results["JS_divergence"] = round(self.calc_js_label_dist(df, sensitive_col, privileged_group, label_col), 4)
        results["CDDL"] = (
            round(self.calc_cddl(
                df, sensitive_col, privileged_group, label_col, subgroup_cols,
                subgroup_n_bins=subgroup_n_bins,
            ), 4)
            if compute_cddl
            else None
        )

        # Consistency：支持按 sample_frac 子采样，默认全量
        cons_df = df
        if self.sample_frac < 1.0:
            n_sample = min(len(df), max(1, int(len(df) * self.sample_frac)))
            if n_sample >= 2:
                cons_df = df.sample(n=n_sample, random_state=self.random_state)
        k_final = self.k if k is None else k
        dsf = 0.8 if distance_scale_factor is None else distance_scale_factor
        thr = 0.8 if threshold is None else threshold
        if not isinstance(dsf, (int, float)) or isinstance(dsf, bool) or dsf <= 0:
            raise ValueError(f"distance_scale_factor 必须为正数，当前：{dsf!r}")
        if not isinstance(k_final, (int, np.integer)) or isinstance(k_final, bool) or int(k_final) < 1:
            raise ValueError(f"k（邻居数）必须为正整数，当前：{k_final!r}")

        if return_consistency_details:
            details = self.calc_consistency(
                cons_df, label_col, feature_cols,
                k=k_final, distance_scale_factor=dsf, threshold=thr,
                return_details=True,
                max_pairs_return=max_pairs_return,
            )
            results["Consistency"] = round(details["consistency"], 4)
            pair_rows = [
                {
                    "样本A行号": int(cons_df.index[i]),
                    "样本B行号": int(cons_df.index[j]),
                    "样本A标签": int(cons_df[label_col].iloc[i]),
                    "样本B标签": int(cons_df[label_col].iloc[j]),
                    "样本A特征": {c: _round_feature(cons_df[c].iloc[i]) for c in feature_cols},
                    "样本B特征": {c: _round_feature(cons_df[c].iloc[j]) for c in feature_cols},
                }
                for i, j in details["inconsistent_pairs"]
            ]
            results["Consistency_details"] = {
                "inconsistent_samples_count": details["inconsistent_samples_count"],
                "inconsistent_pairs_count": details["inconsistent_pairs_count"],
                "inconsistent_pairs": details["inconsistent_pairs"],
                "inconsistent_by_label": details["inconsistent_by_label"],
                "pair_rows": pair_rows,
            }
        else:
            cons = self.calc_consistency(
                cons_df, label_col, feature_cols,
                k=k_final, distance_scale_factor=dsf, threshold=thr,
                return_details=False,
            )
            results["Consistency"] = round(cons, 4)
        return results
