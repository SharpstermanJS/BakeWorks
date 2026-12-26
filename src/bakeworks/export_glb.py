"""Isolated, native glTF export of an existing BakeWorks atlas asset."""
import os
from pathlib import Path
import struct
import tempfile
import uuid
import json
import hashlib
import shutil
import bpy
import numpy as np
from . import pixels,features,export_profiles

MAPS=('Base Color','Roughness','Metallic','Normal','Emission','Ao')
MATERIAL_HANDLING=('SINGLE','PRESERVE_TRANSMISSION')
last_export_report={}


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
    if not normal or any(n.space!='TANGENT' or n.uv_map!=obj.data.uv_layers.active.name for n in normal):
        raise RuntimeError('Missing or changed tangent-normal UV metadata. Restore the baked Normal Map node and its atlas binding.')
    if any(n.type=='GROUP' and not n.node_tree.name.lower().startswith(('gltf material output','gltf settings')) for n in nodes):
        raise RuntimeError('Edited shader node groups are not supported by Export GLB. Use the completed BakeWorks material.')
    return images


def extra_channels(obj):
    """Describe format-specific differences rather than silently dropping lobes."""
    shader=next((n for n in obj.data.materials[0].node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
    if shader is None:return []
    result=[]
    for name,value in (('Diffuse Roughness',0.),('Coat IOR',1.5),('Coat Tint',(1.,1.,1.,1.))):
        if name not in shader.inputs:continue
        actual=features.constant(shader.inputs[name])
        if actual is None or not np.allclose(actual,value,atol=1e-6):result.append(name)
    return result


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


def _material(obj,images,workspace,cache=None,profile=None,material_handling='SINGLE'):
    cache={} if cache is None else cache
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
                copies[original]=cache.get(original) or original.copy();cache[original]=copies[original]
                if original.is_dirty or original.source=='GENERATED':
                    copies[original].pixels.foreach_set(_pixels(original).ravel())
            node.image=copies[original]
    textures={n.label:n for n in nodes if n.type=='TEX_IMAGE'}
    transmission=export_profiles._field(obj.data.materials[0],'Transmission Weight')
    if material_handling=='PRESERVE_TRANSMISSION' and transmission is not None and np.max(transmission)>1e-6:
        key=('transmission_ao',images['Ao'].as_pointer())
        if key not in cache:
            values=_pixels(textures['Ao'].image).copy();factor=np.asarray(1-np.clip(transmission,0,1),np.float32)[...,None]
            values[...,:3]=1-(1-values[...,:3])*factor
            cache[key]=_png_image(workspace,'Transmission_AO',values,'Non-Color')
        textures['Ao'].image=cache[key]
    # Diffuse roughness, coat tint and coat IOR have no equivalent in glTF's
    # clearcoat model. Their retained Blender data and differences are reported.
    overrides=[('Diffuse Roughness',0.),('Coat IOR',1.5),('Coat Tint',(1.,1.,1.,1.))]
    if profile:
        overrides.append(('IOR',profile['ior']))
        if not profile['transmission']:overrides.append(('Transmission Weight',0.))
        if not profile['coat']:
            overrides.extend([('Coat Weight',0.),('Coat Roughness',.03)])
            for link in list(shader.inputs['Coat Normal'].links):links.remove(link)
    for socket_name,value in overrides:
        socket=shader.inputs.get(socket_name)
        if socket:
            for link in list(socket.links):links.remove(link)
            socket.default_value=value
    for label,socket in (('Base Color','Base Color'),('Roughness','Roughness'),('Metallic','Metallic')):
        links.new(textures[label].outputs['Color'],shader.inputs[socket])
    for n in list(nodes):
        if n.type=='MIX_RGB' and n.label=='Geometric AO (albedo texture remains unlit)':nodes.remove(n)
    for normal in [n for n in nodes if n.type=='NORMAL_MAP']:
        if not normal.inputs['Color'].is_linked:continue
        tex=normal.inputs['Color'].links[0].from_node
        label='Coat Normal' if normal.label=='Coat Normal' else 'Normal'
        if label not in textures:label='Normal'
        tex=textures[label]
        if obj['bakeworks_normal_y']=='DIRECTX':
            key=('opengl',tex.image.as_pointer())
            if key not in cache:
                values=_pixels(tex.image).copy();values[...,1]=1-values[...,1]
                cache[key]=_png_image(workspace,'OpenGL_'+label.replace(' ','_'),values,'Non-Color')
            tex.image=cache[key]
        links.new(tex.outputs['Color'],normal.inputs['Color'])
    # PNG/JPEG glTF emission is LDR; retain HDR magnitude as the native
    # KHR_materials_emissive_strength factor instead of clipping the EXR.
    key=('emission',images['Emission'].as_pointer())
    values=_pixels(textures['Emission'].image).copy()
    if np.any(values[...,:3]<0):raise RuntimeError('Negative baked emission cannot be represented by glTF.')
    strength=max(1.,float(values[...,:3].max()))
    values[...,:3]/=strength
    if key not in cache:cache[key]=_png_image(workspace,'Emission',values,'sRGB')
    textures['Emission'].image=cache[key]
    links.new(textures['Emission'].outputs['Color'],shader.inputs['Emission Color'])
    shader.inputs['Emission Strength'].default_value=strength
    group=bpy.data.node_groups.new('glTF Material Output','ShaderNodeTree')
    group.interface.new_socket(name='Occlusion',in_out='INPUT',socket_type='NodeSocketFloat')
    group.nodes.new('NodeGroupInput');group.nodes.new('NodeGroupOutput')
    output=nodes.new('ShaderNodeGroup');output.node_tree=group
    links.new(textures['Ao'].outputs['Color'],output.inputs['Occlusion'])
    if profile and profile.get('thickness_image'):
        group.interface.new_socket(name='Thickness',in_out='INPUT',socket_type='NodeSocketFloat')
        tex=nodes.new('ShaderNodeTexImage');tex.image=profile['thickness_image']
        scale=nodes.new('ShaderNodeMath');scale.operation='MULTIPLY';scale.inputs[1].default_value=profile['thickness_factor']
        links.new(tex.outputs['Color'],scale.inputs[0]);links.new(scale.outputs[0],output.inputs['Thickness'])
    return material


def _finalize_glb(path,factors,report):
    """Preserve scalar coat roughness across native exporter default handling."""
    data=path.read_bytes();offset=12;document=None;binary=b''
    while offset<len(data):
        size,kind=struct.unpack_from('<II',data,offset);offset+=8;chunk=data[offset:offset+size];offset+=size
        if kind==0x4e4f534a:document=json.loads(chunk)
        elif kind==0x004e4942:binary=chunk
    for material in document.get('materials',[]):
        entry=factors.get(material.get('name'),{});ext=material.get('extensions',{})
        if entry.get('coat') is False:ext.pop('KHR_materials_clearcoat',None)
        if 'KHR_materials_clearcoat' in ext and entry.get('coat_roughness') is not None:
            ext['KHR_materials_clearcoat']['clearcoatRoughnessFactor']=entry['coat_roughness']
        spec=ext.get('KHR_materials_specular',{})
        if spec.get('specularFactor',0)>1:
            spec['specularFactor']=1.;report['approximations'].append('glTF specular factor is limited to 1; source intensity above that range is clamped. Original Blender data is retained.')
    if not any('KHR_materials_clearcoat' in m.get('extensions',{}) for m in document.get('materials',[])):
        for key in ('extensionsUsed','extensionsRequired'):
            if key in document:document[key]=[e for e in document[key] if e!='KHR_materials_clearcoat']
    # Some exporter versions produce identical embedded images for different
    # material slots. Share those bytes and image records without changing UVs.
    images=document.get('images',[]);image_views={i['bufferView'] for i in images if 'bufferView' in i}
    new_binary=bytearray();views=[];view_map={};seen_views={}
    for index,view in enumerate(document.get('bufferViews',[])):
        start=view.get('byteOffset',0);payload=binary[start:start+view['byteLength']]
        key=hashlib.sha256(payload).digest() if index in image_views else None
        if key is not None and key in seen_views:view_map[index]=seen_views[key];continue
        new_binary.extend(b'\0'*((-len(new_binary))%4));record=dict(view);record['byteOffset']=len(new_binary)
        view_map[index]=len(views);views.append(record);new_binary.extend(payload)
        if key is not None:seen_views[key]=view_map[index]
    def remap(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key=='bufferView':value[key]=view_map[item]
                else:remap(item)
        elif isinstance(value,list):
            for item in value:remap(item)
    remap(document);document['bufferViews']=views
    unique=[];image_map={};seen={}
    for index,entry in enumerate(images):
        key=(entry.get('bufferView'),entry.get('mimeType'))
        if key not in seen:seen[key]=len(unique);unique.append(entry)
        image_map[index]=seen[key]
    document['images']=unique
    for texture in document.get('textures',[]):
        if 'source' in texture:texture['source']=image_map[texture['source']]
    binary=bytes(new_binary);document['buffers'][0]['byteLength']=len(binary)
    report['embedded_image_count']=len(unique);report['extensions_used']=document.get('extensionsUsed',[])
    document.setdefault('asset',{}).setdefault('extras',{})['BakeWorks']=report
    payload=json.dumps(document,separators=(',',':'),ensure_ascii=True).encode('utf-8');payload+=b' '*((-len(payload))%4)
    binary+=b'\0'*((-len(binary))%4)
    size=12+8+len(payload)+8+len(binary)
    path.write_bytes(struct.pack('<4sII',b'glTF',2,size)+struct.pack('<II',len(payload),0x4e4f534a)+payload+struct.pack('<II',len(binary),0x004e4942)+binary)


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


def export(context,obj,filepath,material_handling='SINGLE'):
    global last_export_report
    if material_handling not in MATERIAL_HANDLING:raise RuntimeError('Choose Single Material or Preserve Transmission for GLB export.')
    features.reset()
    images=validate(obj)
    if not filepath or not filepath.strip():raise RuntimeError('Choose a destination filename for the GLB export.')
    destination=Path(bpy.path.abspath(filepath))
    if destination.suffix.lower()!='.glb':destination=destination.with_suffix('.glb')
    if not destination.parent.is_dir():raise RuntimeError('Choose an existing, writable export destination folder.')
    staging=destination.with_name('.'+destination.stem+'.bakeworks_'+uuid.uuid4().hex+'.glb')
    report_path=destination.with_suffix('.bakeworks.json');report_staging=staging.with_suffix('.json')
    if report_path.exists():
        try:owned=json.loads(report_path.read_text(encoding='utf-8')).get('generator')=='BakeWorks'
        except (ValueError,OSError):owned=False
        if not owned:raise RuntimeError(f'Export report destination already contains another file: {report_path}')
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
        single_notes=[]
        if material_handling=='SINGLE':profiles,single_notes=export_profiles.single(mesh,obj.data.materials[0])
        else:profiles=export_profiles.groups(mesh,obj.data.materials[0])
        cache={};factors={}
        report={'generator':'BakeWorks','version':'0.4.6','material_handling':material_handling,
                'shared_uv_atlas':True,'material_slots':len(profiles),'profiles':[],
                'approximations':single_notes,'importer_notes':[]}
        if any(p['coat'] or p['transmission'] or abs(p['ior']-1.5)>1e-6 for p in profiles):
            report['importer_notes'].append('Substance 3D Painter 12.2.1 imports standard PBR maps into fill layers but does not automatically bind glTF coat, transmission or IOR. Those channels need explicit shader/channel setup using the retained maps and values; transmission must not be substituted with opacity.')
        if any(p['transmission'] for p in profiles):report['approximations'].append('AO contribution is faded out by transmission to avoid treating geometric occlusion as glass absorption. The original geometric AO map remains in the Blender asset.')
        omitted=extra_channels(obj)
        if omitted:report['approximations'].append('glTF cannot express Blender '+', '.join(omitted)+' exactly. Those inputs remain in the Blender asset and baked maps.')
        shader=next(n for n in obj.data.materials[0].node_tree.nodes if n.type=='BSDF_PRINCIPLED')
        report['retained_blender_inputs']={}
        for name in ('Coat Weight','Coat Roughness','Coat IOR','Coat Tint','Transmission Weight','IOR','Alpha','Specular IOR Level','Specular Tint','Diffuse Roughness'):
            socket=shader.inputs.get(name)
            if socket is None:continue
            value=features.constant(socket)
            if value is not None:
                report['retained_blender_inputs'][name]={'constant':value}
            elif socket.is_linked and socket.links[0].from_node.type=='TEX_IMAGE':
                image=socket.links[0].from_node.image
                report['retained_blender_inputs'][name]={'baked_map':Path(image.filepath).name}
        specular=export_profiles._field(obj.data.materials[0],'Specular IOR Level')
        if specular is not None and np.max(specular)>.500001:
            report['approximations'].append('glTF specular intensity cannot exceed its physical maximum (Blender Specular IOR Level 0.5); larger values can be clamped by the native exporter. The Blender asset retains the original intensity.')
        thin=bool(features.constant(shader.inputs['Thin Wall'])) if 'Thin Wall' in shader.inputs else False
        glass_faces=[face for profile in profiles if profile['transmission'] for face in profile['faces']]
        thickness_image=None;thickness_factor=0
        if glass_faces and not thin:
            res=images['Normal'].size[0]
            values,thickness_factor,diagnostic=export_profiles.thickness(mesh,glass_faces,res,int(obj.get('bakeworks_padding',2)))
            if thickness_factor>0:thickness_image=_png_image(Path(workspace.name),'Thickness',values,'Non-Color')
            report['volume_thickness']=diagnostic
            report['approximations'].append('GLB volume thickness is estimated along geometric normals at triangle centers; refraction/attenuation accuracy depends on the importing renderer. Blender retains its original mesh-based solid transmission.')
        mesh.materials.clear()
        for index,profile in enumerate(profiles):
            if profile['transmission'] and thickness_image:
                profile.update(thickness_image=thickness_image,thickness_factor=thickness_factor)
            material=_material(obj,images,Path(workspace.name),cache,profile,material_handling);material.name=obj.name+('_Glass' if profile['transmission'] else '_Surface')+'_'+str(index+1)
            mesh.materials.append(material)
            for face in profile['faces']:mesh.polygons[face].material_index=index
            p=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
            factors[material.name]={'coat':profile['coat'],'coat_roughness':None if p.inputs['Coat Roughness'].is_linked else float(p.inputs['Coat Roughness'].default_value)}
            report['profiles'].append({'name':material.name,'faces':len(profile['faces']),'transmission':profile['transmission'],'coat':profile['coat'],'ior':profile['ior']})
            if profile['transmission'] and profile['coat']:
                report['importer_notes'].append('This material combines coat and transmission. Some stock importers, including Unreal 5.7 legacy Interchange parents, choose Transmission over ClearCoat; verify the coating or use a layered/Substrate material. The GLB carries both features.')
        layer=work.view_layers[0];layer.objects.active=copy;copy.select_set(True,view_layer=layer)
        wm.progress_update(40)
        # Bind native traversal to the private scene and selection. The native
        # exporter switches window scenes internally; finally restores them.
        with context.temp_override(scene=work,view_layer=layer,active_object=copy,object=copy,
                                   selected_objects=[copy],selected_editable_objects=[copy]):
            result=_native_export(context,staging)
        if 'FINISHED' not in result:raise ExportCancelled('GLB export cancelled; the existing asset and destination were preserved.')
        if not staging.is_file():raise RuntimeError('The native glTF exporter did not produce a GLB file.')
        _finalize_glb(staging,factors,report)
        with staging.open('rb') as stream:header=stream.read(12)
        if len(header)!=12 or struct.unpack('<4sII',header)!=(b'glTF',2,staging.stat().st_size):
            raise RuntimeError('The native exporter produced an incomplete GLB; the destination was preserved.')
        report_staging.write_text(json.dumps(report,indent=2),encoding='utf-8')
        backup=Path(workspace.name)/'previous.glb'
        if destination.exists():shutil.copy2(destination,backup)
        wm.progress_update(95);os.replace(staging,destination)
        try:os.replace(report_staging,report_path)
        except OSError:
            if backup.exists():os.replace(backup,destination)
            else:destination.unlink(missing_ok=True)
            raise
        last_export_report=report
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
            report_staging.unlink(missing_ok=True)
            if workspace:workspace.cleanup()
        finally:wm.progress_end()
