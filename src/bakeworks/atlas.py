"""Destination-only UV packing, measured in final texture pixels."""
import math
import bpy
import numpy as np


def coordinates(mesh):
    uv = np.empty((len(mesh.loops), 2), dtype=np.float32)
    mesh.uv_layers.active.data.foreach_get('uv', uv.ravel())
    return uv


def face_charts(mesh,split_normals=False):
    """Connected UV charts, optionally separated at shading-normal boundaries."""
    uv = coordinates(mesh)
    if not np.isfinite(uv).all() or np.any(uv < -1e-6) or np.any(uv > 1+1e-6):
        raise RuntimeError('UV packing produced invalid coordinates outside the atlas. No textures were baked.')
    parent = list(range(len(mesh.polygons)))
    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index
    edges = {}
    for polygon in mesh.polygons:
        loops = list(polygon.loop_indices)
        for index, a in enumerate(loops):
            b = loops[(index+1) % len(loops)]
            if mesh.loops[a].vertex_index > mesh.loops[b].vertex_index:
                a, b = b, a
            # edge_index belongs to the original polygon edge, not the reordered loop.
            key = (mesh.loops[loops[index]].edge_index, *uv[a], *uv[b])
            if key in edges:
                other,oa,ob=edges[key]
                continuous=not split_normals or (not mesh.edges[mesh.loops[loops[index]].edge_index].use_edge_sharp and
                    mesh.corner_normals[a].vector.dot(mesh.corner_normals[oa].vector)>.99999 and
                    mesh.corner_normals[b].vector.dot(mesh.corner_normals[ob].vector)>.99999)
                if continuous:parent[root(polygon.index)] = root(other)
            else:
                edges[key] = (polygon.index,a,b)
    return np.array([root(p.index) for p in mesh.polygons],dtype=np.int32)


def measure(mesh, resolution):
    """Continuous area and connected UV charts; independent of texture colors."""
    mesh.calc_loop_triangles()
    uv=coordinates(mesh);labels=face_charts(mesh)
    charts = {}
    for tri in mesh.loop_triangles:
        a, b, c = uv[list(tri.loops)].astype(np.float64)
        area = abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))*.5
        key = int(labels[tri.polygon_index])
        charts[key] = charts.get(key, 0.0) + float(area)
    values = np.array(list(charts.values()), dtype=np.float64)
    pixels = values * resolution**2
    return {'surface_fraction': float(values.sum()), 'island_count': len(values),
            'median_island_area_pixels': float(np.median(pixels)) if len(values) else 0.0,
            'islands_below_one_pixel': int((pixels < 1).sum()),
            'islands_below_four_pixels': int((pixels < 4).sum())}


def validate_quality(stats, resolution):
    area = stats['surface_fraction']
    tiny = stats['islands_below_one_pixel']
    count = stats['island_count']
    if area < .01 or (area < .1 and tiny > count*.5):
        raise RuntimeError(
            f'Unusable UV atlas at {resolution}: surfaces cover {area:.2%}; '
            f'{tiny}/{count} islands are smaller than one pixel. '
            'Increase resolution or bake fewer components together. No textures were baked.')


def automatic_padding(resolution):
    return min(8, max(1, int(resolution)//256))


def build(target, resolution, requested_padding, checkpoint=lambda: None, manual=False, repair_self_overlaps=False):
    """Keep area-based density; cap gutters and compare with a no-gutter reference.

    A requested pixel value is a maximum, capped at 1 px per 256 px of texture
    width (at least 1). Crowded layouts retry with smaller gutters if padding
    takes over half the surface pixel budget. All retries start from the same
    unwrap, avoiding cumulative chart scaling or inherited packing positions.
    """
    if manual and (requested_padding < 0 or requested_padding > 64 or requested_padding*4 >= resolution):
        raise RuntimeError('Padding override is too large for this resolution. Reduce it or disable Override padding to use Automatic.')
    mesh = target.data
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0, correct_aspect=False)
    bpy.ops.uv.average_islands_scale()
    bpy.ops.object.mode_set(mode='OBJECT')
    repair_stats=None
    if repair_self_overlaps:
        from .uv_repair import repair
        repair_stats=repair(mesh,checkpoint)
    unwrapped = coordinates(mesh)

    def attempt(padding):
        checkpoint()
        mesh.uv_layers.active.data.foreach_set('uv', unwrapped.ravel())
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        # FRACTION is a margin around EACH island. Compensate for the final
        # outer border; multiplying by two here used to double every gutter.
        bpy.ops.uv.pack_islands(rotate=True, scale=True, margin_method='FRACTION',
            margin=padding/(resolution-2*padding), shape_method='CONCAVE')
        bpy.ops.object.mode_set(mode='OBJECT')
        uv = coordinates(mesh)
        uv = uv*(1-2*padding/resolution) + padding/resolution
        mesh.uv_layers.active.data.foreach_set('uv', uv.ravel())
        checkpoint()
        return measure(mesh, resolution)

    baseline = attempt(0)
    baseline_uv = coordinates(mesh)
    validate_quality(baseline, resolution)
    padding = requested_padding if manual else min(requested_padding, max(1, resolution//256))
    attempts = []
    while padding:
        stats = attempt(padding)
        retained = stats['surface_fraction']/max(baseline['surface_fraction'], 1e-20)
        attempts.append({'padding': padding, 'surface_fraction': stats['surface_fraction'],
                         'retained_surface_fraction': retained})
        if retained >= .5:
            break
        if manual:
            raise RuntimeError(
                f'Padding override of {padding} px at {resolution} leaves too little surface detail '
                f'({stats["surface_fraction"]:.1%} atlas coverage). Reduce the override or disable '
                'Override padding to use Automatic. No textures were baked.')
        if padding == 1:
            raise RuntimeError(
                f'Cannot fit this asset into a {resolution} atlas with even 1 px padding '
                'without losing most surface detail. Increase resolution or bake fewer '
                'components together. No textures were baked.')
        padding //= 2
    else:
        mesh.uv_layers.active.data.foreach_set('uv', baseline_uv.ravel())
        stats = baseline
    validate_quality(stats, resolution)
    warnings = []
    if padding != requested_padding:
        warnings.append(f'Atlas padding reduced from {requested_padding} to {padding} px to preserve texture detail.')
    if stats['islands_below_one_pixel'] > stats['island_count']*.1:
        warnings.append(f"{stats['islands_below_one_pixel']}/{stats['island_count']} UV islands are smaller than one pixel; increase resolution for fine detail.")
    stats.update({'requested_padding': requested_padding, 'effective_padding': padding,
                  'padding_mode': 'MANUAL' if manual else 'AUTO',
                  'reference_surface_fraction': baseline['surface_fraction'],
                  'retained_surface_fraction': stats['surface_fraction']/max(baseline['surface_fraction'], 1e-20),
                  'packing_attempts': attempts})
    if repair_stats is not None:stats['self_overlap_repair']=repair_stats
    return padding, stats, warnings
