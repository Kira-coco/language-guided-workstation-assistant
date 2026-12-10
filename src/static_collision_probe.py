"""Read-only PhysX ray evidence for the L03 whiteboard's two positions.

Call only after physics has stepped; this does not move geometry or step the
simulation. A pair of ray probes is evidence of collider placement, not proof
that an entire navigation route is collision-free.
"""

PANEL = '/World/ObstacleBlocker/WhiteboardPanel'


def probe_whiteboard():
    import carb
    from omni.physx import get_physx_scene_query_interface
    query = get_physx_scene_query_interface()

    def cast(origin_x):
        hits = []
        def collect(hit):
            hits.append({'collision': str(hit.collision), 'rigid_body': str(hit.rigid_body),
                         'distance_m': float(hit.distance),
                         'position': [float(v) for v in hit.position]})
            return True
        query.raycast_all(carb.Float3(origin_x, -1.0, 1.1), carb.Float3(1., 0., 0.), .6, collect)
        hits.sort(key=lambda value: value['distance_m'])
        raw = query.raycast_closest(carb.Float3(origin_x, -1.0, 1.1), carb.Float3(1., 0., 0.), .6)
        closest = {}
        for key, value in raw.items():
            if key in ('position', 'normal'):
                closest[key] = [float(v) for v in value]
            elif isinstance(value, (bool, int, float, str)) or value is None:
                closest[key] = value
            else:
                closest[key] = str(value)
        return {'origin': [origin_x, -1.0, 1.1], 'direction': [1., 0., 0.],
                'distance_m': .6, 'hits': hits, 'closest_raw_hit': closest,
                'whiteboard_panel_hit': any(x['collision'] == PANEL for x in hits)}

    return {'original_position': cast(-.3), 'cleared_position': cast(3.1)}


def verify_relocation(before, after):
    """Both rays must establish the change; ambiguity is a failed check."""
    return bool(before['original_position']['whiteboard_panel_hit'] and
                not before['cleared_position']['whiteboard_panel_hit'] and
                not after['original_position']['whiteboard_panel_hit'] and
                after['cleared_position']['whiteboard_panel_hit'])
