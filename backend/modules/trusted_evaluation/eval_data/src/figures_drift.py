import re
import warnings
from typing import Optional, List, Dict, Any, Tuple

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score
import xgboost as xgb
import shap


# ======================PSI======================
def _label_sort_key(label) -> tuple:
    if str(label) == "__MISSING__":
        return (1, 0)
    m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(label))
    if m:
        return (0, float(m.group()))
    return (0, float("-inf"))


def calculate_psi(
    base_series: pd.Series,
    target_series: pd.Series,
    n_bins: int = 10,
    epsilon: float = 1e-6,
    missing_label: str = "__MISSING__"
) -> Dict[str, Any]:
    """
    计算单特征的 PSI（Population Stability Index）

    :param base_series: 基准数据 Series
    :param target_series: 待测数据 Series
    :param n_bins: 期望的分箱数（数值特征有效）
    :param epsilon: 避免 log(0) 的小数
    :param missing_label: 缺失值标记
    :return: 包含 psi, bins, base_ratio, target_ratio, level 的字典
    """
    base = base_series.copy()
    target = target_series.copy()

    is_numeric = pd.api.types.is_numeric_dtype(base)
    if not is_numeric:
        base = base.astype(object).fillna(missing_label).astype(str)
        target = target.astype(object).fillna(missing_label).astype(str)

    # ---- 数值特征分箱 ----
    if is_numeric:
        combined = pd.concat([base, target], ignore_index=True)
        non_missing = combined.dropna()
        n_unique = non_missing.nunique()

        if n_unique == 0:
            # 全为缺失值：退化为单一缺失箱
            all_bins = [missing_label]
            base_counts = pd.Series([float(base.isna().sum())], index=all_bins)
            target_counts = pd.Series([float(target.isna().sum())], index=all_bins)
        elif n_unique <= n_bins:
            # 低基数数值特征：按唯一值分箱，保留每个取值的占比
            all_vals = sorted(pd.unique(non_missing), key=_label_sort_key)
            base_counts = base.value_counts(normalize=False).astype(float).reindex(all_vals, fill_value=0.0)
            target_counts = target.value_counts(normalize=False).astype(float).reindex(all_vals, fill_value=0.0)
            all_bins = all_vals
            if base.isna().any() or target.isna().any():
                base_counts[missing_label] = float(base.isna().sum())
                target_counts[missing_label] = float(target.isna().sum())
                all_bins = all_vals + [missing_label]
        else:
            # 常规数值特征：合并分位数分箱，去重后保证至少 2 个边界
            quantiles = np.linspace(0, 1, n_bins + 1)
            bin_edges = np.quantile(non_missing, quantiles)
            bin_edges = np.unique(bin_edges)
            if len(bin_edges) < 2:
                bin_edges = np.array([non_missing.min() - 1e-10, non_missing.max() + 1e-10])
            base_cut = pd.cut(base, bins=bin_edges, include_lowest=True, duplicates='drop')
            target_cut = pd.cut(target, bins=bin_edges, include_lowest=True, duplicates='drop')

            # 转字符串标签后计数，规避 CategoricalIndex 追加非类别键（__MISSING__）的兼容性问题
            base_labels = base_cut.astype(object).where(base_cut.notna(), missing_label)
            target_labels = target_cut.astype(object).where(target_cut.notna(), missing_label)
            base_counts = pd.Series(base_labels).value_counts(normalize=False).astype(float)
            target_counts = pd.Series(target_labels).value_counts(normalize=False).astype(float)
            all_bins = sorted(set(base_counts.index) | set(target_counts.index), key=_label_sort_key)

        bin_names = [str(b) for b in all_bins]
        base_ratio = base_counts.reindex(all_bins, fill_value=0.0).values / len(base)
        target_ratio = target_counts.reindex(all_bins, fill_value=0.0).values / len(target)

    # ---- 类别特征分箱 ----
    else:
        # 极高基数类别（如自由文本 user_id）会摊平成几十万近零概率箱，PSI≈0 掩盖漂移、
        # 且 value_counts 产生大矩阵。超过 max_cats 个类别时，把稀有长尾归并为 __OTHER__ 桶。
        max_cats = 100
        all_cats = sorted(set(base.unique()) | set(target.unique()), key=_label_sort_key)
        if len(all_cats) > max_cats:
            base_top = base.value_counts().index.tolist()
            target_top = target.value_counts().index.tolist()
            top = set(base_top[:max_cats] + target_top[:max_cats])
            keep = sorted(top, key=_label_sort_key)
            tail = [c for c in all_cats if c not in top]
            def _bucket_counts(s, keep_):
                vc = s.value_counts()
                out = vc.reindex(keep_).fillna(0.0)
                other = float(vc.drop(index=[c for c in keep_ if c in vc.index], errors="ignore").sum())
                out = pd.concat([out, pd.Series([other], index=["__OTHER__"])])
                return out
            all_cats = keep + ["__OTHER__"] if tail else keep
            base_counts = _bucket_counts(base, keep)
            target_counts = _bucket_counts(target, keep)
        else:
            base_counts = base.value_counts(normalize=False).reindex(all_cats, fill_value=0.0)
            target_counts = target.value_counts(normalize=False).reindex(all_cats, fill_value=0.0)
        bin_names = [str(c) for c in all_cats]
        base_ratio = base_counts.values / len(base)
        target_ratio = target_counts.values / len(target)
    base_ratio = np.clip(base_ratio, epsilon, 1.0)
    target_ratio = np.clip(target_ratio, epsilon, 1.0)
    base_ratio = base_ratio / base_ratio.sum()
    target_ratio = target_ratio / target_ratio.sum()

    psi_value = float(np.sum((target_ratio - base_ratio) * np.log(target_ratio / base_ratio)))
    psi_rounded = round(psi_value, 4)

    if psi_rounded < 0.1:
        level = "无显著漂移"
    elif psi_rounded < 0.2:
        level = "轻微漂移"
    else:
        level = "显著漂移"

    return {
        "psi": psi_rounded,
        "bins": bin_names,
        "base_ratio": [round(float(x), 4) for x in base_ratio],
        "target_ratio": [round(float(x), 4) for x in target_ratio],
        "level": level
    }


class StructuredDataDriftEvaluator:
    """
    结构化数据漂移评测器
    - 单变量：逐列 PSI（支持数值/类别，自动处理缺失）
    - 多变量：C2ST（XGBoost 二分类 AUC）+ Tree SHAP 漂移归因
    """

    def __init__(
        self,
        n_bins: int = 10,
        test_size: float = 0.3,
        random_state: int = 42,
        fillna_strategy: str = "mean",  # 'mean', 'median', 'mode', 'zero', 'drop'
        c2st_thresholds: Dict[str, float] = None,
        shap_sample_size: Optional[int] = 1000,
        c2st_early_stopping_rounds: int = 10,
        xgb_params: Optional[Dict[str, Any]] = None,
    ):
        """
        :param n_bins: PSI 分箱数
        :param test_size: C2ST 验证集比例
        :param random_state: 随机种子
        :param fillna_strategy: 缺失值填充策略，用于 C2ST 训练
        :param c2st_thresholds: 自定义漂移阈值，作用于方向无关 AUC，如 {"low": 0.60, "high": 0.70}
        :param shap_sample_size: 计算 SHAP 时使用的样本数（采样加速），None 表示全部
        :param c2st_early_stopping_rounds: C2ST 验证集 AUC 早停轮数。两分布接近时
            XGBoost 会先在训练噪声上过拟合、验证集方向翻转（AUC 系统性低于 0.5），
            早停监控验证集 AUC：无真实信号时 AUC 无法提升 → 提前停止，模型停留在
            最接近 0.5 的弱学习器，避免输出虚假的"反向漂移"AUC。
        :param xgb_params: XGBoost 参数字典，覆盖默认
        """
        self.n_bins = n_bins
        self.test_size = test_size
        self.random_state = random_state
        self.fillna_strategy = fillna_strategy
        self.shap_sample_size = shap_sample_size
        self.c2st_early_stopping_rounds = c2st_early_stopping_rounds

        params = dict(xgb_params or {})
        self.xgb_params = {
            "n_estimators": 100,
            "max_depth": 4,
            "learning_rate": 0.1,
            "eval_metric": "auc",
            "early_stopping_rounds": self.c2st_early_stopping_rounds,
            "random_state": random_state,
            "verbosity": 0,
        }
        self.xgb_params.update(params)

        if c2st_thresholds is None:
            self.c2st_thresholds = {"low": 0.60, "high": 0.70}
        else:
            self.c2st_thresholds = c2st_thresholds

    def _fillna_shared(self, df_base: pd.DataFrame, df_target: pd.DataFrame,
                       feature_cols: List[str]) -> Tuple[pd.DataFrame, pd.DataFrame]:
        if self.fillna_strategy == "drop":
            return (df_base[feature_cols].dropna(), df_target[feature_cols].dropna())
        combined = pd.concat(
            [df_base[feature_cols], df_target[feature_cols]], ignore_index=True)
        if self.fillna_strategy == "mean":
            fill_values = combined.mean()
        elif self.fillna_strategy == "median":
            fill_values = combined.median()
        elif self.fillna_strategy == "mode":
            fill_values = combined.mode().iloc[0]
        elif self.fillna_strategy == "zero":
            fill_values = 0
        else:
            raise ValueError(f"不支持的 fillna_strategy: {self.fillna_strategy}")
        return (df_base[feature_cols].fillna(fill_values),
                df_target[feature_cols].fillna(fill_values))

    def evaluate_univariate(
        self,
        df_base: pd.DataFrame,
        df_target: pd.DataFrame,
        exclude_cols: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        对两个数据集中相同列名的列逐一计算 PSI
        :param exclude_cols: 需跳过的列（如 ID 类无评测意义列）；数据中不存在的名字忽略
        :return: {列名: PSI结果字典, ...}
        """
        excluded = set(exclude_cols or ())
        common_cols = [
            c for c in df_base.columns
            if c in df_target.columns and c not in excluded
        ]
        result = {}
        for col in common_cols:
            try:
                result[col] = calculate_psi(
                    df_base[col], df_target[col], n_bins=self.n_bins
                )
            except Exception as e:
                # 若计算失败，记录错误信息
                result[col] = {"psi": np.nan, "level": f"计算失败: {str(e)}"}
        return result

    # ---------- 多变量 C2ST ----------
    def calc_c2st_auc(
        self,
        df_base: pd.DataFrame,
        df_target: pd.DataFrame,
        feature_cols: Optional[List[str]] = None,
        exclude_cols: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        C2ST：训练 XGBoost 二分类器区分两个数据集，返回验证集 AUC。
        """
        if feature_cols is None:
            numeric_cols = []
            for c in df_base.columns:
                if c in df_target.columns:
                    if pd.api.types.is_numeric_dtype(df_base[c]) and pd.api.types.is_numeric_dtype(df_target[c]):
                        if df_base[c].notna().sum() > 0 and df_target[c].notna().sum() > 0:
                            numeric_cols.append(c)
            feature_cols = numeric_cols
        else:
            # 过滤出两方都存在、为数值且非全缺失的列
            feature_cols = [
                c for c in feature_cols
                if c in df_base.columns and c in df_target.columns
                and pd.api.types.is_numeric_dtype(df_base[c])
                and pd.api.types.is_numeric_dtype(df_target[c])
                and df_base[c].notna().sum() > 0 and df_target[c].notna().sum() > 0
            ]

        # 排除列在自动/显式两条选列路径之后统一扣除：用户声明为无评测意义的列
        # （ID 类）即使被自动选中也不该进入判别器
        if exclude_cols:
            _excluded = set(exclude_cols)
            feature_cols = [c for c in feature_cols if c not in _excluded]

        if not feature_cols:
            raise ValueError("没有可用的数值特征用于 C2ST")

        X_base, X_target = self._fillna_shared(df_base, df_target, feature_cols)

        # 两数据集特征完全相同（如上传同一个文件两次 / 逐字节相同）：无可学信息，
        # 直接判定无漂移并返回 AUC=0.5。若强行训练，XGBoost 会在训练噪声上过拟合、
        if X_base.equals(X_target):
            return {
                "auc": 0.5,
                "level": "无显著漂移",
                "identical": True,
                "auc_raw": 0.5,
                "auc_flipped": False,
                "feature_cols": feature_cols,
                "model": None,
                "X_train": None,
                "y_train": None,
                "X_test": None,
                "y_test": None,
            }

        # 构建标签
        y_base = np.zeros(len(X_base))
        y_target = np.ones(len(X_target))
        X = pd.concat([X_base, X_target], axis=0, ignore_index=True)
        y = np.concatenate([y_base, y_target])

        # 划分训练/验证集
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=self.test_size, random_state=self.random_state,
            stratify=y, shuffle=True
        )

        # 训练 XGBoost：以验证集 AUC 监控早停。两分布接近时模型只能学到训练噪声，
        # 验证集 AUC 无法提升反而下降（方向翻转）→ 早停触发，best_iteration 停在
        # 前几轮弱学习器，使 AUC 贴近 0.5 而不是落入 0.1-0.2 的虚假"反向漂移"。
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = xgb.XGBClassifier(**self.xgb_params)
            model.fit(X_train, y_train, eval_set=[(X_test, y_test)], verbose=False)

        if getattr(model, "best_iteration", None) is not None:
            booster = model.get_booster()
            dt = xgb.DMatrix(X_test)
            y_pred_proba = booster.predict(
                dt, iteration_range=(0, model.best_iteration + 1)
            )
        else:
            y_pred_proba = model.predict_proba(X_test)[:, 1]
        auc_raw = float(roc_auc_score(y_test, y_pred_proba))

        auc = round(0.5 + abs(auc_raw - 0.5), 4)
        auc_flipped = auc_raw < 0.5

        low = self.c2st_thresholds["low"]
        high = self.c2st_thresholds["high"]
        if auc < low:
            level = "无显著漂移"
        elif auc < high:
            level = "轻微漂移"
        else:
            level = "显著漂移"

        return {
            "auc": auc,
            "auc_raw": round(auc_raw, 4),
            "auc_flipped": auc_flipped,
            "level": level,
            "identical": False,
            "feature_cols": feature_cols,
            "model": model,
            "X_train": X_train,
            "y_train": y_train,
            "X_test": X_test,
            "y_test": y_test,
        }

    # ----------Tree SHAP----------
    def calc_shap_attribution(
        self,
        model: xgb.XGBClassifier,
        X_test: pd.DataFrame,
        feature_cols: List[str],
        df_base: pd.DataFrame,
        df_target: pd.DataFrame,
        top_k: int = 10,
    ) -> List[Dict[str, Any]]:
        """
        用 Tree SHAP 计算各特征对二分类模型的贡献度。
        若 shap_sample_size 设置，则从 X_test 中随机采样计算，提高性能。
        """
        # 采样
        if self.shap_sample_size is not None and len(X_test) > self.shap_sample_size:
            X_shap = X_test.sample(n=self.shap_sample_size, random_state=self.random_state)
        else:
            X_shap = X_test

        explainer = shap.TreeExplainer(model)
        shap_values = explainer.shap_values(X_shap)

        if isinstance(shap_values, list):
            shap_values = shap_values[1]


        mean_abs_shap = np.mean(np.abs(shap_values), axis=0)

        top_indices = np.argsort(mean_abs_shap)[::-1][:top_k]

        attribution = []
        for idx in top_indices:
            col = feature_cols[idx]
            base_median = float(df_base[col].median()) if col in df_base else 0.0
            target_median = float(df_target[col].median()) if col in df_target else 0.0
            median_shift = target_median - base_median
            direction = "升高" if median_shift > 0 else "降低" if median_shift < 0 else "不变"

            attribution.append({
                "feature": col,
                "mean_abs_shap": round(float(mean_abs_shap[idx]), 6),
                "base_median": round(base_median, 4),
                "target_median": round(target_median, 4),
                "median_shift": round(median_shift, 4),
                "direction": direction,
            })
        return attribution

    # ---------- 入口 ----------
    def evaluate(
        self,
        df_base: pd.DataFrame,
        df_target: pd.DataFrame,
        feature_cols: Optional[List[str]] = None,
        top_k: int = 10,
        exclude_cols: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        完整结构化数据漂移评测
        :param df_base: 基准数据集
        :param df_target: 待测数据集
        :param feature_cols: 指定特征列，None 则自动取共同数值列
        :param top_k: SHAP 归因输出前 k 个特征
        :param exclude_cols: 从单变量 PSI 与多变量 C2ST 中一并剔除的列（如 ID 列），None/空不排除

        归因结果（shap_attribution_topk）仅当判定存在漂移（C2ST 非"无显著漂移"
        或 PSI 漂移特征数≥1）时才有意义：同分布对照下 SHAP 归因来自 AUC≈0.5 的噪声
        分类器，无漂移时返回空列表。
        """
        psi_results = self.evaluate_univariate(df_base, df_target, exclude_cols=exclude_cols)

        psi_summary = {}
        drifted_features = []
        for col, info in psi_results.items():
            psi_val = info.get("psi")
            if psi_val is not None and not np.isnan(psi_val):
                psi_summary[col] = {"psi": info["psi"], "level": info["level"]}
                if psi_val >= 0.1:
                    drifted_features.append(col)
            else:
                psi_summary[col] = {"psi": np.nan, "level": info.get("level", "计算失败")}

        try:
            c2st_result = self.calc_c2st_auc(
                df_base, df_target, feature_cols, exclude_cols=exclude_cols
            )
            multivariate_c2st = {
                "auc": c2st_result["auc"],
                "level": c2st_result["level"],
                "identical": c2st_result.get("identical", False),
                "shap_skipped": True if (
                    c2st_result["level"] == "无显著漂移"
                    and len(drifted_features) == 0
                ) else False,
            }
            drift_detected = not multivariate_c2st["shap_skipped"]

            if drift_detected and c2st_result["model"] is not None:
                attr_params = {k: v for k, v in self.xgb_params.items()
                               if k != "early_stopping_rounds"}
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    attr_model = xgb.XGBClassifier(**attr_params)
                    attr_model.fit(
                        c2st_result["X_train"], c2st_result["y_train"], verbose=False
                    )
                shap_attr = self.calc_shap_attribution(
                    attr_model,
                    c2st_result["X_test"],
                    c2st_result["feature_cols"],
                    df_base,
                    df_target,
                    top_k=top_k,
                )
            else:
                shap_attr = []
            shap_topk = shap_attr if drift_detected else []
            feature_cols_used = c2st_result["feature_cols"]
            c2st_error = None
        except Exception as e:
            multivariate_c2st = None
            shap_topk = None
            feature_cols_used = None
            c2st_error = str(e)

        return {
            "univariate_psi": psi_summary,
            "psi_drifted_features": drifted_features,
            "multivariate_c2st": multivariate_c2st,
            "shap_attribution_topk": shap_topk,
            "feature_cols_used": feature_cols_used,
            "c2st_error": c2st_error,
        }
