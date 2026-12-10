"""Filter only the measured overlap between permanently fixed robot mounts."""

from collections import deque
from pxr import Sdf, Usd, UsdPhysics

_BASE = "/World/OfficialRobot/base_link"
_PANDA = "/World/OfficialRobot/panda_link0"
_ROOT = "/World/OfficialRobot"


def _collision_states(stage, root_path):
    root = stage.GetPrimAtPath(root_path)
    if not root or not root.HasAPI(UsdPhysics.RigidBodyAPI):
        raise RuntimeError("Missing rigid body: " + root_path)
    states = []
    for prim in Usd.PrimRange(root, Usd.TraverseInstanceProxies()):
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            attr = UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr()
            if attr.ValueMightBeTimeVarying() or attr.Get() is not True:
                raise RuntimeError("Collider is disabled or time-varying: " + str(prim.GetPath()))
            states.append({"path": str(prim.GetPath()), "collision_enabled": True})
    if not states:
        raise RuntimeError("No collision shapes found under " + root_path)
    return states


def _fixed_path(stage):
    graph = {}
    for prim in stage.Traverse():
        path = str(prim.GetPath())
        if not (path == _ROOT or path.startswith(_ROOT + "/")) or not prim.IsA(UsdPhysics.FixedJoint):
            continue
        joint = UsdPhysics.FixedJoint(prim)
        enabled = joint.GetJointEnabledAttr()
        if enabled.ValueMightBeTimeVarying() or enabled.Get() is not True:
            continue
        body0 = joint.GetBody0Rel().GetTargets()
        body1 = joint.GetBody1Rel().GetTargets()
        if len(body0) != 1 or len(body1) != 1:
            continue
        a, b = str(body0[0]), str(body1[0])
        # A graph edge is valid only for two actual rigid bodies in this robot.
        if any(not (x.startswith(_ROOT + "/") and stage.GetPrimAtPath(x)
                       and stage.GetPrimAtPath(x).HasAPI(UsdPhysics.RigidBodyAPI)) for x in (a, b)):
            continue
        proof = {"joint": path, "body0": a, "body1": b, "joint_enabled": True}
        graph.setdefault(a, []).append((b, proof))
        graph.setdefault(b, []).append((a, proof))
    queue = deque([(_BASE, [])])
    visited = {_BASE}
    while queue:
        body, joints = queue.popleft()
        if body == _PANDA:
            return joints
        for neighbour, proof in graph.get(body, []):
            if neighbour not in visited:
                visited.add(neighbour)
                queue.append((neighbour, joints + [proof]))
    raise RuntimeError("No enabled, time-invariant fixed-joint path connects the measured mount pair")


def configure_fixed_mount_filter(stage):
    """Add one body-pair filter after proving fixed connectivity and colliders.

    Run before physics initialization/reset. Existing filtered-pair targets are
    preserved. The returned evidence records the joint chain and collider flags.
    """
    before = {path: _collision_states(stage, path) for path in (_BASE, _PANDA)}
    joints = _fixed_path(stage)
    base = stage.GetPrimAtPath(_BASE)
    api = UsdPhysics.FilteredPairsAPI.Apply(base)
    if not api:
        raise RuntimeError("Could not apply FilteredPairsAPI to " + _BASE)
    rel = api.CreateFilteredPairsRel()
    previous = [str(p) for p in rel.GetTargets()]
    target = Sdf.Path(_PANDA)
    if target not in rel.GetTargets() and not rel.AddTarget(target):
        raise RuntimeError("Could not add mount pair filter")
    targets = [str(p) for p in rel.GetTargets()]
    if _PANDA not in targets or not set(previous).issubset(targets):
        raise RuntimeError("Filtered-pair relationship did not preserve its targets")
    after = {path: _collision_states(stage, path) for path in (_BASE, _PANDA)}
    if before != after:
        raise RuntimeError("Collider states changed while adding the mount pair filter")
    return {"filtered_body0": _BASE, "filtered_body1": _PANDA,
            "fixed_joint_path": joints, "colliders": after,
            "previous_targets": previous, "current_targets": targets}
