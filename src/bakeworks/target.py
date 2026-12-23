"""Destination mesh capture and validation; never edit the supplied target."""
import bpy
from . import atlas,triangulation

def evaluated_copy(source,scene):
    previous=bpy.context.window.scene
    try:
        bpy.context.window.scene=scene;source.update_tag(refresh={'DATA'});bpy.context.view_layer.update()
        deps=bpy.context.evaluated_depsgraph_get();evaluated=source.evaluated_get(deps)
        return bpy.data.meshes.new_from_object(evaluated,preserve_all_data_layers=True,depsgraph=deps),evaluated.matrix_world.copy()
    finally:bpy.context.window.scene=previous

def capture(scene,work,settings,source_names,checkpoint=lambda:None):
    source=settings.get('_target_object') or scene.objects.get(settings.get('target_name',''))
    if source is None:raise RuntimeError(f'Target {settings.get("target_name")!r} was not found in the worker snapshot. Re-select the target and retry.')
    if source.type!='MESH':raise RuntimeError(f'Target {source.name!r} is {source.type}, not a mesh.')
    sources=settings.get('_source_objects') or [scene.objects.get(name) for name in source_names]
    if source in sources:raise RuntimeError(f'Target {source.name!r} was also included as a source; select a separate active target.')
    if source.matrix_world.to_3x3().determinant()<=0:raise RuntimeError('Target scale must be positive.')
    mesh,matrix=evaluated_copy(source,scene)
    triangulation.geometry(mesh,matrix,checkpoint)
    split=triangulation.plan(mesh);settings['_target_split']=split
    if settings.get('triangulate_output',True):
        converted=triangulation.apply(mesh,split);bpy.data.meshes.remove(mesh);mesh=converted
    elif any(len(p.vertices)>4 for p in mesh.polygons):
        raise RuntimeError('Target contains n-gons: Mesh.calc_tangents() requires triangles/quads. Enable Triangulate Output or triangulate a duplicate.')
    obj=bpy.data.objects.new('BW_target',mesh);obj.matrix_world=matrix;work.collection.objects.link(obj)
    obj.data.materials.clear()
    for polygon in obj.data.polygons:polygon.material_index=0
    uv=obj.data.uv_layers.active
    if not settings.get('target_auto_uv',False):
        if uv is None:raise RuntimeError('Target has no active UV atlas. Unwrap it or enable Generate target UVs.')
        for layer in list(obj.data.uv_layers):
            if layer!=uv:obj.data.uv_layers.remove(layer)
        uv.name='BakeWorksUV';uv.active_render=True
        stats=atlas.measure(obj.data,int(settings['resolution']));atlas.validate_quality(stats,int(settings['resolution']))
    else:
        for layer in list(obj.data.uv_layers):obj.data.uv_layers.remove(layer)
        obj.data.uv_layers.new(name='BakeWorksUV')
    attr=obj.data.attributes.get('bw_source') or obj.data.attributes.new('bw_source','INT','FACE')
    for item in attr.data:item.value=0
    return obj

def cage(scene,work,target,settings,checkpoint=lambda:None):
    name=settings.get('cage_name','')
    if not name:return None
    original=settings.get('_cage_object') or scene.objects.get(name)
    if original is None or original.type!='MESH':raise RuntimeError('Custom cage must be a mesh in this scene.')
    if original==(settings.get('_target_object') or scene.objects.get(settings['target_name'])):raise RuntimeError('Use a separate custom cage object.')
    mesh,matrix=evaluated_copy(original,scene)
    split=settings['_target_split']
    if len(mesh.vertices)!=len(target.data.vertices) or [tuple(p.vertices) for p in mesh.polygons]!=split['faces']:
        raise RuntimeError('Custom cage must have the same vertex order and face topology as the target.')
    triangulation.geometry(mesh,matrix,checkpoint,split=split)
    if settings.get('triangulate_output',True):
        converted=triangulation.apply(mesh,split);bpy.data.meshes.remove(mesh);mesh=converted
    triangulation.geometry(mesh,matrix,checkpoint)
    obj=bpy.data.objects.new('BW_cage',mesh);obj.matrix_world=matrix;work.collection.objects.link(obj)
    obj.hide_render=True
    return obj
