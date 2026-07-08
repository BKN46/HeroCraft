from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import matplotlib
import numpy as np
from scipy import sparse
from sklearn.cluster import MiniBatchKMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import normalize
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import Ellipse  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.services.llm_usage import parse_llm_usage, record_llm_usage  # noqa: E402

DEFAULT_OUTPUT_DIR = ROOT / "tools" / "output"
DEFAULT_DATABASE_URL = f"sqlite:///{ROOT / 'data' / 'herocraft.db'}"
SCHEMA_VERSION = 2
FEATURE_VERSION = "tfidf-char-graph-svd64-v2"
K_CANDIDATES = (12, 16, 20, 24, 32, 40, 48, 64)
REUSE_JACCARD_THRESHOLD = 0.6
CJK_FONT_FILES = (
    "/usr/share/fonts/google-droid/DroidSansFallback.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/ukai.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
)


@dataclass(frozen=True)
class ObjectRecord:
    id: int
    name: str
    emoji: str
    type: str
    description: str | None
    character_summary: str | None
    background: str | None
    specialty: str | None
    weakness: str | None
    is_banned: bool


@dataclass(frozen=True)
class RecipeRecord:
    id: int
    operation: str
    ingredient_a_id: int
    ingredient_b_id: int
    result_object_id: int


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cluster HeroCraft objects from database text and recipe dependencies, then render a labeled 2D map.",
    )
    parser.add_argument("--database-url", default=None, help="Database URL. Defaults to HEROCRAFT_DATABASE_URL or data/herocraft.db.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory for JSON and PNG outputs.")
    parser.add_argument("--reuse-from", type=Path, default=None, help="Previous JSON output to reuse labels or exact coordinates from.")
    parser.add_argument("--min-clusters", type=int, default=16, help="Minimum cluster count considered during auto-K selection.")
    parser.add_argument("--max-clusters", type=int, default=32, help="Maximum cluster count considered during auto-K selection.")
    parser.add_argument("--sample-size", type=int, default=5000, help="Sample size for silhouette scoring.")
    parser.add_argument("--random-state", type=int, default=42, help="Random seed for SVD sampling and k-means.")
    parser.add_argument("--llm-batch-size", type=int, default=6, help="Number of cluster summaries per LLM labeling request.")
    parser.add_argument("--figure-width", type=float, default=16.0, help="PNG figure width in inches.")
    parser.add_argument("--figure-height", type=float, default=10.0, help="PNG figure height in inches.")
    parser.add_argument("--dpi", type=int, default=160, help="PNG resolution.")
    parser.add_argument("--force-refresh-labels", action="store_true", help="Call the LLM for labels even when reusable labels exist.")
    return parser.parse_args()


def database_url_from_args(args: argparse.Namespace) -> str:
    return args.database_url or os.getenv("HEROCRAFT_DATABASE_URL") or DEFAULT_DATABASE_URL


def make_engine(database_url: str):
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {"future": True}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    else:
        engine_kwargs.update(pool_pre_ping=True)
    return create_engine(database_url, connect_args=connect_args, **engine_kwargs)


def redact_database_url(database_url: str) -> str:
    try:
        return make_url(database_url).render_as_string(hide_password=True)
    except Exception:
        return database_url


def load_records(database_url: str) -> tuple[list[ObjectRecord], list[RecipeRecord]]:
    engine = make_engine(database_url)
    with engine.connect() as conn:
        object_rows = conn.execute(
            text(
                """
                SELECT
                    id,
                    name,
                    emoji,
                    type,
                    description,
                    character_summary,
                    background,
                    specialty,
                    weakness,
                    is_banned
                FROM objects
                ORDER BY id
                """
            )
        ).mappings()
        objects = [
            ObjectRecord(
                id=int(row["id"]),
                name=str(row["name"] or ""),
                emoji=str(row["emoji"] or ""),
                type=str(row["type"] or ""),
                description=row["description"],
                character_summary=row["character_summary"],
                background=row["background"],
                specialty=row["specialty"],
                weakness=row["weakness"],
                is_banned=bool(row["is_banned"]),
            )
            for row in object_rows
        ]
        recipe_rows = conn.execute(
            text(
                """
                SELECT id, operation, ingredient_a_id, ingredient_b_id, result_object_id
                FROM recipes
                WHERE failed = false AND result_object_id IS NOT NULL
                ORDER BY id
                """
            )
        ).mappings()
        recipes = [
            RecipeRecord(
                id=int(row["id"]),
                operation=str(row["operation"] or "add"),
                ingredient_a_id=int(row["ingredient_a_id"]),
                ingredient_b_id=int(row["ingredient_b_id"]),
                result_object_id=int(row["result_object_id"]),
            )
            for row in recipe_rows
        ]
    return objects, recipes


def stable_json_hash(payload: Any) -> str:
    import hashlib

    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def input_fingerprint(objects: list[ObjectRecord], recipes: list[RecipeRecord]) -> dict[str, Any]:
    object_payload = [
        {
            "id": obj.id,
            "name": obj.name,
            "emoji": obj.emoji,
            "type": obj.type,
            "description": obj.description,
            "character_summary": obj.character_summary,
            "background": obj.background,
            "specialty": obj.specialty,
            "weakness": obj.weakness,
            "is_banned": obj.is_banned,
        }
        for obj in objects
    ]
    recipe_payload = [
        {
            "id": recipe.id,
            "operation": recipe.operation,
            "ingredient_a_id": recipe.ingredient_a_id,
            "ingredient_b_id": recipe.ingredient_b_id,
            "result_object_id": recipe.result_object_id,
        }
        for recipe in recipes
    ]
    return {
        "object_count": len(objects),
        "successful_recipe_count": len(recipes),
        "sha256": stable_json_hash({"objects": object_payload, "recipes": recipe_payload}),
    }


def key_parameters(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "object_scope": "all",
        "recipe_scope": "successful_add_and_subtract",
        "k_candidates": list(K_CANDIDATES),
        "min_clusters": args.min_clusters,
        "max_clusters": args.max_clusters,
        "sample_size": args.sample_size,
        "random_state": args.random_state,
    }


def analysis_signature(fingerprint: dict[str, Any], parameters: dict[str, Any]) -> str:
    return stable_json_hash({"fingerprint": fingerprint, "parameters": parameters})


def load_previous(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def exact_reuse_available(previous: dict[str, Any] | None, signature: str) -> bool:
    return bool(previous and previous.get("analysis_signature") == signature)


def nonempty_text(*parts: str | None) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())


def truncate_text(value: str | None, limit: int = 80) -> str | None:
    if not value:
        return None
    normalized = " ".join(value.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 1] + "…"


def build_feature_documents(objects: list[ObjectRecord], recipes: list[RecipeRecord]) -> tuple[list[str], list[str]]:
    by_id = {obj.id: obj for obj in objects}
    graph_tokens: dict[int, list[str]] = {obj.id: [] for obj in objects}
    for recipe in recipes:
        result = by_id.get(recipe.result_object_id)
        left = by_id.get(recipe.ingredient_a_id)
        right = by_id.get(recipe.ingredient_b_id)
        if result is None or left is None or right is None:
            continue
        operation = recipe.operation if recipe.operation in {"add", "subtract"} else "add"
        graph_tokens[result.id].extend(
            [
                f"result_of_{operation}",
                f"ingredient:{left.name}",
                f"ingredient:{right.name}",
                f"ingredient_type:{left.type}",
                f"ingredient_type:{right.type}",
                f"source_pair:{left.name}+{right.name}",
            ]
        )
        graph_tokens[left.id].extend(
            [
                f"makes_{operation}",
                f"result:{result.name}",
                f"result_type:{result.type}",
                f"paired_with:{right.name}",
            ]
        )
        graph_tokens[right.id].extend(
            [
                f"makes_{operation}",
                f"result:{result.name}",
                f"result_type:{result.type}",
                f"paired_with:{left.name}",
            ]
        )
    text_docs = [
        nonempty_text(
            obj.name,
            obj.type,
            obj.background,
            obj.description,
            obj.character_summary,
            obj.specialty,
            obj.weakness,
        )
        or obj.name
        for obj in objects
    ]
    graph_docs = [
        " ".join(graph_tokens[obj.id]) if graph_tokens[obj.id] else f"isolated:{obj.name} type:{obj.type}"
        for obj in objects
    ]
    return text_docs, graph_docs


def build_feature_matrix(objects: list[ObjectRecord], recipes: list[RecipeRecord]) -> sparse.csr_matrix:
    text_docs, graph_docs = build_feature_documents(objects, recipes)
    text_vectorizer = TfidfVectorizer(
        analyzer="char",
        ngram_range=(1, 3),
        min_df=2,
        max_df=0.92,
        sublinear_tf=True,
        lowercase=False,
    )
    graph_vectorizer = TfidfVectorizer(
        analyzer="word",
        token_pattern=r"(?u)\S+",
        min_df=1,
        max_df=0.98,
        sublinear_tf=True,
        lowercase=False,
    )
    text_matrix = text_vectorizer.fit_transform(text_docs)
    graph_matrix = graph_vectorizer.fit_transform(graph_docs)
    matrix = sparse.hstack([text_matrix * 0.85, graph_matrix * 1.15], format="csr")
    return matrix


def reduce_features(matrix: sparse.csr_matrix, random_state: int) -> tuple[np.ndarray, np.ndarray]:
    if matrix.shape[0] < 2:
        raise ValueError("Need at least two objects to cluster.")
    if matrix.shape[1] < 2:
        dense = matrix.toarray().astype(np.float64)
        if dense.shape[1] == 0:
            dense = np.zeros((matrix.shape[0], 1), dtype=np.float64)
        embedding = np.pad(dense, ((0, 0), (0, max(0, 2 - dense.shape[1]))))[:, :2]
        return normalize(embedding), embedding
    components = min(64, matrix.shape[0] - 1, matrix.shape[1] - 1)
    components = max(2, components)
    svd = TruncatedSVD(n_components=components, random_state=random_state)
    embedding = svd.fit_transform(matrix).astype(np.float64)
    clustering_embedding = normalize(embedding, copy=True)
    return clustering_embedding, embedding


def candidate_clusters(min_clusters: int, max_clusters: int, object_count: int) -> list[int]:
    if min_clusters > max_clusters:
        raise ValueError("--min-clusters cannot be greater than --max-clusters.")
    candidates = [k for k in K_CANDIDATES if min_clusters <= k <= max_clusters and 1 < k < object_count]
    if candidates:
        return candidates
    lower = max(2, min_clusters)
    upper = min(max_clusters, object_count - 1)
    if lower > upper:
        return [2] if object_count > 2 else [1]
    return sorted({lower, upper, max(lower, min(upper, int(math.sqrt(object_count))))})


def cluster_balance_penalty(labels: np.ndarray, k: int) -> float:
    counts = np.bincount(labels, minlength=k).astype(np.float64)
    if counts.size == 0 or counts.mean() == 0:
        return 1.0
    coefficient = float(counts.std() / counts.mean())
    tiny_fraction = float(np.mean(counts < max(3, 0.002 * labels.size)))
    return 0.025 * coefficient + 0.04 * tiny_fraction


def fit_kmeans(
    embedding: np.ndarray,
    args: argparse.Namespace,
) -> tuple[np.ndarray, int, list[dict[str, Any]]]:
    candidates = candidate_clusters(args.min_clusters, args.max_clusters, embedding.shape[0])
    rng = np.random.default_rng(args.random_state)
    sample_size = min(max(200, args.sample_size), embedding.shape[0])
    sample_indices = np.sort(rng.choice(embedding.shape[0], size=sample_size, replace=False))
    scores: list[dict[str, Any]] = []
    best: tuple[float, int, np.ndarray] | None = None
    for k in candidates:
        if k <= 1:
            labels = np.zeros(embedding.shape[0], dtype=np.int32)
            score = 0.0
            adjusted = 0.0
        else:
            model = MiniBatchKMeans(
                n_clusters=k,
                random_state=args.random_state,
                batch_size=4096,
                n_init=5,
                max_iter=160,
                reassignment_ratio=0.01,
            )
            labels = model.fit_predict(embedding).astype(np.int32)
            sample_labels = labels[sample_indices]
            if len(set(sample_labels.tolist())) < 2:
                score = -1.0
            else:
                score = float(silhouette_score(embedding[sample_indices], sample_labels, metric="euclidean"))
            adjusted = score - cluster_balance_penalty(labels, k)
        counts = np.bincount(labels, minlength=k).astype(int)
        row = {
            "k": int(k),
            "silhouette": round(score, 6),
            "adjusted_score": round(float(adjusted), 6),
            "min_cluster_size": int(counts.min()) if counts.size else 0,
            "max_cluster_size": int(counts.max()) if counts.size else 0,
        }
        scores.append(row)
        if best is None or adjusted > best[0]:
            best = (float(adjusted), k, labels)
    if best is None:
        raise RuntimeError("No cluster candidate could be fitted.")
    labels = remap_cluster_labels(best[2])
    return labels, int(best[1]), scores


def remap_cluster_labels(labels: np.ndarray) -> np.ndarray:
    groups: dict[int, list[int]] = defaultdict(list)
    for index, label in enumerate(labels.tolist()):
        groups[int(label)].append(index)
    ordering = sorted(groups, key=lambda label: (-len(groups[label]), groups[label][0]))
    mapping = {label: new_label for new_label, label in enumerate(ordering)}
    return np.array([mapping[int(label)] for label in labels], dtype=np.int32)


def project_to_2d(embedding: np.ndarray) -> np.ndarray:
    if embedding.shape[1] == 1:
        coords = np.column_stack([embedding[:, 0], np.zeros(embedding.shape[0], dtype=np.float64)])
    else:
        coords = embedding[:, :2].copy()
    coords -= np.median(coords, axis=0)
    scale = np.percentile(np.abs(coords), 95, axis=0)
    scale[scale == 0] = 1.0
    coords /= scale
    return coords.astype(np.float64)


def cluster_boundary_95(coords: np.ndarray, indices: np.ndarray) -> dict[str, Any] | None:
    if indices.size < 3:
        return None
    points = coords[indices]
    center = points.mean(axis=0)
    covariance = np.cov(points, rowvar=False)
    if covariance.shape != (2, 2) or not np.isfinite(covariance).all():
        return None
    covariance = covariance + np.eye(2) * 1e-9
    inverse = np.linalg.pinv(covariance)
    diff = points - center
    distances = np.einsum("ij,jk,ik->i", diff, inverse, diff)
    threshold = max(float(np.percentile(distances, 95)), 1e-9)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = np.maximum(eigenvalues[order], 1e-9)
    eigenvectors = eigenvectors[:, order]
    angle = math.degrees(math.atan2(float(eigenvectors[1, 0]), float(eigenvectors[0, 0])))
    return {
        "method": "mahalanobis_percentile_95",
        "center": {"x": round(float(center[0]), 6), "y": round(float(center[1]), 6)},
        "width": round(float(2 * math.sqrt(threshold * eigenvalues[0])), 6),
        "height": round(float(2 * math.sqrt(threshold * eigenvalues[1])), 6),
        "angle_degrees": round(float(angle), 6),
    }


def sorted_counter(counter: Counter[str | None]) -> dict[str, int]:
    return {
        str(key if key is not None else "未标注"): int(value)
        for key, value in sorted(counter.items(), key=lambda item: (-item[1], str(item[0])))
    }


def representative_objects(
    objects: list[ObjectRecord],
    labels: np.ndarray,
    embedding: np.ndarray,
    cluster_id: int,
    limit: int,
) -> list[dict[str, Any]]:
    indices = np.flatnonzero(labels == cluster_id)
    if indices.size == 0:
        return []
    centroid = embedding[indices].mean(axis=0)
    distances = np.linalg.norm(embedding[indices] - centroid, axis=1)
    ordered = indices[np.argsort(distances)[:limit]]
    return [
        {
            "id": objects[index].id,
            "name": objects[index].name,
            "type": objects[index].type,
            "background": objects[index].background,
            "description": truncate_text(objects[index].description, 80),
        }
        for index in ordered.tolist()
    ]


def summarize_clusters(
    objects: list[ObjectRecord],
    labels: np.ndarray,
    embedding: np.ndarray,
    coords: np.ndarray,
) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for cluster_id in sorted(set(int(label) for label in labels.tolist())):
        indices = np.flatnonzero(labels == cluster_id)
        cluster_objects = [objects[index] for index in indices.tolist()]
        type_counts = Counter(obj.type for obj in cluster_objects)
        background_counts = Counter(obj.background for obj in cluster_objects)
        top_objects = representative_objects(objects, labels, embedding, cluster_id, 30)
        center = coords[indices].mean(axis=0)
        summaries.append(
            {
                "cluster_id": int(cluster_id),
                "object_count": int(indices.size),
                "type_counts": sorted_counter(type_counts),
                "background_counts": sorted_counter(background_counts),
                "center": {"x": round(float(center[0]), 6), "y": round(float(center[1]), 6)},
                "boundary_95": cluster_boundary_95(coords, indices),
                "top_objects": top_objects,
                "reuse_signature": cluster_reuse_signature(top_objects),
            }
        )
    return summaries


def cluster_reuse_signature(top_objects: list[dict[str, Any]]) -> list[str]:
    tokens: list[str] = []
    for item in top_objects[:30]:
        tokens.append(f"id:{item['id']}")
        tokens.append(f"name:{item['name']}")
    return tokens


def jaccard(left: list[str], right: list[str]) -> float:
    left_set = set(left)
    right_set = set(right)
    if not left_set or not right_set:
        return 0.0
    return len(left_set & right_set) / len(left_set | right_set)


def reusable_labels(
    summaries: list[dict[str, Any]],
    previous: dict[str, Any] | None,
    force_refresh: bool,
) -> dict[int, dict[str, Any]]:
    if previous is None or force_refresh:
        return {}
    old_parameters = previous.get("parameters") or {}
    if old_parameters.get("schema_version") != SCHEMA_VERSION or old_parameters.get("feature_version") != FEATURE_VERSION:
        return {}
    old_clusters = previous.get("clusters")
    if not isinstance(old_clusters, list):
        return {}
    labels: dict[int, dict[str, Any]] = {}
    for summary in summaries:
        best_cluster: dict[str, Any] | None = None
        best_score = 0.0
        for old_cluster in old_clusters:
            if not isinstance(old_cluster, dict):
                continue
            score = jaccard(summary.get("reuse_signature", []), old_cluster.get("reuse_signature", []))
            if score > best_score:
                best_score = score
                best_cluster = old_cluster
        if best_cluster is None or best_score < REUSE_JACCARD_THRESHOLD:
            continue
        label = str(best_cluster.get("label") or "").strip()
        if not label:
            continue
        cluster_id = int(summary["cluster_id"])
        labels[cluster_id] = {
            "label": label,
            "description": str(best_cluster.get("description") or ""),
            "keywords": list(best_cluster.get("keywords") or []),
            "label_source": "reuse",
            "reused_from_cluster_id": int(best_cluster.get("cluster_id", -1)),
            "reuse_score": round(best_score, 4),
        }
    return labels


def require_llm_config() -> tuple[str, str, str]:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is required because cluster labels must come from a real LLM.")
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    model = os.getenv("HEROCRAFT_LLM_MODEL", "deepseek-v4-pro").strip() or "deepseek-v4-pro"
    return api_key, base_url, model


def llm_cluster_payload(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    clusters = []
    for summary in summaries:
        clusters.append(
            {
                "cluster_id": summary["cluster_id"],
                "object_count": summary["object_count"],
                "type_counts": summary["type_counts"],
                "background_counts": summary["background_counts"],
                "representative_objects": summary["top_objects"][:14],
            }
        )
    return {
        "task": "HeroCraft 对象聚类标签生成",
        "requirements": [
            "只返回严格 JSON。",
            "为每个聚类生成适合 matplotlib 图中展示的简洁中文标签。",
            "label 尽量使用 2 到 8 个中文字符。",
            "不要编造代表对象无法支持的对象名称。",
            "优先使用语义主题，不要使用 其他、综合 这类过于泛泛的标签。",
            "description 和 keywords 也必须使用简体中文。",
            "除 JSON 字段名、数字和必要缩写外，所有自然语言必须使用简体中文。",
        ],
        "clusters": clusters,
        "schema": {
            "items": [
                {
                    "cluster_id": "数字",
                    "label": "2 到 8 个简体中文字符",
                    "description": "简短的简体中文短语",
                    "keywords": ["简体中文关键词"],
                }
            ]
        },
    }


def parse_llm_items(content: str, expected_ids: set[int]) -> dict[int, dict[str, Any]]:
    payload = json.loads(content)
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = payload.get("items") or payload.get("clusters") or payload.get("labels") or []
    else:
        raise ValueError("LLM response must be a JSON object with items or a JSON list.")
    if not isinstance(items, list):
        raise ValueError("LLM response field items must be a list.")
    labels: dict[int, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        cluster_id = int(item.get("cluster_id"))
        if cluster_id not in expected_ids:
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            raise ValueError(f"LLM returned an empty label for cluster {cluster_id}.")
        keywords = item.get("keywords") or []
        if not isinstance(keywords, list):
            keywords = [str(keywords)]
        labels[cluster_id] = {
            "label": label[:16],
            "description": str(item.get("description") or "").strip(),
            "keywords": [str(keyword).strip() for keyword in keywords if str(keyword).strip()][:8],
            "label_source": "llm",
        }
    missing = expected_ids - set(labels)
    if missing:
        raise ValueError(f"LLM response missed cluster ids: {sorted(missing)}")
    return labels


def call_llm_for_batch(summaries: list[dict[str, Any]], api_key: str, base_url: str, model: str) -> dict[int, dict[str, Any]]:
    expected_ids = {int(summary["cluster_id"]) for summary in summaries}
    prompt = json.dumps(llm_cluster_payload(summaries), ensure_ascii=False)
    last_error: BaseException | None = None
    for attempt in range(1, 4):
        usage = None
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=90) as client:
                response = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "你是中文游戏数据集的严格 JSON 分类助手。只返回严格 JSON；除字段名、数字和必要缩写外，所有自然语言必须使用简体中文。"},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
            response_payload = response.json()
            usage = parse_llm_usage(response_payload)
            content = response_payload["choices"][0]["message"]["content"]
            labels = parse_llm_items(content, expected_ids)
            record_llm_usage(
                feature="object_cluster_labels",
                model=model,
                status="success",
                source="tool",
                attempt=attempt,
                usage=usage,
                latency_ms=int((time.perf_counter() - started) * 1000),
                context={"cluster_ids": sorted(expected_ids), "batch_size": len(summaries)},
            )
            return labels
        except (httpx.HTTPError, KeyError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            record_llm_usage(
                feature="object_cluster_labels",
                model=model,
                status="validation_error" if isinstance(exc, (KeyError, json.JSONDecodeError, ValueError)) else "error",
                source="tool",
                attempt=attempt,
                usage=usage,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error_type=type(exc).__name__,
                error_message=str(exc),
                context={"cluster_ids": sorted(expected_ids), "batch_size": len(summaries)},
            )
            print(f"LLM labeling attempt {attempt} failed for clusters {sorted(expected_ids)}: {exc}", file=sys.stderr)
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"LLM labeling failed after retries: {last_error}")


def label_missing_clusters(
    summaries: list[dict[str, Any]],
    existing_labels: dict[int, dict[str, Any]],
    batch_size: int,
) -> dict[int, dict[str, Any]]:
    missing = [summary for summary in summaries if int(summary["cluster_id"]) not in existing_labels]
    if not missing:
        return existing_labels
    api_key, base_url, model = require_llm_config()
    labels = dict(existing_labels)
    batch_size = max(1, batch_size)
    for start in range(0, len(missing), batch_size):
        batch = missing[start : start + batch_size]
        print(f"Labeling clusters {start + 1}-{min(start + batch_size, len(missing))} of {len(missing)} with LLM...")
        labels.update(call_llm_for_batch(batch, api_key, base_url, model))
    return labels


def attach_labels(summaries: list[dict[str, Any]], labels: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    for summary in summaries:
        cluster_id = int(summary["cluster_id"])
        label = labels.get(cluster_id)
        if label is None:
            raise RuntimeError(f"Missing label for cluster {cluster_id}.")
        clusters.append({**summary, **label})
    return clusters


def refresh_existing_labels(clusters: list[dict[str, Any]], batch_size: int) -> list[dict[str, Any]]:
    summaries = [
        {
            "cluster_id": int(cluster["cluster_id"]),
            "object_count": int(cluster["object_count"]),
            "type_counts": cluster.get("type_counts", {}),
            "background_counts": cluster.get("background_counts", {}),
            "top_objects": cluster.get("top_objects", []),
        }
        for cluster in clusters
    ]
    labels = label_missing_clusters(summaries, {}, batch_size)
    refreshed = []
    for cluster in clusters:
        cluster_id = int(cluster["cluster_id"])
        keep = dict(cluster)
        keep.update(labels[cluster_id])
        keep.pop("reused_from_cluster_id", None)
        keep.pop("reuse_score", None)
        refreshed.append(keep)
    return refreshed


def build_points(objects: list[ObjectRecord], labels: np.ndarray, coords: np.ndarray) -> list[dict[str, Any]]:
    points = []
    for index, obj in enumerate(objects):
        points.append(
            {
                "object_id": obj.id,
                "name": obj.name,
                "type": obj.type,
                "background": obj.background,
                "is_banned": obj.is_banned,
                "cluster_id": int(labels[index]),
                "x": round(float(coords[index, 0]), 6),
                "y": round(float(coords[index, 1]), 6),
            }
        )
    return points


def build_analysis(
    args: argparse.Namespace,
    database_url: str,
    objects: list[ObjectRecord],
    recipes: list[RecipeRecord],
    fingerprint: dict[str, Any],
    signature: str,
    previous: dict[str, Any] | None,
) -> dict[str, Any]:
    print(f"Building features for {len(objects)} objects and {len(recipes)} successful recipes...")
    matrix = build_feature_matrix(objects, recipes)
    embedding, raw_embedding = reduce_features(matrix, args.random_state)
    labels, selected_k, k_scores = fit_kmeans(embedding, args)
    coords = project_to_2d(raw_embedding)
    summaries = summarize_clusters(objects, labels, embedding, coords)
    existing_labels = reusable_labels(summaries, previous, args.force_refresh_labels)
    if existing_labels:
        print(f"Reused {len(existing_labels)} cluster labels from previous analysis.")
    all_labels = label_missing_clusters(summaries, existing_labels, args.llm_batch_size)
    clusters = attach_labels(summaries, all_labels)
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database_url": redact_database_url(database_url),
        "database_fingerprint": fingerprint,
        "parameters": key_parameters(args),
        "analysis_signature": signature,
        "reused_from": str(args.reuse_from) if previous else None,
        "selected_k": selected_k,
        "k_scores": k_scores,
        "object_count": len(objects),
        "successful_recipe_count": len(recipes),
        "clusters": clusters,
        "points": build_points(objects, labels, coords),
    }


def exact_reuse_analysis(
    args: argparse.Namespace,
    database_url: str,
    fingerprint: dict[str, Any],
    signature: str,
    previous: dict[str, Any],
) -> dict[str, Any]:
    analysis = dict(previous)
    analysis["created_at"] = datetime.now(timezone.utc).isoformat()
    analysis["database_url"] = redact_database_url(database_url)
    analysis["database_fingerprint"] = fingerprint
    analysis["parameters"] = key_parameters(args)
    analysis["analysis_signature"] = signature
    analysis["reused_from"] = str(args.reuse_from)
    if args.force_refresh_labels:
        print("Exact reuse matched; refreshing labels with LLM as requested.")
        analysis["clusters"] = refresh_existing_labels(list(analysis.get("clusters", [])), args.llm_batch_size)
    else:
        print("Exact reuse matched; reusing points, clusters, and labels without LLM calls.")
    return analysis


def configure_fonts() -> font_manager.FontProperties | None:
    for font_file in CJK_FONT_FILES:
        path = Path(font_file)
        if path.exists():
            font_manager.fontManager.addfont(str(path))
            prop = font_manager.FontProperties(fname=str(path))
            plt.rcParams["font.sans-serif"] = [prop.get_name(), "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return prop
    available = {font.name for font in font_manager.fontManager.ttflist}
    candidates = [
        "Noto Sans CJK SC",
        "Noto Sans CJK JP",
        "Source Han Sans SC",
        "WenQuanYi Zen Hei",
        "SimHei",
        "Microsoft YaHei",
        "Arial Unicode MS",
        "DejaVu Sans",
    ]
    chosen = [font for font in candidates if font in available]
    if chosen:
        plt.rcParams["font.sans-serif"] = chosen
    plt.rcParams["axes.unicode_minus"] = False
    return font_manager.FontProperties(family=chosen[0]) if chosen else None


def color_for_cluster(cluster_id: int, cluster_count: int):
    if cluster_count <= 20:
        cmap = plt.get_cmap("tab20", max(cluster_count, 1))
    else:
        cmap = plt.get_cmap("hsv", max(cluster_count, 1))
    return cmap(cluster_id % max(cluster_count, 1))


def draw_cluster_boundary(ax: Any, cluster: dict[str, Any], color: Any) -> None:
    boundary = cluster.get("boundary_95")
    if not isinstance(boundary, dict):
        return
    center = boundary.get("center") or {}
    width = float(boundary.get("width") or 0.0)
    height = float(boundary.get("height") or 0.0)
    if width <= 0 or height <= 0:
        return
    ellipse = Ellipse(
        xy=(float(center.get("x", 0.0)), float(center.get("y", 0.0))),
        width=width,
        height=height,
        angle=float(boundary.get("angle_degrees") or 0.0),
        facecolor="none",
        edgecolor=color,
        linewidth=1.35,
        alpha=0.78,
        zorder=3,
    )
    ax.add_patch(ellipse)


def render_plot(analysis: dict[str, Any], output_path: Path, figure_width: float, figure_height: float, dpi: int) -> None:
    cjk_font = configure_fonts()
    points = analysis.get("points", [])
    clusters = analysis.get("clusters", [])
    if not points:
        raise ValueError("Analysis has no points to render.")
    cluster_count = max(1, len(clusters))
    fig, ax = plt.subplots(figsize=(figure_width, figure_height), dpi=dpi)
    colors: dict[int, Any] = {}
    for cluster in clusters:
        cluster_id = int(cluster["cluster_id"])
        color = color_for_cluster(cluster_id, cluster_count)
        colors[cluster_id] = color
        cluster_points = [point for point in points if int(point["cluster_id"]) == cluster_id]
        if not cluster_points:
            continue
        xs = [float(point["x"]) for point in cluster_points]
        ys = [float(point["y"]) for point in cluster_points]
        ax.scatter(
            xs,
            ys,
            s=7,
            alpha=0.58,
            color=color,
            linewidths=0,
            label=str(cluster.get("label") or cluster_id),
            zorder=2,
        )
    for cluster in clusters:
        cluster_id = int(cluster["cluster_id"])
        draw_cluster_boundary(ax, cluster, colors.get(cluster_id, color_for_cluster(cluster_id, cluster_count)))
    for cluster in clusters:
        center = cluster.get("center") or {}
        label = str(cluster.get("label") or cluster.get("cluster_id"))
        ax.text(
            float(center.get("x", 0.0)),
            float(center.get("y", 0.0)),
            label,
            fontsize=9,
            fontproperties=cjk_font,
            ha="center",
            va="center",
            bbox={"boxstyle": "round,pad=0.22", "facecolor": "white", "edgecolor": "none", "alpha": 0.72},
            zorder=5,
        )
    ax.set_title(
        f"HeroCraft 物品聚类图 · {analysis.get('object_count', len(points))} objects · {cluster_count} clusters · 95% 边界",
        fontsize=14,
        fontproperties=cjk_font,
    )
    ax.set_xlabel("SVD-1")
    ax.set_ylabel("SVD-2")
    ax.grid(True, color="#d0d7de", linewidth=0.5, alpha=0.55)
    ax.margins(0.04)
    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)


def write_outputs(analysis: dict[str, Any], args: argparse.Namespace) -> tuple[Path, Path]:
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = args.output_dir / f"object_clusters_{stamp}.json"
    png_path = args.output_dir / f"object_clusters_{stamp}.png"
    json_path.write_text(json.dumps(analysis, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    render_plot(analysis, png_path, args.figure_width, args.figure_height, args.dpi)
    latest_json = args.output_dir / "object_clusters_latest.json"
    latest_png = args.output_dir / "object_clusters_latest.png"
    shutil.copyfile(json_path, latest_json)
    shutil.copyfile(png_path, latest_png)
    return json_path, png_path


def main() -> int:
    load_dotenv(ROOT / ".env")
    args = parse_args()
    database_url = database_url_from_args(args)
    objects, recipes = load_records(database_url)
    if len(objects) < 2:
        raise RuntimeError("At least two objects are required for clustering.")
    fingerprint = input_fingerprint(objects, recipes)
    parameters = key_parameters(args)
    signature = analysis_signature(fingerprint, parameters)
    previous = load_previous(args.reuse_from)
    if exact_reuse_available(previous, signature):
        assert previous is not None
        analysis = exact_reuse_analysis(args, database_url, fingerprint, signature, previous)
    else:
        analysis = build_analysis(args, database_url, objects, recipes, fingerprint, signature, previous)
    json_path, png_path = write_outputs(analysis, args)
    print(f"Wrote JSON: {json_path}")
    print(f"Wrote PNG:  {png_path}")
    print(f"Latest JSON: {args.output_dir / 'object_clusters_latest.json'}")
    print(f"Latest PNG:  {args.output_dir / 'object_clusters_latest.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
