"""Deterministic target tessellation, corner-data transport and strict validation."""
import bpy
import numpy as np


def plan(mesh):
    mesh.calc_loop_triangles()
    return {'faces':[tuple(p.vertices) for p in mesh.polygons],
            'triangles':[tuple(t.vertices) for t in mesh.loop_triangles],
            'loops':[tuple(t.loops) for t in mesh.loop_triangles],
            'parents':[t.polygon_index for t in mesh.loop_triangles]}


def geometry(mesh,matrix,checkpoint=lambda:None,split=None):
    xyz=np.array([tuple(matrix@v.co) for v in mesh.vertices],dtype=np.float64)
    if not len(xyz) or not len(mesh.polygons) or not np.isfinite(xyz).all():raise RuntimeError('Target/cage geometry is empty or contains non-finite positions.')
    tolerance=max(float(np.ptp(xyz,axis=0).max())**2*1e-12,1e-30)
    seen=set()
    for face in mesh.polygons:
        checkpoint()
        if len(set(face.vertices))!=len(face.vertices):raise RuntimeError(f'Malformed face {face.index}: repeated vertex indices.')
        points=xyz[list(face.vertices)]
        relative=points-points[0]
        normal=np.sum(np.cross(relative,np.roll(relative,-1,axis=0)),axis=0)
        if np.linalg.norm(normal)<tolerance:raise RuntimeError(f'Degenerate or self-intersecting face {face.index}. Repair the mesh before baking.')
        # Reject crossing polygon boundaries on the dominant projection plane.
        points=np.delete(points,int(np.argmax(np.abs(normal))),axis=1)
        def cross(a,b,c):
            u,v=b-a,c-a;return float(u[0]*v[1]-u[1]*v[0])
        for i in range(len(points)):
            checkpoint()
            for j in range(i+2,len(points)):
                if i==0 and j==len(points)-1:continue
                a,b=points[i],points[(i+1)%len(points)];c,d=points[j],points[(j+1)%len(points)]
                if cross(a,b,c)*cross(a,b,d)<-tolerance**2 and cross(c,d,a)*cross(c,d,b)<-tolerance**2:
                    raise RuntimeError(f'Self-intersecting or ambiguous projected face {face.index}. Split or repair it explicitly before baking.')
    if split is None:
        mesh.calc_loop_triangles();records=[(tuple(t.vertices),t.polygon_index) for t in mesh.loop_triangles]
    else:records=zip(split['triangles'],split['parents'])
    for indices,parent in records:
        key=tuple(sorted(indices))
        if key in seen:raise RuntimeError('Duplicate geometry triangles detected. Repair overlapping faces.')
        seen.add(key);a,b,c=xyz[list(indices)]
        if np.linalg.norm(np.cross(b-a,c-a))<=tolerance:raise RuntimeError(f'Degenerate geometry triangle in face {parent}. Repair it before baking.')


def apply(mesh,split):
    """Reuse an explicit face/vertex plan; cage tessellation is never recomputed."""
    if [tuple(p.vertices) for p in mesh.polygons]!=split['faces']:raise RuntimeError('Target/cage face correspondence changed before triangulation.')
    coords=[tuple(v.co) for v in mesh.vertices]
    uv={layer.name:[tuple(item.uv) for item in layer.data] for layer in mesh.uv_layers}
    active=mesh.uv_layers.active.name if mesh.uv_layers.active else None
    # Freeze evaluated corner normals, including automatically computed ones,
    # so adding diagonals does not reweight smooth vertex normals.
    normals=[tuple(n.vector) for n in mesh.corner_normals]
    smooth=[p.use_smooth for p in mesh.polygons]
    edges={tuple(sorted(e.vertices)):(e.use_edge_sharp,e.use_seam) for e in mesh.edges}
    result=bpy.data.meshes.new('BakeWorks_Triangulated')
    result.from_pydata(coords,[tuple(e.vertices) for e in mesh.edges],split['triangles']);result.update()
    for index,face in enumerate(result.polygons):face.use_smooth=smooth[split['parents'][index]]
    for edge in result.edges:
        sharp,seam=edges.get(tuple(sorted(edge.vertices)),(False,False));edge.use_edge_sharp=sharp;edge.use_seam=seam
    mapping=[loop for triangle in split['loops'] for loop in triangle]
    for name,values in uv.items():
        layer=result.uv_layers.new(name=name)
        for item,old in zip(layer.data,mapping):item.uv=values[old]
    if active:result.uv_layers.active_index=list(uv).index(active)
    if normals:
        from .receivers import set_corner_normals
        set_corner_normals(result,[normals[index] for index in mapping])
    return result


def uv_validate(mesh,checkpoint=lambda:None):
    """Positive-area triangle intersections, including subpixel UV overlaps."""
    mesh.calc_loop_triangles();uv=mesh.uv_layers.active
    if uv is None:raise RuntimeError('Target has no UV atlas.')
    triangles=[];bins={};tested=set()
    def cross(a,b):return a[0]*b[1]-a[1]*b[0]
    def intersection_area(subject,clip):
        points=list(subject);sign=1 if cross(clip[1]-clip[0],clip[2]-clip[0])>0 else -1
        for k in range(3):
            if not points:return 0.
            a,b=clip[k],clip[(k+1)%3];out=[]
            for index,q in enumerate(points):
                p=points[index-1];dp=sign*cross(b-a,p-a);dq=sign*cross(b-a,q-a)
                if (dp>=0)!=(dq>=0):out.append(p+(q-p)*(dp/(dp-dq)))
                if dq>=0:out.append(q)
            points=out
        if len(points)<3:return 0.
        return abs(sum(cross(points[i]-points[0],points[i+1]-points[0]) for i in range(1,len(points)-1)))*.5
    for triangle in mesh.loop_triangles:
        checkpoint()
        points=np.array([tuple(uv.data[i].uv) for i in triangle.loops],dtype=np.float64)
        if not np.isfinite(points).all() or np.any(points<0) or np.any(points>1):raise RuntimeError('Target UV coordinates must be finite and within one 0–1 tile.')
        if abs(cross(points[1]-points[0],points[2]-points[0]))<1e-14:raise RuntimeError(f'Zero-area UV triangle in face {triangle.polygon_index}. Repair the UVs.')
        index=len(triangles);low=np.minimum((points.min(0)*32).astype(int),31);high=np.minimum((points.max(0)*32).astype(int),31)
        for x in range(low[0],high[0]+1):
            for y in range(low[1],high[1]+1):
                cell=bins.setdefault((x,y),[])
                for other in cell:
                    pair=(other,index)
                    if pair in tested:continue
                    tested.add(pair)
                    if len(tested)%1024==0:checkpoint()
                    if intersection_area(points,triangles[other])>1e-12:raise RuntimeError('Target UV triangles overlap with positive area. Separate the UV islands before baking.')
                cell.append(index)
        triangles.append(points)
