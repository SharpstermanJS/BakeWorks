"""Minimal glTF material partitioning; every slot shares the same atlas."""
import numpy as np
from . import features,pixels

def _field(material,socket):
    p=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED');s=p.inputs[socket]
    if s.is_linked and s.links[0].from_node.type=='TEX_IMAGE':
        return pixels.read_image(s.links[0].from_node.image)[...,0]
    return features.scalar(features.constant(s))


def single(mesh,material):
    """One render profile without changing coverage opacity or atlas data."""
    coat=_field(material,'Coat Weight');ior=_field(material,'IOR');notes=[]
    if isinstance(ior,np.ndarray):
        # A texture cannot be represented as a single glTF IOR factor. Do not
        # let the preserve-mode face classifier force extra material slots.
        if ior.size and np.isfinite(ior).all() and ior.min()>=1 and float(np.ptp(ior))<=1e-5:ior=float(ior.mean(dtype=np.float64))
        else:
            ior=1.5;notes.append('Single Material uses IOR 1.5 for a map-driven IOR that is not a proven uniform scalar. glTF has one IOR factor per material. The original IOR map remains in Blender; Preserve Transmission can retain constant-IOR surface regions.')
    if ior is None or not np.isfinite(ior) or ior<1:raise RuntimeError('glTF export requires a finite IOR of at least 1. The Blender material was preserved.')
    transmission=_field(material,'Transmission Weight')
    active=transmission is not None and bool(np.any(np.asarray(transmission)>1e-6))
    if active:notes.append('Single Material exports optical transmission as opaque (transmission weight 0) on a temporary material. Base color, roughness, normals and supported PBR properties are retained, using geometric AO for the opaque export. Coverage alpha is unchanged; transmission is not converted to opacity. The original Blender material and transmission map remain unchanged.')
    return [{'faces':[p.index for p in mesh.polygons],'transmission':False,
             'coat':bool(np.any(np.asarray(coat)>1e-6)) if coat is not None else False,'ior':float(ior)}],notes

def groups(mesh,material):
    transmission=_field(material,'Transmission Weight');ior=_field(material,'IOR');coat=_field(material,'Coat Weight')
    if not isinstance(transmission,np.ndarray) and not isinstance(ior,np.ndarray):
        if ior is None or not np.isfinite(ior) or ior<1:raise RuntimeError('glTF export requires a finite IOR of at least 1. The Blender material was preserved.')
        return [{'faces':[p.index for p in mesh.polygons],'transmission':bool(transmission and transmission>1e-6),
                 'coat':bool(coat.max()>1e-6) if isinstance(coat,np.ndarray) else bool(coat and coat>1e-6),'ior':ior}]
    arrays=[a for a in (transmission,ior,coat) if isinstance(a,np.ndarray)]
    res=arrays[0].shape[0];uvdata=mesh.uv_layers.active.data;mesh.calc_loop_triangles();per_face={}
    for tri in mesh.loop_triangles:
        uv=np.array([uvdata[i].uv[:] for i in tri.loops],np.float64)
        matrix=np.stack((uv[1]-uv[0],uv[2]-uv[0]),-1)
        if abs(np.linalg.det(matrix))<1e-14:raise RuntimeError('Export cannot classify a zero-area UV face.')
        low=np.maximum(np.floor(uv.min(0)*res-.5).astype(int),0);high=np.minimum(np.ceil(uv.max(0)*res-.5).astype(int),res-1)
        yy,xx=np.mgrid[low[1]:high[1]+1,low[0]:high[0]+1]
        bary=(np.stack(((xx+.5)/res,(yy+.5)/res),-1)-uv[0])@np.linalg.inv(matrix).T
        hit=np.minimum(1-bary.sum(-1),bary.min(-1))>1e-5
        y,x=yy[hit],xx[hit]
        if not len(y):
            center=np.clip((uv.mean(0)*res).astype(int),0,res-1);x=np.array([center[0]]);y=np.array([center[1]])
        def samples(field):return field[y,x] if isinstance(field,np.ndarray) else np.array([field])
        t=samples(transmission);r=samples(ior);c=samples(coat)
        if not np.isfinite(r).all() or r.min()<1 or r.max()-r.min()>1e-4:
            raise RuntimeError('glTF supports one IOR per material, not varying IOR inside a face. The Blender asset retains the IOR map; increase atlas resolution or separate constant-IOR surfaces for GLB export.')
        record=per_face.setdefault(tri.polygon_index,{'transmission':False,'coat':False,'iors':[]})
        record['transmission']|=bool(t.max()>1e-6);record['coat']|=bool(c.max()>1e-6);record['iors'].append(float(r.mean()))
    groups={}
    for face,record in per_face.items():
        if max(record['iors'])-min(record['iors'])>1e-4:raise RuntimeError('A quad spans different IOR values; triangulate or separate that surface before GLB export. Its Blender material is preserved.')
        value=round(float(np.mean(record['iors'])),5)
        # Coated and uncoated faces can share an opaque/transmissive shader
        # through the existing coat mask. Only render class and scalar IOR
        # require separate slots; determine coating per completed group.
        key=(record['transmission'],value)
        groups.setdefault(key,[]).append(face)
    if len(groups)>64:raise RuntimeError('The IOR map requires more than 64 distinct material slots. Varying IOR remains available in the Blender asset; GLB needs constant-IOR material regions.')
    return [{'faces':faces,'transmission':key[0],'coat':any(per_face[f]['coat'] for f in faces),'ior':key[1]} for key,faces in sorted(groups.items())]

def thickness(mesh,face_indices,res,margin):
    """Estimate normal-direction thickness per triangle on connected glass shells.

    This is export metadata, not a modification of the geometry. glTF volume
    uses a scalar thickness approximation; report the approximation explicitly.
    """
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    chosen=set(face_indices);parent=list(range(len(mesh.vertices)))
    def root(v):
        while parent[v]!=v:parent[v]=parent[parent[v]];v=parent[v]
        return v
    for face in mesh.polygons:
        if face.index in chosen:
            for v in face.vertices[1:]:parent[root(v)]=root(face.vertices[0])
    components={}
    for face in mesh.polygons:
        if face.index in chosen:components.setdefault(root(face.vertices[0]),[]).append(tuple(face.vertices))
    coords=[v.co[:] for v in mesh.vertices]
    trees={key:BVHTree.FromPolygons(coords,faces,all_triangles=False) for key,faces in components.items()}
    uvdata=mesh.uv_layers.active.data;data=np.zeros((res,res,3),np.float32);valid=np.zeros((res,res),bool)
    span=max(np.ptp(np.array(coords),axis=0).max(),1e-4);epsilon=span*1e-6;misses=0;samples=0
    mesh.calc_loop_triangles()
    for tri in mesh.loop_triangles:
        if tri.polygon_index not in chosen:continue
        xyz=np.array([coords[v] for v in tri.vertices],np.float64);normal=np.cross(xyz[1]-xyz[0],xyz[2]-xyz[0]);normal/=max(np.linalg.norm(normal),1e-15)
        center=xyz.mean(0);tree=trees[root(tri.vertices[0])]
        location,n,face,distance=tree.ray_cast(Vector(center-normal*epsilon),Vector(-normal),float(span*2))
        samples+=1
        if location is None:misses+=1;distance=0.
        else:distance+=epsilon
        uv=np.array([uvdata[l].uv[:] for l in tri.loops],np.float64);matrix=np.stack((uv[1]-uv[0],uv[2]-uv[0]),-1)
        if abs(np.linalg.det(matrix))<1e-14:continue
        low=np.maximum(np.floor(uv.min(0)*res-.5).astype(int),0);high=np.minimum(np.ceil(uv.max(0)*res-.5).astype(int),res-1)
        yy,xx=np.mgrid[low[1]:high[1]+1,low[0]:high[0]+1]
        bary=(np.stack(((xx+.5)/res,(yy+.5)/res),-1)-uv[0])@np.linalg.inv(matrix).T
        hit=np.minimum(1-bary.sum(-1),bary.min(-1))>=0
        data[yy[hit],xx[hit]]=distance;valid[yy[hit],xx[hit]]=True
    factor=float(data.max())
    if factor>0:data=pixels.dilate(data/factor,valid,margin)
    return data,factor,{'method':'connected-shell triangle-center normal ray estimate','sampled_triangles':samples,'open_or_unresolved_triangles':misses,'max_local_thickness':factor}
