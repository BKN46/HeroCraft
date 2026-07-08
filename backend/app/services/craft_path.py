from __future__ import annotations

import heapq
import time
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import GameObject, Recipe
from .bootstrap import INITIAL_OBJECTS


@dataclass(frozen=True)
class CraftPathRecipe:
    id: int
    operation: str
    ingredient_a_id: int
    ingredient_b_id: int
    result_object_id: int


@dataclass(frozen=True)
class CraftPathStep:
    step: int
    recipe_id: int
    operation: str
    ingredient_a_id: int
    ingredient_b_id: int
    result_object_id: int


@dataclass
class CraftPathTreeNode:
    object_id: int
    recipe: CraftPathRecipe | None = None
    ingredient_a: CraftPathTreeNode | None = None
    ingredient_b: CraftPathTreeNode | None = None
    is_base: bool = False


@dataclass
class CraftPathResult:
    target_object_id: int
    reachable: bool
    elapsed_ms: float
    tree_step_count: int
    unique_step_count: int
    scanned_recipe_count: int
    base_object_ids: list[int]
    steps: list[CraftPathStep]
    tree: CraftPathTreeNode | None


def _base_object_ids(db: Session) -> list[int]:
    names = [item["name"] for item in INITIAL_OBJECTS]
    rows = db.execute(
        select(GameObject.id, GameObject.name).where(GameObject.type == "element", GameObject.name.in_(names))
    ).all()
    ids_by_name = {name: object_id for object_id, name in rows}
    return [ids_by_name[name] for name in names if name in ids_by_name]


def _successful_recipes(db: Session) -> list[CraftPathRecipe]:
    rows = db.execute(
        select(
            Recipe.id,
            Recipe.operation,
            Recipe.ingredient_a_id,
            Recipe.ingredient_b_id,
            Recipe.result_object_id,
        )
        .where(Recipe.failed.is_(False), Recipe.result_object_id.is_not(None))
        .order_by(Recipe.id.asc())
    ).all()
    return [
        CraftPathRecipe(
            id=recipe_id,
            operation=operation if operation in {"add", "subtract"} else "add",
            ingredient_a_id=ingredient_a_id,
            ingredient_b_id=ingredient_b_id,
            result_object_id=result_object_id,
        )
        for recipe_id, operation, ingredient_a_id, ingredient_b_id, result_object_id in rows
        if result_object_id is not None
    ]


def _candidate_cost(recipe: CraftPathRecipe, costs: dict[int, int]) -> int | None:
    a_cost = costs.get(recipe.ingredient_a_id)
    b_cost = costs.get(recipe.ingredient_b_id)
    if a_cost is None or b_cost is None:
        return None
    if recipe.ingredient_a_id == recipe.ingredient_b_id:
        return a_cost + 1
    return a_cost + b_cost + 1


def _build_tree(
    object_id: int,
    parents: dict[int, CraftPathRecipe],
    base_ids: set[int],
) -> CraftPathTreeNode:
    recipe = parents.get(object_id)
    if recipe is None:
        return CraftPathTreeNode(object_id=object_id, is_base=object_id in base_ids)
    ingredient_a = _build_tree(recipe.ingredient_a_id, parents, base_ids)
    ingredient_b = ingredient_a if recipe.ingredient_a_id == recipe.ingredient_b_id else _build_tree(recipe.ingredient_b_id, parents, base_ids)
    return CraftPathTreeNode(
        object_id=object_id,
        recipe=recipe,
        ingredient_a=ingredient_a,
        ingredient_b=ingredient_b,
        is_base=False,
    )


def _collect_steps(tree: CraftPathTreeNode | None) -> list[CraftPathStep]:
    if tree is None:
        return []
    steps: list[CraftPathStep] = []
    seen_recipe_ids: set[int] = set()

    def visit(node: CraftPathTreeNode) -> None:
        if node.recipe is None:
            return
        if node.ingredient_a is not None:
            visit(node.ingredient_a)
        if node.ingredient_b is not None:
            visit(node.ingredient_b)
        if node.recipe.id in seen_recipe_ids:
            return
        seen_recipe_ids.add(node.recipe.id)
        steps.append(
            CraftPathStep(
                step=len(steps) + 1,
                recipe_id=node.recipe.id,
                operation=node.recipe.operation,
                ingredient_a_id=node.recipe.ingredient_a_id,
                ingredient_b_id=node.recipe.ingredient_b_id,
                result_object_id=node.recipe.result_object_id,
            )
        )

    visit(tree)
    return steps


def shortest_craft_path(db: Session, target_object_id: int) -> CraftPathResult:
    started = time.perf_counter()
    base_object_ids = _base_object_ids(db)
    base_id_set = set(base_object_ids)
    recipes = _successful_recipes(db)
    scanned_recipe_count = len(recipes)

    if target_object_id in base_id_set:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        return CraftPathResult(
            target_object_id=target_object_id,
            reachable=True,
            elapsed_ms=elapsed_ms,
            tree_step_count=0,
            unique_step_count=0,
            scanned_recipe_count=scanned_recipe_count,
            base_object_ids=base_object_ids,
            steps=[],
            tree=CraftPathTreeNode(object_id=target_object_id, is_base=True),
        )

    recipes_by_ingredient: dict[int, list[CraftPathRecipe]] = defaultdict(list)
    for recipe in recipes:
        recipes_by_ingredient[recipe.ingredient_a_id].append(recipe)
        if recipe.ingredient_b_id != recipe.ingredient_a_id:
            recipes_by_ingredient[recipe.ingredient_b_id].append(recipe)

    costs: dict[int, int] = {object_id: 0 for object_id in base_object_ids}
    parents: dict[int, CraftPathRecipe] = {}
    heap: list[tuple[int, int]] = [(0, object_id) for object_id in base_object_ids]
    heapq.heapify(heap)

    while heap:
        current_cost, object_id = heapq.heappop(heap)
        if current_cost != costs.get(object_id):
            continue
        if object_id == target_object_id:
            break
        for recipe in recipes_by_ingredient.get(object_id, []):
            candidate = _candidate_cost(recipe, costs)
            if candidate is None:
                continue
            existing = costs.get(recipe.result_object_id)
            existing_parent = parents.get(recipe.result_object_id)
            if existing is None or candidate < existing or (
                candidate == existing and existing_parent is not None and recipe.id < existing_parent.id
            ):
                costs[recipe.result_object_id] = candidate
                parents[recipe.result_object_id] = recipe
                heapq.heappush(heap, (candidate, recipe.result_object_id))

    reachable = target_object_id in costs
    tree = _build_tree(target_object_id, parents, base_id_set) if reachable else None
    steps = _collect_steps(tree)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    return CraftPathResult(
        target_object_id=target_object_id,
        reachable=reachable,
        elapsed_ms=elapsed_ms,
        tree_step_count=costs.get(target_object_id, 0) if reachable else 0,
        unique_step_count=len(steps),
        scanned_recipe_count=scanned_recipe_count,
        base_object_ids=base_object_ids,
        steps=steps,
        tree=tree,
    )
