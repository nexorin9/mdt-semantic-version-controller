"""DAG Builder and Topological Sort for MDT Version Chain"""

from typing import Optional

from .models import DAGNode, OpinionVersion


def build_dag(versions: list[OpinionVersion]) -> dict[str, DAGNode]:
    """从版本列表构建DAG

    Args:
        versions: OpinionVersion 列表

    Returns:
        dict[str, DAGNode]: version_id -> DAGNode 的映射
    """
    dag = {}

    # 初始化所有节点
    for version in versions:
        if version.version_id not in dag:
            dag[version.version_id] = DAGNode(
                node_id=version.version_id,
                version_id=version.version_id,
            )

    # 构建父子关系
    for version in versions:
        node = dag[version.version_id]

        # 设置 is_dangling：被引用后又有新版本则为悬空
        # 如果有子版本且被引用，标记为悬空
        if version.is_referenced() and len(node.children) > 0:
            node.is_dangling = True

    # 第二次遍历：处理 parent_version_id 建立父子关系
    for version in versions:
        node = dag[version.version_id]

        if version.parent_version_id:
            parent_id = version.parent_version_id
            # 确保父节点存在
            if parent_id not in dag:
                dag[parent_id] = DAGNode(
                    node_id=parent_id,
                    version_id=parent_id,
                )
            # 添加父子关系
            node.add_parent(parent_id)
            dag[parent_id].add_child(version.version_id)

    # 更新悬空状态：如果一个版本被引用，但它的父版本又有新的子版本，则原版本悬空
    for version in versions:
        if version.is_referenced():
            node = dag[version.version_id]
            # 如果有子版本，说明有新版本替代了它
            if len(node.children) > 0:
                node.is_dangling = True

    return dag


def topological_sort(dag: dict[str, DAGNode]) -> list[str]:
    """对DAG进行拓扑排序（按时间顺序）

    使用Kahn算法进行拓扑排序。

    Args:
        dag: DAG节点字典

    Returns:
        list[str]: 版本ID列表，按拓扑序排列

    Raises:
        ValueError: 如果图中存在环
    """
    # 计算入度
    in_degree = {node_id: 0 for node_id in dag}
    for node_id, node in dag.items():
        for parent_id in node.parents:
            in_degree[node_id] += 1

    # 入度为0的节点队列
    queue = [node_id for node_id, degree in in_degree.items() if degree == 0]
    result = []

    while queue:
        # 按时间戳排序（队列中的节点按版本创建时间排序）
        queue.sort(key=lambda x: dag[x].version_id)
        node_id = queue.pop(0)
        result.append(node_id)

        # 减少子节点的入度
        for child_id in dag[node_id].children:
            in_degree[child_id] -= 1
            if in_degree[child_id] == 0:
                queue.append(child_id)

    # 检查是否有环
    if len(result) != len(dag):
        raise ValueError("图中存在环，无法进行拓扑排序")

    return result


def find_ancestors(version_id: str, dag: dict[str, DAGNode]) -> list[str]:
    """查找某版本的所有祖先版本

    Args:
        version_id: 版本ID
        dag: DAG节点字典

    Returns:
        list[str]: 祖先版本ID列表（按拓扑序，从根到父）
    """
    if version_id not in dag:
        return []

    ancestors = []
    visited = set()
    queue = [version_id]

    while queue:
        current = queue.pop(0)
        if current in visited:
            continue
        visited.add(current)

        node = dag[current]
        for parent_id in node.parents:
            if parent_id not in visited:
                ancestors.append(parent_id)
                queue.append(parent_id)

    return ancestors


def find_descendants(version_id: str, dag: dict[str, DAGNode]) -> list[str]:
    """查找某版本的所有后代版本

    Args:
        version_id: 版本ID
        dag: DAG节点字典

    Returns:
        list[str]: 后代版本ID列表
    """
    if version_id not in dag:
        return []

    descendants = []
    visited = set()
    queue = [version_id]

    while queue:
        current = queue.pop(0)
        if current in visited:
            continue
        visited.add(current)

        node = dag[current]
        for child_id in node.children:
            if child_id not in visited:
                descendants.append(child_id)
                queue.append(child_id)

    return descendants


def get_version_path(
    version_id_from: str, version_id_to: str, dag: dict[str, DAGNode]
) -> Optional[list[str]]:
    """查找两个版本之间的路径

    使用BFS查找从 version_id_from 到 version_id_to 的最短路径。

    Args:
        version_id_from: 起始版本ID
        version_id_to: 目标版本ID
        dag: DAG节点字典

    Returns:
        Optional[list[str]]: 路径版本ID列表（包含起点和终点），
                              如果不存在路径则返回 None
    """
    if version_id_from not in dag or version_id_to not in dag:
        return None

    if version_id_from == version_id_to:
        return [version_id_from]

    # BFS 查找路径
    visited = {version_id_from}
    queue = [(version_id_from, [version_id_from])]

    while queue:
        current, path = queue.pop(0)

        if current == version_id_to:
            return path

        node = dag[current]
        for child_id in node.children:
            if child_id not in visited:
                visited.add(child_id)
                queue.append((child_id, path + [child_id]))

    return None


def mark_dangling_versions(dag: dict[str, DAGNode]) -> dict[str, DAGNode]:
    """标记所有悬空版本

    一个版本被标记为悬空的条件：
    1. 被某决策引用
    2. 存在后续版本（子版本）

    Args:
        dag: DAG节点字典

    Returns:
        dict[str, DAGNode]: 更新后的DAG
    """
    for node_id, node in dag.items():
        # 如果有子版本（说明有新版本替代了它），且被引用过，则为悬空
        if len(node.children) > 0:
            node.is_dangling = True

    return dag