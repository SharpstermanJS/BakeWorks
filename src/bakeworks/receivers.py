"""Private output geometry with explicit corner normals and source correspondence."""
import bpy
import numpy as np
from mathutils import Matrix

EXPECTED='bw_expected_normal'


def set_corner_normals(mesh,normals):
    """Prefer lossless vector normals where Blender supports their storage.

    Re-encoding float normals as packed fan-relative angles can introduce
    visible errors near sharp fans. Verify support, falling back for older
    Blender builds instead of assuming a version-specific representation.
    """
    values=np.asarray(normals,dtype=np.float64)
    values/=np.maximum(np.linalg.norm(values,axis=1,keepdims=True),1e-15)
    existing=mesh.attributes.get('custom_normal')
    if existing:mesh.attributes.remove(existing)
    attr=mesh.attributes.new('custom_normal','FLOAT_VECTOR','CORNER')
    attr.data.foreach_set('vector',values.astype(np.float32).ravel());mesh.update()
    actual=np.array([tuple(n.vector) for n in mesh.corner_normals],dtype=np.float64)
    if not mesh.has_custom_normals or np.max(np.linalg.norm(actual-values,axis=1),initial=0)>.0001:
        mesh.attributes.remove(attr)
        mesh.normals_split_custom_set(values.tolist());mesh.update()


def copy_evaluated_normals(mesh,normals):
    """Retain evaluated float vectors exactly: re-normalizing changes Mikk fans."""
    values=np.asarray(normals,dtype=np.float32)
    attr=mesh.attributes.get('custom_normal')
    if attr:mesh.attributes.remove(attr)
    attr=mesh.attributes.new('custom_normal','FLOAT_VECTOR','CORNER')
    attr.data.foreach_set('vector',values.ravel());mesh.update()
    actual=np.array([tuple(n.vector) for n in mesh.corner_normals],dtype=np.float32)
    if not mesh.has_custom_normals or not np.array_equal(actual,values):
        mesh.attributes.remove(attr)
        set_corner_normals(mesh,normals)


def freeze_world(obj):
    """Capture normals before transforming, then use one normal storage format.

    Joining mixed FLOAT_VECTOR/INT16_2D custom_normal attributes on rotated
    objects can lose their normal transform. Only call on a private mesh copy.
    """
    mesh=obj.data;matrix=obj.matrix_world.copy()
    normal_matrix=np.array(matrix.to_3x3().inverted().transposed(),dtype=np.float64)
    normals=np.array([tuple(n.vector) for n in mesh.corner_normals],dtype=np.float64)@normal_matrix.T
    lengths=np.linalg.norm(normals,axis=1,keepdims=True)
    if not np.isfinite(normals).all() or np.any(lengths<1e-10):
        raise RuntimeError(f'{obj.name}: evaluated corner normals are invalid. Repair the source normal data.')
    normals/=lengths
    mesh.transform(matrix);obj.matrix_world=Matrix.Identity(4)
    set_corner_normals(mesh,normals)
    expected=mesh.attributes.get(EXPECTED) or mesh.attributes.new(EXPECTED,'FLOAT_VECTOR','CORNER')
    expected.data.foreach_set('vector',normals.astype(np.float32).ravel())
    mesh.update()
    return validate_normals(mesh)


def validate_normals(mesh):
    expected=mesh.attributes.get(EXPECTED)
    if expected is None:raise RuntimeError('Output normal correspondence was lost during geometry preparation.')
    a=np.empty((len(mesh.loops),3),dtype=np.float32);expected.data.foreach_get('vector',a.ravel())
    b=np.array([tuple(n.vector) for n in mesh.corner_normals],dtype=np.float64)
    if not np.isfinite(b).all() or np.any(np.linalg.norm(b,axis=1)<.5):
        raise RuntimeError('Output geometry contains invalid corner normals.')
    a=a.astype(np.float64);a/=np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-15)
    b/=np.maximum(np.linalg.norm(b,axis=1,keepdims=True),1e-15)
    error=float(np.degrees(np.arccos(np.clip((a*b).sum(-1),-1,1))).max(initial=0))
    if error>.15:
        raise RuntimeError(f'Output preparation changed corner normals by {error:.3f} degrees. Source objects were preserved.')
    return {'corner_count':len(a),'max_degrees':error}


def component(target,index,collection):
    """Extract a receiver from final triangles without changing its UV/tangent basis."""
    mesh=target.data
    faces=[p for p in mesh.polygons if mesh.attributes['bw_source'].data[p.index].value==index]
    if not faces or any(len(p.vertices)!=3 for p in faces):
        raise RuntimeError('Bake component correspondence is empty or not triangulated.')
    obj,record=subset(target,[p.index for p in faces],collection,check_basis=True)
    record['source_index']=index
    return obj,record


def subset(target,face_indices,collection,check_basis=False):
    """Copy explicit final faces; recovery may use a different tangent frame."""
    mesh=target.data;faces=[mesh.polygons[i] for i in face_indices]
    if not faces:raise RuntimeError('Recovery receiver contains no faces.')
    used=sorted({v for p in faces for v in p.vertices});remap={v:i for i,v in enumerate(used)}
    result=bpy.data.meshes.new('BW_component')
    result.from_pydata([tuple(mesh.vertices[v].co) for v in used],[],[[remap[v] for v in p.vertices] for p in faces])
    result.update()
    loops=[li for p in faces for li in p.loop_indices]
    for face,original in zip(result.polygons,faces):face.use_smooth=original.use_smooth
    owner=result.attributes.new('bw_source','INT','FACE')
    parent=result.attributes.new('bw_parent_face','INT','FACE')
    vertices=result.attributes.new('bw_parent_vertex','INT','POINT')
    for value,face in zip(owner.data,faces):value.value=mesh.attributes['bw_source'].data[face.index].value
    for value,face in zip(parent.data,faces):value.value=face.index
    for value,index in zip(vertices.data,used):value.value=index
    edges={tuple(sorted(e.vertices)):(e.use_edge_sharp,e.use_seam) for e in mesh.edges}
    for edge in result.edges:
        sharp,seam=edges[tuple(sorted(used[v] for v in edge.vertices))]
        edge.use_edge_sharp=sharp;edge.use_seam=seam
    uv=result.uv_layers.new(name='BakeWorksUV')
    for item,old in zip(uv.data,loops):item.uv=mesh.uv_layers['BakeWorksUV'].data[old].uv
    copy_evaluated_normals(result,[tuple(mesh.corner_normals[li].vector) for li in loops])
    result.materials.append(mesh.materials[0])
    result.calc_tangents(uvmap='BakeWorksUV')
    tangent_error=0.;normal_error=0.
    for loop,old in zip(result.loops,loops):
        reference=mesh.loops[old]
        tangent_error=max(tangent_error,(loop.tangent-reference.tangent).length)
        normal_error=max(normal_error,(loop.normal-reference.normal).length)
        if check_basis and loop.bitangent_sign!=reference.bitangent_sign:
            raise RuntimeError('Component extraction changed tangent handedness.')
    if (check_basis and tangent_error>.002) or normal_error>.002:
        raise RuntimeError('Component extraction changed the final output tangent basis.')
    obj=bpy.data.objects.new('BW_component',result);collection.objects.link(obj)
    return obj,{'triangles':len(faces),'max_tangent_component_error':tangent_error,
                'max_normal_component_error':normal_error}


def recovery_cage(target,receiver,collection,extrusion,original=None):
    """Subset the supplied cage, or retain the full-mesh extrusion directions."""
    used=[v.value for v in receiver.data.attributes['bw_parent_vertex'].data]
    parents=[v.value for v in receiver.data.attributes['bw_parent_face'].data]
    if original:
        if len(original.data.vertices)!=len(target.data.vertices) or any(
            tuple(original.data.polygons[i].vertices)!=tuple(target.data.polygons[i].vertices) for i in parents):
            raise RuntimeError('Custom cage correspondence changed during edge recovery.')
        coords=[tuple(original.data.vertices[i].co) for i in used];matrix=original.matrix_world.copy()
    else:
        coords=[tuple(target.data.vertices[i].co+target.data.vertices[i].normal*extrusion) for i in used]
        matrix=target.matrix_world.copy()
    mesh=bpy.data.meshes.new('BW_edge_cage')
    mesh.from_pydata(coords,[],[tuple(p.vertices) for p in receiver.data.polygons]);mesh.update()
    obj=bpy.data.objects.new('BW_edge_cage',mesh);obj.matrix_world=matrix;obj.hide_render=True;collection.objects.link(obj)
    return obj
