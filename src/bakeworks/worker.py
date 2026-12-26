"""Background Blender entry point. No user add-ons or saved preferences required."""
import bpy
import json
import sys
import traceback
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from bakeworks.engine import run,Cancelled
from bakeworks.storage import remove_owned_tree
from bakeworks.publish import preflight,publish
from bakeworks.errors import describe


def pack_result(result,checkpoint):
    """Make the baked library independent of external texture availability."""
    before={key:set(getattr(bpy.data,key)) for key in ('collections','objects','meshes','materials','images','node_groups')}
    try:
        with bpy.data.libraries.load(result['asset'],link=False) as (available,loaded):loaded.collections=[result['collection']]
        collection=loaded.collections[0]
        for obj in collection.all_objects:
            for material in obj.data.materials:
                for node in material.node_tree.nodes:
                    if node.type!='TEX_IMAGE':continue
                    checkpoint();image=node.image;image.reload()
                    if tuple(image.size)!=(result['resolution'],result['resolution']) or not image.has_data:
                        raise RuntimeError(f'Baked texture could not be loaded: {image.filepath}')
                    image.pack()
                    if image.packed_file is None:raise RuntimeError(f'Could not embed texture: {image.name}')
                    # Preserve portable neighbor paths in the published library;
                    # never serialize an absolute local-workspace image path.
                    image.filepath='//'+Path(result['textures'][node.label.lower().replace(' ','_')]).name
        packed=Path(result['asset']).with_name('asset_packed.blend')
        bpy.data.libraries.write(str(packed),{collection},path_remap='NONE',fake_user=True)
        result={**result,'asset':str(packed),'packed_images':True}
        (packed.parent/'bake_report.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        return result
    finally:
        for key in ('collections','objects','meshes','materials','images','node_groups'):
            container=getattr(bpy.data,key)
            for item in list(container):
                if item not in before[key]:container.remove(item,do_unlink=True)


def main():
    request_path=Path(sys.argv[sys.argv.index('--')+1])
    request=json.loads(request_path.read_text(encoding='utf-8'))
    job=request_path.parent
    def status(stage,progress=0,**extra):
        value={'stage':stage,'progress':progress,**extra}
        text=json.dumps(value);temp=job/'progress.tmp';temp.write_text(text,encoding='utf-8')
        for attempt in range(30):
            try:temp.replace(job/'progress.json');break
            except PermissionError:time.sleep(.01)
        else:(job/'progress.json').write_text(text,encoding='utf-8')
        print(stage,flush=True)
    output=Path(request['output'])
    def checkpoint():
        if (job/'cancel').exists():raise Cancelled('Bake cancelled; originals preserved.')
    try:
        status('Checking output folder',.005)
        if 'destination_root' in request:preflight(Path(request['destination_root']),checkpoint)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(request['input'],link=False) as (available,loaded):
            loaded.collections=[request['input_collection']]
        scene=bpy.context.scene;scene.collection.children.link(loaded.collections[0])
        # Dependencies referenced by modifiers are loaded recursively. Linking
        # otherwise orphaned dependencies makes them available for evaluation.
        dependency=bpy.data.collections.new('BW_dependencies');scene.collection.children.link(dependency)
        for obj in bpy.data.objects:
            if not obj.users_collection:dependency.objects.link(obj)
        scene.frame_set(request['frame'],subframe=request.get('subframe',0))
        runtime=dict(request['settings'])
        if runtime.get('mode')!='TARGET':runtime['_source_objects']=list(loaded.collections[0].objects)
        if request.get('target_collection'):
            role=loaded.collections[0].children.get(request['target_collection'])
            if role is None or len(role.objects)!=1:raise RuntimeError('Snapshot is missing its explicit target object. Re-select the target and retry.')
            runtime['_target_object']=role.objects[0];runtime['target_name']=role.objects[0].name
            runtime['_source_objects']=list(loaded.collections[0].objects)
            if request.get('cage_collection'):
                cage=loaded.collections[0].children.get(request['cage_collection'])
                if cage is None or len(cage.objects)!=1:raise RuntimeError('Snapshot is missing its custom cage object.')
                runtime['_cage_object']=cage.objects[0];runtime['cage_name']=cage.objects[0].name
            print('Resolved target:',runtime['target_name'],'sources:',[obj.name for obj in runtime['_source_objects']],flush=True)
        result=run(scene,request['selected'],output,runtime,lambda text,value:status(text,value*.87),lambda:(job/'cancel').exists())
        status('Embedding completed textures',.88)
        result=pack_result(result,checkpoint)
        if 'destination_root' in request:
            status('Publishing completed asset',.90)
            result=publish(result,Path(request['destination_root']),request['asset_name'],status,checkpoint)
        status('Bake complete',1,state='DONE',result=result)
    except Exception as exc:
        traceback.print_exc()
        # This is a unique job-owned result folder, never an existing user folder.
        warnings=[]
        try:
            if output.name==request['output_name'] and not (output/'bake_report.json').is_file():
                warning=remove_owned_tree(output,Path(request['output_root']))
                if warning:warnings.append(warning)
        except OSError as cleanup_error:warnings.append('Output preserved because cleanup status could not be checked: '+str(cleanup_error))
        summary,details=describe(exc)
        try:status(str(exc) if isinstance(exc,Cancelled) else summary,0,state='CANCELLED' if isinstance(exc,Cancelled) else 'ERROR',error_details=details,cleanup_warnings=warnings)
        except OSError as status_error:print('Could not write error status:',status_error,flush=True)
        raise


if __name__=='__main__':main()
