"""Isolated, native glTF export of an existing BakeWorks atlas asset."""
import os
from pathlib import Path
import struct
import tempfile
import uuid
import bpy
import numpy as np
from . import pixels

MAPS=('Base Color','Roughness','Metallic','Normal','Emission','Ao')


class ExportCancelled(Exception):
    pass


def selected_output(context):
    obj=context.active_object
    if context.mode!='OBJECT' or obj is None or obj not in context.selected_objects:
        return None
    if obj.type!='MESH' or not obj.get('bakeworks_output'):
        return None
    if len(obj.data.materials)!=1 or not obj.data.materials[0] or not obj.data.materials[0].get('bakeworks_material'):
        return None
    return obj


def validate(obj):
    if obj.get('bakeworks_normal_y') not in {'OPENGL','DIRECTX'}:
        raise RuntimeError('Missing or invalid BakeWorks normal orientation metadata (bakeworks_normal_y). Export cannot guess the normal convention.')
    if len(obj.data.uv_layers)!=1 or not obj.data.uv_layers.active:
        raise RuntimeError('The baked output must have its single existing UV atlas.')
    material=obj.data.materials[0]
    if not material.use_nodes:raise RuntimeError('The BakeWorks material has no shader nodes.')
    nodes=material.node_tree.nodes
    images={}
    for label in MAPS:
        found=[n for n in nodes if n.type=='TEX_IMAGE' and n.label==label]
        if len(found)!=1 or found[0].image is None:
            raise RuntimeError(f'Missing or ambiguous baked {label} texture. Export requires all six completed BakeWorks maps.')
        image=found[0].image
        if image.source not in {'FILE','GENERATED'}:
            raise RuntimeError(f'{label}: only a single baked image is supported.')
        if not image.has_data and image.packed_file is None and not Path(bpy.path.abspath(image.filepath)).is_file():
            raise RuntimeError(f'{label}: texture data is unavailable. Restore the exported map or its packed image.')
        expected='sRGB' if label=='Base Color' else 'Non-Color'
        if label!='Emission' and image.colorspace_settings.name!=expected:
            raise RuntimeError(f'{label}: baked texture must use {expected} color space.')
        images[label]=image
    normal=[n for n in nodes if n.type=='NORMAL_MAP']
    if len(normal)!=1 or normal[0].space!='TANGENT' or normal[0].uv_map!=obj.data.uv_layers.active.name:
        raise RuntimeError('Missing or changed tangent-normal UV metadata. Restore the baked Normal Map node and its atlas binding.')
    if any(n.type=='GROUP' and not n.node_tree.name.lower().startswith(('gltf material output','gltf settings')) for n in nodes):
        raise RuntimeError('Edited shader node groups are not supported by Export GLB. Use the completed BakeWorks material.')
    return images


def extra_channels(obj):
    """Identify actual optional Blender inputs omitted by the export model."""
    shader=next((n for n in obj.data.materials[0].node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
    if shader is None:return []
    return [name for name,value in (('Transmission Weight',0.),('Specular IOR Level',.5),('Diffuse Roughness',0.),('IOR',1.5))
            if name in shader.inputs and (shader.inputs[name].is_linked or abs(shader.inputs[name].default_value-value)>1e-6)]


def _pixels(image):
    width,height=image.size
    if width<1 or height<1:raise RuntimeError(f'Texture {image.name} has no pixel data.')
    values=np.empty(width*height*4,np.float32)
    image.pixels.foreach_get(values)
    if not np.isfinite(values).all():raise RuntimeError(f'Texture {image.name} contains non-finite pixels.')
    return values.reshape(height,width,4)


def _png_image(workspace,name,values,color_space):
    path=workspace/(name+'.png')
    pixels.png(path,pixels.srgb(values[...,:3]) if color_space=='sRGB' else values[...,:3])
    image=bpy.data.images.load(str(path),check_existing=False)
    image.colorspace_settings.name=color_space;image.pack()
    return image


def _material(obj,images,workspace):
    material=obj.data.materials[0].copy();material.name=obj.name+'_GLB'
    material.animation_data_clear();material.node_tree.animation_data_clear()
    nodes=material.node_tree.nodes;links=material.node_tree.links
    shaders=[n for n in nodes if n.type=='BSDF_PRINCIPLED']
    if len(shaders)!=1:raise RuntimeError('Export requires the single baked Principled BSDF.')
    shader=shaders[0]
    # Every image is private, even when the native exporter can reuse PNG bytes.
    copies={}
    for node in list(nodes):
        if node.type=='GROUP':nodes.remove(node)
        elif node.type=='TEX_IMAGE' and node.image:
            original=node.image
            if original not in copies:
                copies[original]=original.copy()
                if original.is_dirty or original.source=='GENERATED':
                    copies[original].pixels.foreach_set(_pixels(original).ravel())
            node.image=copies[original]
    textures={n.label:n for n in nodes if n.type=='TEX_IMAGE'}
    # This export contract is the six-map metal/rough PBR model. Optional
    # Blender lobes are not part of that contract. In particular Unreal's
    # glTF transmission parent disables its emissive hookup entirely.
    for socket_name,value in (('Transmission Weight',0.),('Specular IOR Level',.5),
                              ('Diffuse Roughness',0.),('IOR',1.5)):
        socket=shader.inputs.get(socket_name)
        if socket:
            for link in list(socket.links):links.remove(link)
            socket.default_value=value
    for label,socket in (('Base Color','Base Color'),('Roughness','Roughness'),('Metallic','Metallic')):
        links.new(textures[label].outputs['Color'],shader.inputs[socket])
    for n in list(nodes):
        if n.type=='MIX_RGB' and n.label=='Geometric AO (albedo texture remains unlit)':nodes.remove(n)
    normal=next(n for n in nodes if n.type=='NORMAL_MAP')
    if obj['bakeworks_normal_y']=='DIRECTX':
        values=_pixels(textures['Normal'].image).copy();values[...,1]=1-values[...,1]
        textures['Normal'].image=_png_image(workspace,'OpenGL_Normal',values,'Non-Color')
    links.new(textures['Normal'].outputs['Color'],normal.inputs['Color'])
    links.new(normal.outputs['Normal'],shader.inputs['Normal'])
    # PNG/JPEG glTF emission is LDR; retain HDR magnitude as the native
    # KHR_materials_emissive_strength factor instead of clipping the EXR.
    values=_pixels(textures['Emission'].image).copy()
    if np.any(values[...,:3]<0):raise RuntimeError('Negative baked emission cannot be represented by glTF.')
    strength=max(1.,float(values[...,:3].max()))
    values[...,:3]/=strength
    textures['Emission'].image=_png_image(workspace,'Emission',values,'sRGB')
    links.new(textures['Emission'].outputs['Color'],shader.inputs['Emission Color'])
    shader.inputs['Emission Strength'].default_value=strength
    group=bpy.data.node_groups.new('glTF Material Output','ShaderNodeTree')
    group.interface.new_socket(name='Occlusion',in_out='INPUT',socket_type='NodeSocketFloat')
    group.nodes.new('NodeGroupInput');group.nodes.new('NodeGroupOutput')
    output=nodes.new('ShaderNodeGroup');output.node_tree=group
    links.new(textures['Ao'].outputs['Color'],output.inputs['Occlusion'])
    return material


def _native_export(context,path):
    try:properties=bpy.ops.export_scene.gltf.get_rna_type().properties
    except (AttributeError,RuntimeError):raise RuntimeError('Blender native glTF 2.0 exporter is unavailable. Enable the bundled glTF exporter in Blender Preferences.') from None
    required={'export_normals','export_tangents','export_texcoords','export_current_frame','use_selection','use_active_scene'}
    if not required.issubset(properties.keys()):raise RuntimeError('The installed glTF exporter cannot preserve the required normals, tangents and UVs.')
    options=dict(filepath=str(path),export_format='GLB',check_existing=False,
        use_selection=True,use_active_scene=True,export_materials='EXPORT',
        export_normals=True,export_tangents=True,export_texcoords=True,
        export_apply=False,export_animations=False,export_current_frame=True,export_skins=False,export_morph=False,
        export_extras=False,export_cameras=False,export_lights=False,export_yup=True,
        export_image_format='AUTO',export_draco_mesh_compression_enable=False,
        will_save_settings=False)
    return bpy.ops.export_scene.gltf('EXEC_DEFAULT',**{k:v for k,v in options.items() if k in properties})


def export(context,obj,filepath):
    images=validate(obj)
    if not filepath or not filepath.strip():raise RuntimeError('Choose a destination filename for the GLB export.')
    destination=Path(bpy.path.abspath(filepath))
    if destination.suffix.lower()!='.glb':destination=destination.with_suffix('.glb')
    if not destination.parent.is_dir():raise RuntimeError('Choose an existing, writable export destination folder.')
    staging=destination.with_name('.'+destination.stem+'.bakeworks_'+uuid.uuid4().hex+'.glb')
    keys=('objects','scenes','collections','meshes','materials','node_groups','images','worlds')
    before={key:set(getattr(bpy.data,key)) for key in keys}
    scene=context.window.scene;view_layer=context.window.view_layer
    selected=list(context.selected_objects);active=view_layer.objects.active
    wm=context.window_manager;workspace=None
    try:
        wm.progress_begin(0,100)
        workspace=tempfile.TemporaryDirectory(prefix='bakeworks_glb_')
        deps=context.evaluated_depsgraph_get();evaluated=obj.evaluated_get(deps)
        mesh=bpy.data.meshes.new_from_object(evaluated,preserve_all_data_layers=True,depsgraph=deps)
        if not mesh.polygons:raise RuntimeError('The evaluated baked output has no faces.')
        if any(len(p.vertices)>4 for p in mesh.polygons):raise RuntimeError('The baked output has been edited to contain n-gons. Export requires the triangle/quad topology used for baking.')
        if len(mesh.uv_layers)!=1 or mesh.uv_layers.active.name!=obj.data.uv_layers.active.name:
            raise RuntimeError('Evaluated modifiers changed the baked UV atlas.')
        # Native glTF uses the same Blender loop triangulation and MikkTSpace
        # frames as the baking rasterizer. Do not apply another triangulator.
        mesh.calc_loop_triangles();mesh.calc_tangents(uvmap=mesh.uv_layers.active.name)
        work=bpy.data.scenes.new('BakeWorks_GLB_Export')
        copy=bpy.data.objects.new(obj.name+'_GLB',mesh);copy.matrix_world=evaluated.matrix_world.copy()
        work.collection.objects.link(copy)
        mesh.materials.clear();mesh.materials.append(_material(obj,images,Path(workspace.name)))
        for polygon in mesh.polygons:polygon.material_index=0
        layer=work.view_layers[0];layer.objects.active=copy;copy.select_set(True,view_layer=layer)
        wm.progress_update(40)
        # Bind native traversal to the private scene and selection. The native
        # exporter switches window scenes internally; finally restores them.
        with context.temp_override(scene=work,view_layer=layer,active_object=copy,object=copy,
                                   selected_objects=[copy],selected_editable_objects=[copy]):
            result=_native_export(context,staging)
        if 'FINISHED' not in result:raise ExportCancelled('GLB export cancelled; the existing asset and destination were preserved.')
        if not staging.is_file():raise RuntimeError('The native glTF exporter did not produce a GLB file.')
        with staging.open('rb') as stream:header=stream.read(12)
        if len(header)!=12 or struct.unpack('<4sII',header)!=(b'glTF',2,staging.stat().st_size):
            raise RuntimeError('The native exporter produced an incomplete GLB; the destination was preserved.')
        wm.progress_update(95);os.replace(staging,destination)
        return destination
    finally:
        if context.window.scene!=scene:context.window.scene=scene
        if context.window.view_layer!=view_layer:context.window.view_layer=view_layer
        # User selection is never used as the export selection.
        for item in list(context.selected_objects):item.select_set(False)
        for item in selected:
            if item.name in view_layer.objects:item.select_set(True)
        view_layer.objects.active=active
        for key in keys:
            container=getattr(bpy.data,key)
            for item in list(container):
                if item not in before[key]:container.remove(item,do_unlink=True)
        try:
            staging.unlink(missing_ok=True)
            if workspace:workspace.cleanup()
        finally:wm.progress_end()
