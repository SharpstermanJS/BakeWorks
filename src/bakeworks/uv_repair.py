"""Separate self-overlapping projected UV triangles on private Bake output."""
import numpy as np

def _cross(a,b):return a[0]*b[1]-a[1]*b[0]

def _intersection_area(subject,clip):
    points=list(subject);sign=1 if _cross(clip[1]-clip[0],clip[2]-clip[0])>0 else -1
    for k in range(3):
        if not points:return 0.
        a,b=clip[k],clip[(k+1)%3];out=[]
        for index,q in enumerate(points):
            p=points[index-1];dp=sign*_cross(b-a,p-a);dq=sign*_cross(b-a,q-a)
            if (dp>=0)!=(dq>=0):out.append(p+(q-p)*(dp/(dp-dq)))
            if dq>=0:out.append(q)
        points=out
    return abs(sum(_cross(points[i]-points[0],points[i+1]-points[0]) for i in range(1,len(points)-1)))*.5 if len(points)>2 else 0.

def _charts(mesh,uv,checkpoint):
    # Match UV connectivity before packing; coordinates can be outside 0-1.
    parent=list(range(len(mesh.polygons)));edges={}
    def root(index):
        while parent[index]!=index:
            parent[index]=parent[parent[index]];index=parent[index]
        return index
    for face in mesh.polygons:
        if face.index%128==0:checkpoint()
        loops=list(face.loop_indices)
        for index,a in enumerate(loops):
            b=loops[(index+1)%len(loops)]
            if mesh.loops[a].vertex_index>mesh.loops[b].vertex_index:a,b=b,a
            key=(mesh.loops[loops[index]].edge_index,*uv[a],*uv[b])
            if key in edges:parent[root(face.index)]=root(edges[key])
            else:edges[key]=face.index
    return np.array([root(face.index) for face in mesh.polygons],np.int32)

def repair(mesh,checkpoint=lambda:None):
    """Cut a bounded set of UV connections, preserving geometry and normals.

    Packing is still required after this function. Triangles selected by a
    greedy vertex cover receive distinct translated UV islands with unchanged
    projected shape. No source coordinates or materials are changed.
    """
    checkpoint();mesh.calc_loop_triangles()
    if any(len(p.vertices)!=3 for p in mesh.polygons):raise RuntimeError('UV repair requires the triangulated Bake output.')
    uv=np.empty((len(mesh.loops),2),np.float32);mesh.uv_layers.active.data.foreach_get('uv',uv.ravel())
    if not np.isfinite(uv).all():raise RuntimeError('Unwrapping produced non-finite UV coordinates.')
    labels=_charts(mesh,uv,checkpoint)
    loops=np.array([t.loops[:] for t in mesh.loop_triangles]);parents=np.array([t.polygon_index for t in mesh.loop_triangles])
    triangles=uv[loops].astype(np.float64);lower=triangles.min(1);upper=triangles.max(1)
    origin=lower.min(0);span=np.maximum(upper.max(0)-origin,1e-10)
    bins={};tested=set();pairs=set()
    for index,points in enumerate(triangles):
        if index%128==0:checkpoint()
        low=np.clip(((lower[index]-origin)/span*64).astype(int),0,63)
        high=np.clip(((upper[index]-origin)/span*64).astype(int),0,63)
        for x in range(low[0],high[0]+1):
            for y in range(low[1],high[1]+1):
                cell=bins.setdefault((int(labels[parents[index]]),x,y),[])
                for other in cell:
                    key=(other,index)
                    if key in tested:continue
                    tested.add(key)
                    if len(tested)%1024==0:checkpoint()
                    if np.any(np.minimum(upper[index],upper[other])-np.maximum(lower[index],lower[other])<=0):continue
                    if _intersection_area(points,triangles[other])>1e-12:pairs.add(key)
                cell.append(index)
    count=len(pairs);cuts=[]
    while pairs:
        checkpoint();degree={}
        for a,b in pairs:degree[a]=degree.get(a,0)+1;degree[b]=degree.get(b,0)+1
        chosen=max(degree,key=lambda index:(degree[index],-index));cuts.append(chosen)
        pairs={pair for pair in pairs if chosen not in pair}
    for number,index in enumerate(cuts):
        values=uv[loops[index]].astype(np.float64)
        uv[loops[index]]=values-values.mean(0)+np.array((2+number*.02,2))
    if cuts:mesh.uv_layers.active.data.foreach_set('uv',uv.ravel())
    checkpoint()
    return {'self_overlap_pairs':count,'separated_triangles':len(cuts)}
