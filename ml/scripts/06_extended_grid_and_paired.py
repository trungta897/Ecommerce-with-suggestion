# /// script
# requires-python = ">=3.11"
# dependencies = ["pandas", "numpy", "scikit-learn", "scipy"]
# ///
"""
06_extended_grid_and_paired.py
------------------------------
Bổ sung cho 05_tuning_and_quota.py, theo góp ý của GVHD (Phiếu lần 3, mục IV.1 và IV.2):
  1. Mở rộng lưới tìm kiếm trên CÙNG tập kiểm định (cùng seed, cùng cách chia ngẫu nhiên 20% tương tác
     của mỗi người dùng có từ 5 tương tác trở lên): k in {5, 10, 15, 20}, trọng số CF từ 0,5 đến 1,0
     (w_CB = 1 - w_CF, không dùng Popularity), để kiểm tra điểm tối ưu có nằm ngoài lưới cũ hay không.
  2. So sánh GHÉP CẶP trên tập kiểm thử (10.129 người dùng, giao thức A, K = 10) giữa cấu hình đang
     triển khai (k = 10; 0,70/0,30) với: SVD k = 10 đơn lẻ, Content-Based đơn lẻ, SVD + CB (0,60/0,40),
     cấu hình tối ưu của lưới mở rộng và cấu hình ban đầu (k = 50; 0,50/0,35/0,15). Khoảng tin cậy 95%
     bằng bootstrap ghép cặp 2.000 lần.

Kết quả: ml/evaluation_report_extended.json
Usage: python ml/scripts/06_extended_grid_and_paired.py
"""
import importlib.util
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tune05", HERE / "05_tuning_and_quota.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

OUT = HERE.parent / "evaluation_report_extended.json"
GRID_K = [5, 10, 15, 20]
GRID_W = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
N_BOOT = 2000


def paired(a, b, rng):
    """Chênh lệch NDCG@10 trung bình a - b, khoảng tin cậy 95% bootstrap ghép cặp."""
    d = a[:, 2] - b[:, 2]
    n = len(d)
    boots = np.array([d[rng.integers(0, n, n)].mean() for _ in range(N_BOOT)])
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"mean_diff": float(d.mean()), "ci95": [float(lo), float(hi)], "significant": bool(lo > 0 or hi < 0)}


def main():
    t0 = time.time()
    rng = np.random.default_rng(T.SEED)
    tr = pd.read_csv(T.TRAIN)
    te = pd.read_csv(T.TEST)
    items = tr["parent_asin"].unique()
    users = tr["user_id"].unique()
    item2idx = {a: i for i, a in enumerate(items)}
    user2idx = {a: i for i, a in enumerate(users)}
    tr["u"] = tr["user_id"].map(user2idx)
    tr["i"] = tr["parent_asin"].map(item2idx)
    te = te[te["user_id"].isin(user2idx)].copy()
    te["u"] = te["user_id"].map(user2idx)
    te["i"] = te["parent_asin"].map(item2idx)
    te = te.dropna(subset=["i"])
    te["i"] = te["i"].astype(int)

    # ---- Tái tạo ĐÚNG tập kiểm định của 05 (cùng thứ tự gọi rng) ----
    val_mask = np.zeros(len(tr), bool)
    for u, idx in tr.groupby("u").indices.items():
        if len(idx) >= 5:
            n_val = max(1, math.ceil(0.2 * len(idx)))
            val_mask[rng.choice(idx, size=n_val, replace=False)] = True
    tr_v, val = tr[~val_mask], tr[val_mask]
    print(f"train'={len(tr_v)} val={int(val_mask.sum())} ({val_mask.mean():.1%} tương tác huấn luyện)", flush=True)
    T.K_LIST = sorted(set(GRID_K + [50]))
    M_v = T.build_models(tr_v, items, item2idx)
    hist_v = {u: g.sort_values("timestamp", ascending=False) for u, g in tr_v.groupby("u")}
    seen_v = {u: set(g["i"].values) for u, g in hist_v.items()}
    rel_v = {}
    for u, g in val[val["rating"] >= 4.0].groupby("u"):
        r = set(g["i"].values) - seen_v.get(u, set())
        if r and u in hist_v:
            rel_v[u] = r
    val_users = sorted(rel_v)
    val_sample = list(rng.choice(val_users, size=min(4000, len(val_users)), replace=False))

    configs = {}
    for k in GRID_K:
        for wcf in GRID_W:
            configs[f"k={k} wCF={wcf:.1f}"] = (k, (wcf, round(1 - wcf, 2), 0.0), "none")
    val_res = T.evaluate(M_v, hist_v, val_sample, rel_v, configs)
    val_table = {n: T.summarize(a) for n, a in val_res.items()}
    best = max(val_table, key=lambda n: val_table[n]["NDCG@10"])
    print("validation configs:", len(configs), "best:", best, flush=True)

    # ---- Kiểm thử ----
    M = T.build_models(tr, items, item2idx)
    hist = {u: g.sort_values("timestamp", ascending=False) for u, g in tr.groupby("u")}
    seen = {u: set(g["i"].values) for u, g in hist.items()}
    rel = {}
    for u, g in te[te["rating"] >= 4.0].groupby("u"):
        r = set(g["i"].values) - seen.get(u, set())
        if r:
            rel[u] = r
    test_users = sorted(rel)
    test_cfg = {
        "current_k10_0.70_0.30": (10, (0.70, 0.30, 0.0), "none"),
        "best_extended_grid": configs[best],
        "svd_only_k10": (10, (1.0, 0.0, 0.0), "none"),
        "content_based_only": (10, (0.0, 1.0, 0.0), "none"),
        "svd_cb_0.60_0.40_k10": (10, (0.60, 0.40, 0.0), "none"),
        "initial_k50_0.50_0.35_0.15": (50, (0.50, 0.35, 0.15), "dep"),
    }
    # thêm các điểm biên để thấy xu hướng quanh cấu hình đang dùng
    for k in GRID_K:
        for wcf in GRID_W:
            test_cfg.setdefault(f"grid k={k} wCF={wcf:.1f}", configs[f"k={k} wCF={wcf:.1f}"])
    res = T.evaluate(M, hist, test_users, rel, test_cfg)
    cur = res["current_k10_0.70_0.30"]
    summary = {}
    for n, a in res.items():
        s = T.summarize(a)
        s["NDCG@10_ci95"] = [float(x) for x in np.percentile([a[rng.integers(0, len(a), len(a))][:, 2].mean() for _ in range(1000)], [2.5, 97.5])]
        summary[n] = s
    diffs = {n: paired(cur, res[n], rng) for n in test_cfg if n != "current_k10_0.70_0.30" and not n.startswith("grid ")}
    grid_diffs = {n: paired(cur, res[n], rng) for n in test_cfg if n.startswith("grid ")}

    report = {
        "seed": T.SEED,
        "validation_split": {"rule": "20% tương tác (làm tròn lên) của mỗi người dùng có >= 5 tương tác, chọn ngẫu nhiên (seed 42), không theo thời gian",
                             "train_interactions": int(len(tr_v)), "validation_interactions": int(val_mask.sum()),
                             "validation_share": float(val_mask.mean()), "validation_users_sampled": len(val_sample)},
        "grid": {"k": GRID_K, "wCF": GRID_W, "popularity": "none", "configs": len(configs)},
        "validation": {"results": val_table, "best_config": best},
        "test": {"users": len(test_users), "results": summary},
        "paired_vs_current": {"reference": "current_k10_0.70_0.30 (k=10; 0,70 CF + 0,30 CB)", "metric": "NDCG@10",
                              "bootstrap": N_BOOT, "differences": diffs, "grid_differences": grid_diffs},
    }
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(f"Done in {time.time() - t0:.0f}s -> {OUT}")


if __name__ == "__main__":
    main()
