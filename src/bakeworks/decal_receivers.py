"""Validate floating decal hosts without treating scene hierarchy as geometry."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def islands(mesh):
    """Face components, including separate mirrored pieces of one decal."""
    parent=list(range(len(mesh.polygons)));vertices={}
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    for p in mesh.polygons:
        for v in p.vertices:
            if v in vertices:parent[root(p.index)]=root(vertices[v])
            else:vertices[v]=p.index
    groups={}
    for p in mesh.polygons:groups.setdefault(root(p.index),[]).append(p.index)
    return sorted(groups.values(),key=lambda faces:faces[0])


def _samples(obj,faces):
    mesh=obj.data;mesh.calc_loop_triangles();chosen=set(faces)
    triangles=[t for t in mesh.loop_triangles if t.polygon_index in chosen]
    # Retain a bounded, deterministic sample of the entire component, weighted
    # by world area. Native atlas coverage is checked separately before payloads.
    xyz=np.array([[tuple(obj.matrix_world@mesh.vertices[v].co) for v in t.vertices] for t in triangles],np.float64)
    if not len(xyz):return []
    areas=np.linalg.norm(np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=1)
    if areas.sum()<=1e-20:return []
    if len(xyz)>128:
        positions=(np.arange(128)+.5)*areas.sum()/128
        xyz=xyz[np.unique(np.searchsorted(np.cumsum(areas),positions))]
    bary=np.array(((1/3,1/3,1/3),(.6,.2,.2),(.2,.6,.2),(.2,.2,.6)))
    points=bary@xyz
    normal=np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0])
    normal/=np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-20)
    return [(Vector(p),Vector(n)) for triangle,n in zip(points,normal) for p in triangle]


def resolve(selected,copies,base_indices,decal_indices,distance,span,checkpoint=lambda:None):
    """Return groups of decal faces with one geometrically verified host each.

    Hints explain reassignment but never bypass contact checks. An explicit
    bakeworks_receiver custom property selects one host when geometry overlaps.
    """
    if not decal_indices:return {},[]
    trees={i:BVHTree.FromPolygons([o.matrix_world@v.co for v in o.data.vertices],
        [tuple(p.vertices) for p in o.data.polygons],all_triangles=False) for i,o in enumerate(copies) if i in base_indices}
    tolerance=max(span*1e-6,1e-7);plans={};messages=[]
    for i in decal_indices:
        checkpoint();source=selected[i];decal=copies[i]
        explicit=source.get('bakeworks_receiver','')
        if explicit and not isinstance(explicit,str):
            raise RuntimeError(f'{source.name}: bakeworks_receiver must be the name of a selected base object.')
        override=next((k for k in base_indices if selected[k].name==explicit),None)
        if explicit and override is None:
            raise RuntimeError(f'{source.name}: explicit receiver {explicit!r} is not a selected base object. Select that host or correct bakeworks_receiver.')
        hint=source.parent
        if hint is None or hint not in [selected[k] for k in base_indices]:
            hint=next((m.object for m in source.modifiers if m.type=='DATA_TRANSFER' and m.object),None)
        groups={}
        for number,faces in enumerate(islands(decal.data),1):
            found=set();ties=set();sample_count=0
            for point,normal in _samples(decal,faces):
                checkpoint();candidates=[]
                for k,tree in trees.items():
                    if explicit and k!=override:continue
                    location,n,face,ray=tree.ray_cast(point+normal*distance,-normal,distance*2)
                    if location is not None and n.dot(normal)>.1:
                        candidates.append((abs(ray-distance),k))
                if not candidates:continue
                sample_count+=1;candidates.sort();closest=candidates[0][0]
                winners=[k for d,k in candidates if d<=closest+tolerance]
                if len(winners)>1:ties.update(winners)
                found.update(winners)
            if not found:
                host=f' on explicit receiver {explicit!r}' if explicit else ''
                raise RuntimeError(f'{source.name}, piece {number}: no selected bake receiver found{host}. Select its host, check decal distance/placement, or set bakeworks_receiver to the host object name. Use bakeworks_role=BASE for standalone transparent geometry.')
            if len(found)>1 or ties:
                names=', '.join(selected[k].name for k in sorted(found))
                raise RuntimeError(f'{source.name}, piece {number}: ambiguous decal receiver ({names}). Set bakeworks_receiver to the intended selected host, or split this decal into separately assigned pieces.')
            receiver=next(iter(found))
            group=groups.setdefault(receiver,{'receiver':receiver,'faces':[],'pieces':[],'geometry_samples':0})
            group['faces'].extend(faces);group['pieces'].append(number);group['geometry_samples']+=sample_count
        plans[i]=list(groups.values())
        hosts=', '.join(selected[k].name for k in groups)
        if hint is not None and any(selected[k]!=hint for k in groups):
            messages.append(f'{source.name}: hierarchy/normal-transfer hint {hint.name} does not match all underlying surfaces. Using {hosts} as verified bake receiver'+('s.' if len(groups)>1 else '.'))
        elif len(groups)>1:
            messages.append(f'{source.name}: disconnected pieces use verified bake receivers {hosts}.')
    return plans,messages

