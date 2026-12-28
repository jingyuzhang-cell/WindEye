import math
import os
from typing import Optional

import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import rbf_kernel


def _resolve_model_dir(path: str) -> str:
    if os.path.isabs(path):
        return path
    if os.path.isdir(path):
        return os.path.abspath(path)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand = os.path.join(here, path)
    return cand if os.path.isdir(cand) else os.path.abspath(path)


class TextDriftDetector:
    """
    文本语义漂移检测：对两批文本做语义级分布对比
    方法：文本向量化 → 多核 RBF MMD → 置换检验显著性判定 → 分块漂移识别 + 高漂移文本提取
    嵌入模型用本地目录（缺省 ./embedding，BAAI/bge-small-zh），离线加载，不联网。
    """
    def __init__(
        self,
        local_model_dir: str = "./embedding",
        batch_size: int = 64,
        n_perm: int = 2000,
        rbf_gamma: float = 1.0,
        gammas: tuple = (0.1, 0.5, 1.0, 2.0, 5.0),
        batch_ref_subsample: Optional[int] = None,
        encode_batch_size: int = 128
    ):
        if not isinstance(n_perm, int) or n_perm < 1:
            raise ValueError(f"n_perm 必须为正整数，收到：{n_perm!r}")
        if not batch_size or batch_size < 1:
            raise ValueError(f"batch_size 必须为正整数，收到：{batch_size!r}")
        gammas = tuple(gammas)
        if not gammas or any((not isinstance(g, (int, float))) or g <= 0 for g in gammas):
            raise ValueError(f"gammas 必须为非空正数序列，收到：{gammas!r}")
        self.local_model_dir = _resolve_model_dir(local_model_dir)
        if not os.path.isdir(self.local_model_dir):
            raise FileNotFoundError(
                f"本地嵌入模型目录不存在：{self.local_model_dir}（相对路径按 <项目根>/{local_model_dir} 解析）")
        self.batch_size = int(batch_size)
        # 置换检验次数：p 值分辨率 = 1/(n_perm+1)
        self.n_perm = n_perm
        # 单核带宽
        self.gamma = rbf_gamma
        # 多核带宽集合
        self.gammas = gammas
        # 提速参数：分块扫描时参考向量的子采样上限，None 表示用全量参考
        self.batch_ref_subsample = batch_ref_subsample
        # 向量化 batch 大小（encode 默认 32，调大可减少 Python 调用开销，长文本提升有限）
        self.encode_batch_size = int(encode_batch_size)
        # 本地加载 bge-small-zh（sentence-transformers 格式）
        self.embed_model = SentenceTransformer(self.local_model_dir)

    def _within_term(self, A: np.ndarray, gamma: Optional[float] = None) -> float:
        """计算同组内项 E[K(x,x')]（无偏估计 (Σ−trace)/(n(n−1))），单样本组记 0"""
        if gamma is None:
            gamma = self.gamma
        m = A.shape[0]
        if m <= 1:
            return 0.0
        K = rbf_kernel(A, A, gamma=gamma)
        return (np.sum(K) - np.trace(K)) / (m * (m - 1))

    def _cross_term(self, A: np.ndarray, B: np.ndarray, gamma: Optional[float] = None) -> float:
        """计算组间项 E[K(x,y)]"""
        if gamma is None:
            gamma = self.gamma
        m, n = A.shape[0], B.shape[0]
        if m == 0 or n == 0:
            return 0.0
        K = rbf_kernel(A, B, gamma=gamma)
        return float(np.sum(K) / (m * n))

    def _mmd_rbf(self, X: np.ndarray, Y: np.ndarray) -> float:
        """
        核心 MMD 公式（核 MMD，单核）：
        MMD² = E[K(x,x')] + E[K(y,y')] − 2E[K(x,y)]
        返回 MMD 距离标量
        """
        if X.shape[0] == 0 or Y.shape[0] == 0:
            return 0.0
        term_xx = self._within_term(X)
        term_yy = self._within_term(Y)
        term_xy = self._cross_term(X, Y)
        mmd_sq = term_xx + term_yy - 2 * term_xy
        return float(np.sqrt(max(mmd_sq, 1e-10)))

    def _mmd_mk_sq(self, X: np.ndarray, Y: np.ndarray) -> float:
        """多核 MMD²（MK-MMD）：对 self.gammas 内各高斯核分别求 MMD² 再平均"""
        if X.shape[0] == 0 or Y.shape[0] == 0:
            return 0.0
        m, t = X.shape[0], Y.shape[0]
        vals = []
        for g in self.gammas:
            term_xx = self._within_term(X, gamma=g)
            term_yy = self._within_term(Y, gamma=g)
            term_xy = self._cross_term(X, Y, gamma=g)
            vals.append(term_xx + term_yy - 2 * term_xy)
        return float(np.mean(vals))

    def _mmd_mk(self, X: np.ndarray, Y: np.ndarray) -> float:
        """多核 MMD 距离标量（√MMD²，报告用）"""
        return float(np.sqrt(max(self._mmd_mk_sq(X, Y), 1e-10)))

    def _text_to_embedding(self, text_list: list[str]) -> np.ndarray:
        """批量文本转稠密语义向量"""
        emb = self.embed_model.encode(
            text_list, convert_to_numpy=True, show_progress_bar=False,
            batch_size=self.encode_batch_size
        )
        return emb

    def _permutation_pvalue(self, ref_emb: np.ndarray, target_emb: np.ndarray) -> float:
        """
        置换检验 p 值：合并 ref+target，反复随机重排"组归属"，统计观测 MMD²
        超过空分布的比例（多核取平均）。
        """
        if ref_emb.shape[0] < 2 or target_emb.shape[0] < 2:
            return 1.0
        m = ref_emb.shape[0]
        t = target_emb.shape[0]
        n = m + t
        n_perm = self.n_perm
        all_emb = np.concatenate([ref_emb, target_emb], axis=0)
        rng = np.random.default_rng(42)
        perm_refs = np.array([rng.permutation(n)[:m] for _ in range(n_perm)]) 
        A = np.zeros((n, n_perm))
        A[perm_refs.ravel(), np.repeat(np.arange(n_perm), m)] = 1.0
        a0 = np.zeros(n)
        a0[:m] = 1.0

        obs_acc = 0.0
        perm_acc = np.zeros(n_perm)
        for g in self.gammas:
            K = rbf_kernel(all_emb, all_emb, gamma=g) 
            S_total = float(K.sum())
            V0 = K @ a0
            S_aa0 = float(a0 @ V0)
            S_ab0 = float(V0.sum()) - S_aa0  
            S_bb0 = S_total - 2 * S_ab0 - S_aa0
            obs_acc += ((S_aa0 - m) / (m * (m - 1))
                        + (S_bb0 - t) / (t * (t - 1)) - 2 * S_ab0 / (m * t))
            V = K @ A  
            S_aa = (A * V).sum(axis=0)  
            S_ab = V.sum(axis=0) - S_aa  
            S_bb = S_total - 2 * S_ab - S_aa
            perm_acc += ((S_aa - m) / (m * (m - 1))
                         + (S_bb - t) / (t * (t - 1)) - 2 * S_ab / (m * t))
        obs = obs_acc / len(self.gammas)
        perm_dist = perm_acc / len(self.gammas)
        exceed = int(np.sum(perm_dist >= obs))
        return (exceed + 1) / (n_perm + 1)

    def _calc_drift_level(self, p_value: float) -> str:
        """
        根据置换检验 p 值判定漂移等级
        p>0.10：无显著语义漂移；0.01<p≤0.10：轻微语义漂移；p≤0.01：显著语义漂移
        """
        if p_value > 0.10:
            return "无显著语义漂移"
        elif p_value > 0.01:
            return "轻微语义漂移"
        else:
            return "显著语义漂移"

    def batch_scan_drift(
        self, ref_emb: np.ndarray, target_emb: np.ndarray, target_texts: list[str]
    ) -> tuple[list[float], list[list[str]]]:
        """
        滑动窗口分块遍历待测文本，逐块计算MMD，提取每块高漂移文本（论文溯源逻辑）
        :return: 每块MMD列表、对应块高漂移文本列表
        """
        batch_mmd_list = []
        drift_text_batches = []
        n_target = len(target_emb)
        if n_target == 0:
            return batch_mmd_list, drift_text_batches

        ref_use = ref_emb
        if self.batch_ref_subsample and self.batch_ref_subsample > 0 and len(ref_emb) > self.batch_ref_subsample:
            rng = np.random.default_rng(42)
            idx_ref = rng.choice(len(ref_emb), size=self.batch_ref_subsample, replace=False)
            ref_use = ref_emb[idx_ref]
        ref_within = self._within_term(ref_use)

        batch_num = math.ceil(n_target / self.batch_size)
        for i in range(batch_num):
            start = i * self.batch_size
            end = min(start + self.batch_size, n_target)
            batch_emb = target_emb[start:end]
            batch_text = target_texts[start:end]
            batch_within = self._within_term(batch_emb)
            cross = self._cross_term(ref_use, batch_emb)
            mmd_sq = ref_within + batch_within - 2 * cross
            mmd_batch = float(np.sqrt(max(mmd_sq, 1e-10)))
            batch_mmd_list.append(mmd_batch)
            drift_text_batches.append(batch_text)
        return batch_mmd_list, drift_text_batches

    def filter_top_drift_texts(
        self, batch_mmd_list: list[float], text_batches: list[list[str]], top_k: int = 10
    ) -> list[str]:
        """提取MMD最大的前N个分块文本作为漂移根因样本"""
        idx_sorted = np.argsort(batch_mmd_list)[::-1]
        top_texts = []
        for idx in idx_sorted:
            top_texts.extend(text_batches[idx])
            if len(top_texts) >= top_k:
                break
        return top_texts[:top_k]

    def evaluate(
        self, ref_texts: list[str], target_texts: list[str], top_drift_k: int = 10
    ) -> dict:
        """
        统一对外评测入口
        :param ref_texts: 基准文本列表（训练/历史文本）
        :param target_texts: 待测生产文本列表
        :param top_drift_k: 输出前K高漂移文本
        :return: 结构化漂移报告

        定位结果（batch_mmd_list / top_k_drift_texts）仅在全局限定有漂移时才有意义：
        全局判定为"无显著语义漂移"时 top_k_drift_texts 返回空列表。
        """
        def _clean(lst):
            out = []
            for t in lst or []:
                if t is None:
                    continue
                s = str(t).strip()
                if s:
                    out.append(s)
            return out

        ref_texts = _clean(ref_texts)
        target_texts = _clean(target_texts)

        empty = {
            "global_mmd": 0.0,
            "drift_level": "无显著语义漂移",
            "permutation_pvalue": 1.0,
            "n_perm": self.n_perm,
            "batch_mmd_list": [],
            "top_k_drift_texts": [],
            "ref_sample_count": len(ref_texts),
            "target_sample_count": len(target_texts),
            "batch_size": self.batch_size,
            "skipped_reason": "ref 或 target 文本为空",
        }
        if not ref_texts or not target_texts:
            return empty

        ref_emb = self._text_to_embedding(ref_texts)
        target_emb = self._text_to_embedding(target_texts)

        global_mmd = self._mmd_mk(ref_emb, target_emb)


        p_value = self._permutation_pvalue(ref_emb, target_emb)
        drift_level = self._calc_drift_level(p_value)


        batch_mmd_arr, text_batch_arr = self.batch_scan_drift(ref_emb, target_emb, target_texts)

        top_drift_text = (
            self.filter_top_drift_texts(batch_mmd_arr, text_batch_arr, top_drift_k)
            if drift_level != "无显著语义漂移"
            else []
        )

        return {
            "global_mmd": round(global_mmd, 6),
            "drift_level": drift_level,
            "permutation_pvalue": round(p_value, 6),
            "n_perm": self.n_perm,
            "batch_mmd_list": [round(v, 6) for v in batch_mmd_arr],
            "top_k_drift_texts": top_drift_text,
            "ref_sample_count": len(ref_texts),
            "target_sample_count": len(target_texts),
            "batch_size": self.batch_size,
        }
