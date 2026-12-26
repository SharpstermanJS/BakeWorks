"""Selected-asset Bake engine. UI and worker are adapters around this module.

Evaluated source objects retain their own coordinate/UV context. Only the
destination is joined/unwrapped. No source mesh or material is edited.
"""
import bpy
import json
import time
import tempfile
from contextlib import nullcontext
from pathlib import Path
import numpy as np
from mathutils import Vector
from . import materials, pixels, atlas, receivers, features, decal_receivers, target as target_tools
from .errors import BakeFailure

class Cancelled(Exception):
    pass


def projection_error(missing,names,owners=None,target_name=None,stage='after edge recovery'):
    """Keep projection diagnostics in the worker log, not the artist's error."""
    details={'stage':stage,'mode':'TARGET' if target_name else 'BAKE',
             'missed_texture_pixels':int(missing.sum()),'selected_sources':list(names)}
    if target_name:
        summary='Unable to bake onto the target. Check alignment and cage settings.'
        context='Target: '+target_name
        details['target']=target_name
        message=(f'Unable to bake onto the target. BakeWorks could not match part of "{target_name}" '
                 'to the selected source surfaces. Check that the source and target line up, then review '
                 'the Bake to Target cage and distance settings.')
    else:
        summary='Unable to bake this geometry. Check bevels and twisted or overlapping faces.'
        affected={}
        if owners is not None:
            values,counts=np.unique(owners[missing],return_counts=True)
            for index,count in zip(values,counts):
                name=names[int(index)] if 0<=int(index)<len(names) else 'Unknown source'
                affected[name]=affected.get(name,0)+int(count)
        details['missed_pixels_by_object']=affected
        labels=list(affected)
        objects=', '.join(f'"{name}"' for name in labels[:3]) or 'the selected asset'
        if len(labels)>3:objects+=f' and {len(labels)-3} other objects'
        context='Affected object'+('s' if len(labels)>1 else '')+': '+(', '.join(labels) or 'Selected asset')
        message=(f'Unable to bake this geometry. BakeWorks could not reliably bake part of {objects}. '
                 'Check bevels and twisted or overlapping faces, or try a Triangulate modifier at the '
                 'end of the modifier stack on a duplicate.')
    print('BakeWorks projection diagnostics: '+json.dumps(details),flush=True)
    return BakeFailure(summary,context+'\n\n'+message+' Your original objects have not been changed. Open the full log for technical details.')


def select(scene,objects,active):
    for obj in scene.objects:obj.select_set(False)
    for obj in objects:obj.select_set(True)
    bpy.context.view_layer.objects.active=active


def bounds(objects):
    pts=[o.matrix_world@Vector(p) for o in objects for p in o.bound_box]
    low=Vector(tuple(min(p[i] for p in pts) for i in range(3)))
    high=Vector(tuple(max(p[i] for p in pts) for i in range(3)))
    return max((high-low).length,1e-3)


def snapshot(source,collection,realize):
    dup=source.copy();dup.data=source.data.copy();collection.objects.link(dup)
    mod=dup.modifiers.new('BakeWorks Realize','NODES');mod.node_group=realize
    bpy.context.view_layer.update();deps=bpy.context.evaluated_depsgraph_get()
    mesh=bpy.data.meshes.new_from_object(dup.evaluated_get(deps),preserve_all_data_layers=True,depsgraph=deps)
    if hasattr(source.data,'texspace_location'):
        mesh.use_auto_texspace=False
        mesh.texspace_location=source.data.texspace_location
        mesh.texspace_size=source.data.texspace_size
    bpy.data.objects.remove(dup,do_unlink=True)
    result=bpy.data.objects.new('BW_source_'+source.name,mesh)
    result.color=source.color;result.pass_index=source.pass_index
    for key in source.keys():
        try:result[key]=source[key]
        except TypeError:pass
    result.matrix_world=source.matrix_world.copy()
    result.hide_viewport=False;result.hide_render=False;collection.objects.link(result);result.hide_set(False)
    used={p.material_index for p in mesh.polygons}
    cache={};matcache={}
    for index in used:
        if index>=len(mesh.materials) or not mesh.materials[index]:
            raise RuntimeError(f'{source.name}: evaluated faces have no material in slot {index}. Assign a Principled material.')
        mat=mesh.materials[index]
        if mat not in matcache:matcache[mat]=materials.copy_material(mat,source,cache)
        mesh.materials[index]=matcache[mat]
    return result


def is_decal(source,copy):
    role=source.get('bakeworks_role','AUTO')
    if role=='BASE':return False
    if role=='DECAL':return True
    me=copy.data
    if not me.polygons:return False
    n=me.polygons[0].normal
    planar=all(abs(p.normal.dot(n))>.999 for p in me.polygons)
    alpha=any(materials.constant(materials.validate(m).inputs['Alpha']) not in (1.0,(1.0,1.0,1.0,1.0))
              for m in me.materials if m)
    return planar and alpha


def source_mats(objects):
    return list({o.data.materials[index] for o in objects for index in {p.material_index for p in o.data.polygons} if o.data.materials[index]})


def bake(scene,target,sources,res,channel,checkpoint,weighted=False):
    started=time.monotonic()
    checkpoint()
    mats=source_mats(sources)
    if channel in materials.CHANNELS and channel!='alpha' and mats:
        values=[]
        for mat in mats:
            p=next(n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
            socket,kind=materials.CHANNELS[channel];value=materials.constant(p.inputs[socket])
            if kind=='VALUE':value=features.scalar(value)
            elif isinstance(value,tuple):value=value[:3]
            if value is not None:
                value=np.asarray(value,dtype=np.float32)
                if channel=='emission':
                    strength=features.scalar(materials.constant(p.inputs['Emission Strength']))
                    value=value*strength if strength is not None else None
                if weighted and channel in materials.COAT_PARAMETERS:
                    coat=features.scalar(materials.constant(p.inputs['Coat Weight']))
                    value=value*coat if coat is not None else None
                if weighted and channel!='alpha' and value is not None:
                    alpha=features.scalar(materials.constant(p.inputs['Alpha']))
                    if np.all(value==0):pass
                    elif alpha is None:value=None
                    else:value=value*np.clip(alpha,0,1)
            values.append(value)
        if (all(v is not None and np.isfinite(v).all() for v in values)
            and all(np.array_equal(v,values[0]) for v in values)
            and (not weighted or np.all(values[0]==0))):
            scene['_bw_constant_fills']=int(scene.get('_bw_constant_fills',0))+1
            return np.broadcast_to(values[0],(res,res,3)).copy()
    if channel!='ao':
        for mat in mats:materials.route(mat,channel,weighted)
    image=bpy.data.images.new('BW_pass_'+channel,res,res,alpha=True,float_buffer=True)
    image.colorspace_settings.name='Non-Color'
    material=target.data.materials[0]
    for node in material.node_tree.nodes:node.select=False
    node=material.node_tree.nodes.new('ShaderNodeTexImage');node.image=image;node.select=True;material.node_tree.nodes.active=node
    select(scene,[target]+sources,target)
    scene.render.bake.use_selected_to_active=bool(sources)
    try:
        native_normal=channel in ('normal_native','coat_normal_native')
        with features.normal_pass(mats,coat=channel=='coat_normal_native') if native_normal else nullcontext():
            bpy.ops.object.bake(type='NORMAL' if native_normal else ('AO' if channel=='ao' else 'EMIT'))
        scene['_bw_native_passes']=int(scene.get('_bw_native_passes',0))+1
        durations=dict(scene.get('_bw_pass_seconds',{}));durations[channel]=durations.get(channel,0.)+time.monotonic()-started;scene['_bw_pass_seconds']=durations
        checkpoint()
        result=pixels.read_image(image)
    finally:
        material.node_tree.nodes.remove(node)
        bpy.data.images.remove(image)
    return result


def bake_components(scene,target,copies,indices,names,res,channels,owners,valid,checkpoint,stage):
    """Sample each output component from its own source in the final atlas."""
    data={};coverage=np.zeros((res,res),bool);records=[]
    passes=['normal_native']+(['coat_normal_native'] if target.get('_bw_coat_separate') else [])+channels
    for obj in copies:obj.hide_render=True
    target.hide_render=True
    try:
        for number,index in enumerate(indices):
            checkpoint();source=copies[index];source.hide_render=False
            receiver,record=receivers.component(target,index,scene.collection)
            try:
                mask=valid&(owners==index)
                stage('Checking base projection coverage / '+names[index],.19+.33*number/len(indices))
                hits=bake(scene,receiver,[source],res,'coverage',checkpoint)[...,0]>.5
                coverage[mask]=hits[mask]
                record.update(source=names[index],owned_texels=int(mask.sum()),missed_texels=int((mask&~hits).sum()))
                for step,channel in enumerate(passes):
                    stage('Baking base '+channel.replace('_',' ')+' / '+names[index],
                          .19+.33*(number+(step+1)/(len(passes)+1))/len(indices))
                    if channel=='coat_normal_native' and source.get('_bw_coat_mode') in ('NONE','BASE'):
                        sample=base_normal
                    else:sample=bake(scene,receiver,[source],res,channel,checkpoint)
                    if channel=='normal_native':base_normal=sample
                    if channel not in data:data[channel]=np.zeros_like(sample)
                    data[channel][mask]=sample[mask]
                records.append(record)
            finally:
                mesh=receiver.data;bpy.data.objects.remove(receiver,do_unlink=True);bpy.data.meshes.remove(mesh)
                source.hide_render=True
    finally:
        target.hide_render=False
    return data,coverage,records


def resample_edges(scene,target,copies,indices,data,known,valid,owners,charts,frames,res,checkpoint,stage,target_mode):
    """Recover a few projection pixels from samples inside their footprint.

    A 64-square crop covers three destination pixels: enough subpixel samples
    for tiny charts, without allocating another full-resolution atlas. Source
    coordinates stay unchanged. Uniform receiver UV scale preserves handedness.
    """
    missing=np.argwhere(valid&~known);records=[]
    if len(missing)>16:return records
    eligible=pixels.edge_band(valid,charts)
    if not target_mode:
        # Retry at most sixteen native projection gaps inside their own UV
        # footprints, including interior gaps. A replacement still needs an
        # actual hit from this component's source in this pixel, on the same
        # shading chart. Larger gaps and pixels with no source hit stay errors.
        eligible|=valid&~known
    labels=atlas.face_charts(target.data,split_normals=True)
    original_uv=atlas.coordinates(target.data)
    hidden={o:o.hide_render for o in copies};target_hidden=target.hide_render
    original_cage=scene.render.bake.cage_object
    target.hide_render=True
    try:
        for y,x in missing:
            checkpoint()
            if not eligible[y,x]:continue
            chosen=[copies[i] for i in indices] if target_mode else [copies[int(owners[y,x])]]
            for obj in copies:obj.hide_render=obj not in chosen
            faces=[]
            for face in target.data.polygons:
                if labels[face.index]!=charts[y,x]:continue
                uv=original_uv[list(face.loop_indices)]*res
                if np.all(uv.max(0)>=np.array((x-1,y-1))) and np.all(uv.min(0)<=np.array((x+2,y+2))):faces.append(face.index)
            if not faces:continue
            receiver,_=receivers.subset(target,faces,scene.collection)
            face_labels=labels[faces];cage=None
            try:
                stage(f'Resampling projection pixel ({x}, {y})',.525)
                if scene.render.bake.use_cage:
                    cage=receivers.recovery_cage(target,receiver,scene.collection,scene.render.bake.cage_extrusion,original_cage)
                    scene.render.bake.cage_object=cage
                uv=atlas.coordinates(receiver.data)
                crop=(uv*res-np.array((x-1,y-1)))/3
                receiver.data.uv_layers.active.data.foreach_set('uv',crop.astype(np.float32).ravel())
                high_frames,_,high_valid,_,high_charts=pixels.raster(receiver.data,64,checkpoint,
                    include_charts=True,face_labels=face_labels)
                hit=bake(scene,receiver,chosen,64,'coverage',checkpoint)[...,0]>.5
                yy,xx=np.mgrid[:64,:64]
                mask=hit&high_valid&(high_charts==charts[y,x])
                mask&=(np.floor((xx+.5)*3/64)==1)&(np.floor((yy+.5)*3/64)==1)
                if not mask.any():continue
                samples={}
                if 'source_id' in data:
                    samples['source_id']=bake(scene,receiver,chosen,64,'source_id',checkpoint)
                    ids=np.rint(samples['source_id'][...,0]).astype(np.int32)
                    values,counts=np.unique(ids[mask],return_counts=True)
                    mask&=ids==values[counts.argmax()]
                for channel,array in data.items():
                    checkpoint()
                    sample=samples[channel] if channel in samples else bake(scene,receiver,chosen,64,channel,checkpoint)
                    if channel in ('normal_native','coat_normal_native'):
                        world=np.einsum('...ij,...j->...i',high_frames[mask],pixels.unit(sample[mask]*2-1))
                        normal=pixels.unit(world.mean(0))
                        array[y,x]=pixels.unit(frames[y,x].T@normal)*.5+.5
                    else:array[y,x]=sample[mask].mean(0)
                known[y,x]=True
                records.append({'x':int(x),'y':int(y),'chart':int(charts[y,x]),'samples':int(mask.sum()),
                                'receiver_faces':len(faces),'source_indices':indices if target_mode else [int(owners[y,x])]})
            finally:
                scene.render.bake.cage_object=original_cage
                if cage:
                    mesh=cage.data;bpy.data.objects.remove(cage,do_unlink=True);bpy.data.meshes.remove(mesh)
                mesh=receiver.data;bpy.data.objects.remove(receiver,do_unlink=True);bpy.data.meshes.remove(mesh)
    finally:
        for obj,value in hidden.items():obj.hide_render=value
        scene.render.bake.cage_object=original_cage
        target.hide_render=target_hidden
    return records


def validate_decal_coverage(work,target,copies,selected,plans,owners,valid,res,projection,
                            workspace,checkpoint,stage,target_mode=False):
    """Cache real alpha coverage before any normal/material payload passes."""
    jobs=[];original=(work.render.bake.cage_extrusion,work.render.bake.max_ray_distance)
    hidden={o:o.hide_render for o in copies}
    try:
        for o in copies:o.hide_render=True
        work.render.bake.cage_extrusion=max(projection,original[0]) if target_mode else projection
        work.render.bake.max_ray_distance=max(projection*2,original[1]) if target_mode else projection*2
        ordered=sorted(plans,key=lambda i:(int(selected[i].get('bakeworks_priority',0)),selected[i].name.casefold()))
        for i in ordered:
            checkpoint();source=copies[i];source.hide_render=False
            try:
                name=selected[i].name
                stage('Validating decal coverage / '+name,.19)
                alpha=np.clip(bake(work,target,[source],res,'alpha',checkpoint)[...,0],0,1)
            finally:source.hide_render=True
            records=[]
            for group in plans[i]:
                checkpoint();receiver=group['receiver']
                covered=int(((alpha>1e-6)&valid&(owners==receiver)).sum())
                if not covered:
                    raise RuntimeError(f'{name}: zero decal coverage on verified receiver {selected[receiver].name}. Check alpha, placement and decal distance; assign bakeworks_receiver if needed. Bake stopped before material passes.')
                records.append({'receiver':receiver,'pieces':group['pieces'],'covered_pixels':covered})
            raw=int(((alpha>1e-6)&valid).sum());allowed=[g['receiver'] for g in plans[i]]
            # Source ownership on Bake to Target can still receive the existing
            # subpixel edge repair. Apply its final ownership mask at composite.
            path=Path(workspace)/f'{len(jobs)}.npy';np.save(path,alpha)
            # Keep the entire evaluated source: splitting a shader source can
            # change attributes, Generated coordinates and geometry-driven nodes.
            jobs.append({'index':i,'receivers':allowed,'source':source,'alpha_path':path,
                'records':records,'raw_covered_pixels':raw})
    finally:
        work.render.bake.cage_extrusion,work.render.bake.max_ray_distance=original
        for o,value in hidden.items():o.hide_render=value
    return jobs


def run(scene,names,output,settings,progress=lambda *args:None,cancelled=lambda:False):
    """Return a standalone asset-library .blend plus textures; clean all temp IDs."""
    started=time.monotonic();output=Path(output);settings=dict(settings);features.reset()
    original_scene=bpy.context.window.scene
    before={key:set(getattr(bpy.data,key)) for key in ('objects','scenes','collections','meshes','curves','materials','node_groups','images','worlds')}
    old_active=bpy.context.view_layer.objects.active
    old_selection=list(bpy.context.selected_objects)
    def checkpoint():
        if cancelled():raise Cancelled('Bake cancelled; sources were preserved.')
    def stage(text,factor):
        checkpoint();progress(text,factor)
    succeeded=False;written=[];created_output=not output.exists();alpha_workspace=None
    try:
        stage('Validating selected objects',.01)
        target_mode=settings.get('mode')=='TARGET'
        selected=settings.get('_source_objects') or [scene.objects.get(name) for name in names]
        if settings.get('_source_objects'):names=[obj.name for obj in selected]
        if not selected or any(o is None for o in selected):raise RuntimeError('Select at least one mesh or curve in Object Mode.')
        if any(o.type not in {'MESH','CURVE','SURFACE','FONT','META'} for o in selected):
            raise RuntimeError('Select geometry objects only. Deselect lights, cameras and empties.')
        if any(o.get('bakeworks_output') for o in selected):raise RuntimeError('Select the original asset, not a previous BakeWorks output.')
        if any(o.matrix_world.to_3x3().determinant()<=0 for o in selected):
            raise RuntimeError('Negative or zero object scale is unsupported. Apply/repair scale on a duplicate before baking.')
        res=int(settings.get('resolution',2048));manual_padding=bool(settings.get('override_padding',False))
        margin=int(settings.get('margin',8)) if manual_padding else atlas.automatic_padding(res)
        if not 64<=res<=8192 or not 0<=margin<=64:raise RuntimeError('Resolution must be 64–8192 and margin 0–64 pixels.')
        if output.exists() and any(output.iterdir()):raise RuntimeError(f'Output folder is not empty: {output}. Choose a new bake folder.')
        output.mkdir(parents=True,exist_ok=True)
        bpy.context.window.scene=scene
        temporary=bpy.data.collections.new('BW_capture');scene.collection.children.link(temporary)
        realize=bpy.data.node_groups.new('BW_realize','GeometryNodeTree')
        realize.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
        realize.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
        a=realize.nodes.new('NodeGroupInput');b=realize.nodes.new('GeometryNodeRealizeInstances');c=realize.nodes.new('NodeGroupOutput')
        realize.links.new(a.outputs['Geometry'],b.inputs['Geometry']);realize.links.new(b.outputs[0],c.inputs[0])
        copies=[];records=[]
        for index,source in enumerate(selected):
            stage('Capturing evaluated '+source.name,.02+.08*index/len(selected))
            copy=snapshot(source,temporary,realize)
            if not copy.data.polygons:raise RuntimeError(f'{source.name}: evaluation produced no mesh faces after realizing instances.')
            copies.append(copy)
            records.append({'name':source.name,'vertices':len(copy.data.vertices),'polygons':len(copy.data.polygons),'uvs':[u.name for u in copy.data.uv_layers]})
        used_materials=source_mats(copies)
        feature_plan=features.plan(used_materials);settings['_features']=feature_plan
        material_inventory={}
        for mat in used_materials:
            name=mat.get('bakeworks_source_material',mat.name)
            material_inventory[name]={'name':name,**features.plan([mat])}
        for copy in copies:copy['_bw_coat_mode']=features.plan(source_mats([copy]))['coat_normal']
        decal_indices=[i for i,(o,c) in enumerate(zip(selected,copies)) if is_decal(o,c)]
        base_indices=[i for i in range(len(copies)) if i not in decal_indices]
        if not base_indices:raise RuntimeError('No base surfaces found. Set a selected receiver\'s custom property bakeworks_role to BASE.')
        bases=[copies[i] for i in base_indices]
        span=bounds(bases)
        projection=float(settings.get('decal_distance',0)) or max(span*.015,.005)
        stage('Validating decal receivers',.105)
        plans,receiver_messages=decal_receivers.resolve(selected,copies,base_indices,decal_indices,projection,span,checkpoint)
        for message in receiver_messages:stage(message,.108)
        if feature_plan['coat'] and any(copies[i].get('_bw_coat_mode')!='NONE' or any(copies[g['receiver']].get('_bw_coat_mode')!='NONE' for g in plans[i]) for i in decal_indices):
            # Partial coverage can leave a base coat whose normal must not be
            # replaced by an uncoated decal's base normal.
            feature_plan['coat_normal']='SEPARATE'
        work=bpy.data.scenes.new('BW_work');bpy.context.window.scene=work
        work.frame_set(scene.frame_current,subframe=scene.frame_subframe)
        work.render.engine='CYCLES';work.cycles.device='CPU';work.cycles.samples=int(settings.get('samples',32))
        work.cycles.use_denoising=False;work.render.bake.margin=0;work.render.bake.use_clear=True
        work.render.bake.normal_space='TANGENT';work.render.bake.use_cage=True
        work.render.bake.cage_extrusion=max(span*.0005,.0001);work.render.bake.max_ray_distance=max(span*.001,.0002)
        for o in copies:
            temporary.objects.unlink(o);work.collection.objects.link(o)
        stage('Building shared destination geometry',.11)
        requested_margin=margin
        if target_mode:
            target=target_tools.capture(scene,work,settings,names,checkpoint)
            receivers.freeze_world(target)
            select(work,[target],target)
            stub=bpy.data.materials.new('BW_destination');stub.use_nodes=True;target.data.materials.append(stub)
            if settings.get('target_auto_uv',False):
                margin,packing_stats,uv_warnings=atlas.build(target,res,margin,checkpoint,manual=manual_padding)
            else:
                packing_stats=atlas.measure(target.data,res);uv_warnings=[]
                if packing_stats['island_count']==0:raise RuntimeError('Target UV atlas is empty.')
            projection_extrusion=float(settings.get('cage_extrusion',0)) or max(span*.02,.001)
            projection_ray=float(settings.get('max_ray_distance',0)) or max(span*.05,.002)
            work.render.bake.cage_extrusion=projection_extrusion
            work.render.bake.max_ray_distance=projection_ray
            custom_cage=target_tools.cage(scene,work,target,settings,checkpoint)
            if custom_cage:work.render.bake.cage_object=custom_cage
        else:
            targets=[]
            for i in base_indices:
                o=copies[i];t=bpy.data.objects.new('BW_target',o.data.copy());t.matrix_world=o.matrix_world.copy();work.collection.objects.link(t)
                attr=t.data.attributes.get('bw_source') or t.data.attributes.new('bw_source','INT','FACE')
                for item in attr.data:item.value=i
                receivers.freeze_world(t)
                targets.append(t)
            select(work,targets,targets[0]);bpy.ops.object.join();target=targets[0]
            for uv in list(target.data.uv_layers):target.data.uv_layers.remove(uv)
            target.data.uv_layers.new(name='BakeWorksUV')
            tri=target.modifiers.new('BW_triangulate','TRIANGULATE')
            if hasattr(tri,'keep_custom_normals'):tri.keep_custom_normals=True
            bpy.ops.object.modifier_apply(modifier=tri.name)
            target.data.materials.clear();stub=bpy.data.materials.new('BW_destination');stub.use_nodes=True;target.data.materials.append(stub)
            for p in target.data.polygons:p.material_index=0
            stage('Unwrapping and packing atlas',.14)
            select(work,[target],target)
            requested_margin=margin
            margin,packing_stats,uv_warnings=atlas.build(target,res,requested_margin,checkpoint,manual=manual_padding,repair_self_overlaps=True)
        target['bakeworks_padding']=margin
        target['_bw_coat_separate']=feature_plan['coat_normal']=='SEPARATE'
        target['bakeworks_uv_quality']=json.dumps(packing_stats)
        stage('Validating UVs and tangent frames',.18)
        if target_mode:
            from .triangulation import uv_validate
            uv_validate(target.data,checkpoint)
        normal_preservation=receivers.validate_normals(target.data)
        frames,owners,valid,uvstats,charts=pixels.raster(target.data,res,checkpoint,include_charts=True)
        uvstats.update(packing_stats)
        if target_mode and uvstats['degenerate_uv_triangles']:raise RuntimeError('Target UVs contain degenerate triangles; repair the atlas before baking.')
        for i in decal_indices:copies[i].hide_render=True
        data={};channel_list=feature_plan['channels'];base_sampling=[]
        decal_jobs=[]
        if plans:alpha_workspace=tempfile.TemporaryDirectory(prefix='bakeworks_decal_')
        if target_mode:
            stage('Checking base projection coverage',.19)
            base_coverage=bake(work,target,bases,res,'coverage',checkpoint)[...,0]>.5
            missed_count=int((valid&~base_coverage).sum())
            if missed_count>max(16,int(valid.sum()*.005)):
                raise projection_error(valid&~base_coverage,names,target_name=settings.get('target_name',target.name),stage='base projection coverage')
            for i in base_indices:
                for mat in source_mats([copies[i]]):mat['bw_owner']=i+1
            data['source_id']=bake(work,target,bases,res,'source_id',checkpoint)
            if plans:
                decal_jobs=validate_decal_coverage(work,target,copies,selected,plans,
                    np.rint(data['source_id'][...,0]).astype(np.int32)-1,valid,res,projection,alpha_workspace.name,checkpoint,stage,True)
            for index,channel in enumerate(['normal_native']+(['coat_normal_native'] if target.get('_bw_coat_separate') else [])+channel_list):
                stage('Baking base '+channel.replace('_',' '),.20+.32*index/(len(channel_list)+1))
                data[channel]=bake(work,target,bases,res,channel,checkpoint)
        else:
            if plans:
                decal_jobs=validate_decal_coverage(work,target,copies,selected,plans,owners,valid,res,
                    projection,alpha_workspace.name,checkpoint,stage)
            data,base_coverage,base_sampling=bake_components(work,target,copies,base_indices,names,res,
                channel_list,owners,valid,checkpoint,stage)
        missed=int((valid&~base_coverage).sum())
        edges=pixels.edge_band(valid,charts)
        known=pixels.repair(data,base_coverage,valid,charts,frames=frames,eligible=edges)
        isolated=int((valid&~known).sum())
        remaining=pixels.repair_isolated(data,known,valid,charts,frames=frames,max_distance=2,eligible=edges)
        edge_samples=[]
        if remaining:
            edge_samples=resample_edges(work,target,copies,base_indices,data,known,valid,owners,charts,frames,
                res,checkpoint,stage,target_mode)
            remaining=int((valid&~known).sum())
        if remaining:
            raise projection_error(valid&~known,names,owners,target_name=settings.get('target_name',target.name) if target_mode else None)
        if target_mode:owners=np.rint(data.pop('source_id')[...,0]).astype(np.int32)-1
        normal_tangent=pixels.unit(data.pop('normal_native')*2-1)
        normal_world=np.einsum('...ij,...j->...i',frames,normal_tangent)
        coat_world=np.einsum('...ij,...j->...i',frames,pixels.unit(data.pop('coat_normal_native')*2-1)) if 'coat_normal_native' in data else None
        # AO uses only final base geometry. Duplicate source meshes and floating
        # decal rectangles must not become AO occluders.
        for o in copies:o.hide_render=True
        stage('Baking geometric ambient occlusion',.53)
        if target_mode:
            for o in bases:o.hide_render=False
        data['ao']=bake(work,target,bases if target_mode else [],res,'ao',checkpoint)
        for o in copies:o.hide_render=True
        decal_stats=[]
        for order,job in enumerate(decal_jobs):
            i=job['index'];receiver_mask=np.isin(owners,job['receivers']);decal=job['source'];decal.hide_render=False
            work.render.bake.cage_extrusion=max(projection,projection_extrusion) if target_mode else projection;work.render.bake.max_ray_distance=max(projection*2,projection_ray) if target_mode else projection*2
            start=.56+.28*order/max(len(decal_jobs),1)
            stage('Projecting decal '+selected[i].name,start)
            a=np.load(job['alpha_path'])
            a[~valid|~receiver_mask]=0
            # Exact zero remains exact; payloads never contribute outside coverage.
            moment=bake(work,target,[decal],res,'normal_world',checkpoint,weighted=True)
            previous=normal_world.copy();normal_world=pixels.compose_normal(normal_world,moment,a)
            delta=float(np.abs(normal_world[a<=1e-6]-previous[a<=1e-6]).max()) if np.any(a<=1e-6) else 0.
            coat_payload=None;old_coat_weight=None;new_coat_weight=None
            if feature_plan['coat']:
                old_coat_weight=data['coat_weight'][...,0].copy()
                coat_payload=bake(work,target,[decal],res,'coat_weight',checkpoint,weighted=True)
                coat_payload*=receiver_mask[...,None]
                new_coat_weight=(1-a)*old_coat_weight+coat_payload[...,0]
                if coat_world is not None:
                    coat_moment=bake(work,target,[decal],res,'coat_normal_world',checkpoint,weighted=True)
                    contribution=np.zeros_like(coat_world);hit=coat_payload[...,0]>1e-6
                    contribution[hit]=pixels.unit(coat_moment[hit]/coat_payload[hit,0,None]*2-1)*coat_payload[hit,0,None]
                    combined=(1-a[...,None])*old_coat_weight[...,None]*coat_world+contribution
                    coat_world[new_coat_weight>1e-6]=pixels.unit(combined[new_coat_weight>1e-6])
            for index,channel in enumerate(channel_list):
                if channel=='alpha':continue
                stage('Decal '+selected[i].name+' / '+channel.replace('_',' '),start+.25/max(len(decal_jobs),1)*(index+1)/len(channel_list))
                if channel=='coat_weight':data[channel]=np.repeat(new_coat_weight[...,None],3,axis=-1);continue
                payload=bake(work,target,[decal],res,channel,checkpoint,weighted=True)
                payload*=receiver_mask[...,None]
                if channel in materials.COAT_PARAMETERS:
                    numerator=(1-a[...,None])*old_coat_weight[...,None]*data[channel]+payload
                    data[channel]=np.divide(numerator,np.maximum(new_coat_weight[...,None],1e-12),out=data[channel].copy(),where=new_coat_weight[...,None]>1e-6)
                else:data[channel]=(1-a[...,None])*data[channel]+payload
            data['alpha']=a[...,None]+(1-a[...,None])*data['alpha']
            for record in job['records']:
                mask=owners==record['receiver']
                decal_stats.append({'name':selected[i].name,'receiver':selected[record['receiver']].name,'pieces':record['pieces'],
                                    'raw_covered_pixels':job['raw_covered_pixels'],'priority':int(selected[i].get('bakeworks_priority',0)),
                                    'transparent_normal_delta':delta,'covered_pixels':int(((a>1e-6)&mask).sum()),'partial_pixels':int(((a>.02)&(a<.98)&mask).sum())})
            assert delta==0
            decal.hide_render=True
        normal_tangent=pixels.unit(np.einsum('...ji,...j->...i',frames,normal_world))
        normal_tangent[~valid]=(0,0,1)
        if not np.isfinite(normal_tangent).all():raise RuntimeError('Normal projection produced non-finite values.')
        if np.any(np.linalg.norm(normal_tangent[valid],axis=-1)<.5):raise RuntimeError('A surface normal could not be resolved. Check degenerate geometry or raise resolution.')
        if settings.get('normal_y','OPENGL')=='DIRECTX':normal_tangent[...,1]*=-1
        data['normal']=normal_tangent*.5+.5
        if coat_world is not None:
            coat_tangent=pixels.unit(np.einsum('...ji,...j->...i',frames,coat_world));coat_tangent[~valid]=(0,0,1)
            if not np.isfinite(coat_tangent).all():raise RuntimeError('Coat normal projection produced non-finite values.')
            if settings.get('normal_y','OPENGL')=='DIRECTX':coat_tangent[...,1]*=-1
            data['coat_normal']=coat_tangent*.5+.5
        paths={};constants={}
        stage('Saving textures and building material',.86)
        for channel,array in data.items():
            checkpoint()
            if channel not in ('normal','coat_normal','base_color','roughness','metallic','emission','ao'):
                flat=array[valid]
                if np.max(np.ptp(flat,axis=0))<1e-5:
                    means=flat.mean(0,dtype=np.float64)
                    constants[channel]=tuple(means)+(1.,) if materials.CHANNELS[channel][1]=='COLOR' else float(means.mean());continue
            filled=pixels.dilate(array,valid,margin,checkpoint)
            if channel in ('emission','ior','coat_ior'):
                path=output/(channel+'.exr');im=bpy.data.images.new('BW_'+channel,res,res,alpha=True,float_buffer=True)
                im.colorspace_settings.name='Non-Color';rgba=np.ones((res,res,4),np.float32);rgba[...,:3]=filled
                im.pixels.foreach_set(rgba.ravel());im.filepath_raw=str(path);im.file_format='OPEN_EXR';im.save();bpy.data.images.remove(im)
            else:
                path=output/(channel+'.png');pixels.png(path,pixels.srgb(filled) if channel=='base_color' else filled)
            paths[channel]=path
            written.append(path)
        name=settings.get('asset_name','Asset_Baked')
        target.data.attributes.remove(target.data.attributes[receivers.EXPECTED])
        target.name=name;target.data.name=name;target['bakeworks_output']=True
        target['bakeworks_sources']=json.dumps(names);target['bakeworks_normal_y']=settings.get('normal_y','OPENGL')
        target['bakeworks_features']=json.dumps(feature_plan)
        del target['_bw_coat_separate']
        target.data.materials.clear();target.data.materials.append(materials.final_material(name,paths,settings,constants))
        collection=bpy.data.collections.new('BakeWorks Output');collection['bakeworks_output']=True
        work.collection.objects.unlink(target);collection.objects.link(target)
        asset=output/'asset.blend'
        stage('Writing baked asset',.96)
        bpy.data.libraries.write(str(asset),{collection},path_remap='RELATIVE',fake_user=True)
        result={'asset':str(asset),'collection':collection.name,'object':target.name,'textures':{k:str(v) for k,v in paths.items()},
                'mode':'TARGET' if target_mode else 'BAKE','target_name':settings.get('target_name'),'projection':{'extrusion':projection_extrusion,'max_ray_distance':projection_ray,'custom_cage':settings.get('cage_name','')} if target_mode else None,'resolution':res,'normal_y':settings.get('normal_y','OPENGL'),'margin':margin,'requested_margin':requested_margin,'padding_mode':'MANUAL' if manual_padding else 'AUTO','uv':uvstats,'uv_warnings':uv_warnings,'sources':records,'repaired_projection_edge_texels':missed,'isolated_subpixel_island_texels':isolated,
                'base_sampling':'PROJECTED_SOURCES' if target_mode else 'MATCHING_SOURCE','components':base_sampling,'normal_preservation':normal_preservation,
                'material_features':feature_plan,'material_constants':constants,'native_bake_calls':int(work.get('_bw_native_passes',0)),'constant_channel_fills':int(work.get('_bw_constant_fills',0)),
                'source_materials':[material_inventory[name] for name in sorted(material_inventory)],
                'native_pass_seconds':dict(work.get('_bw_pass_seconds',{})),
                'resampled_edge_texels':edge_samples,'unresolved_projection_texels':remaining,
                'decal_receiver_messages':receiver_messages,
                'output_vertices':len(target.data.vertices),'output_polygons':len(target.data.polygons),'output_triangles':len(target.data.loop_triangles),'triangulate_output':bool(settings.get('triangulate_output',True)) if target_mode else True,'bake_topology':[list(p.vertices) for p in target.data.polygons] if target_mode else None,'decals':decal_stats,
                'normal_negative_z_pixels':int((normal_tangent[valid,2]<0).sum()),'normal_nonfinite':0,
                'seconds':time.monotonic()-started,'warnings':uv_warnings+['Finite atlas resolution filters procedural microdetail; partial-alpha BSDF mixtures use vector/material interpolation.']}
        (output/'bake_report.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        written.extend((asset,output/'bake_report.json'))
        stage('Bake complete',1.0)
        succeeded=True
        return result
    finally:
        if bpy.context.object and bpy.context.object.mode!='OBJECT':
            try:bpy.ops.object.mode_set(mode='OBJECT')
            except RuntimeError:pass
        bpy.context.window.scene=original_scene
        # Delete only IDs created by this invocation. Never run global orphan purge.
        for key in ('objects','scenes','collections','meshes','curves','materials','node_groups','images','worlds'):
            container=getattr(bpy.data,key)
            for item in list(container):
                if item not in before[key]:
                    try:container.remove(item,do_unlink=True)
                    except (TypeError,RuntimeError,ReferenceError):
                        try:container.remove(item)
                        except (RuntimeError,ReferenceError):pass
        try:select(original_scene,[o for o in old_selection if o.name in original_scene.objects],old_active)
        except (RuntimeError,ReferenceError):pass
        if alpha_workspace:alpha_workspace.cleanup()
        if not succeeded:
            for path in written:
                if path.parent.resolve()==output.resolve():path.unlink(missing_ok=True)
            if created_output and output.exists() and not any(output.iterdir()):output.rmdir()
