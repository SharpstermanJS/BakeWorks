"""Isolated process lifecycle shared by modal UI and automated integration tests."""
import bpy
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from .storage import remove_owned_tree


class BakeJob:
    def __init__(self,scene,names,settings,output_root,source_objects=None,target_object=None,cage_object=None):
        self.scene=scene;self.names=list(names);self.settings=dict(settings)
        self.source_objects=list(source_objects) if source_objects is not None else [scene.objects[name] for name in names]
        self.target_object=target_object if target_object is not None else scene.objects.get(settings.get('target_name',''))
        self.cage_object=cage_object if cage_object is not None else scene.objects.get(settings.get('cage_name',''))
        self.root=Path(output_root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        name=re.sub(r'[^\w .-]','_',settings.get('asset_name','Asset_Baked')).strip() or 'Asset_Baked'
        self.output=self.root/name
        number=1
        while True:
            if not self.output.exists():break
            self.output=self.root/f'{name}_{number:03d}';number+=1
        self.asset_name=name
        # Normal installs use the local application cache. Tests can supply a
        # project-owned cache without touching installed preferences or data.
        default=Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir())/'BakeWorks'/'Jobs'
        self.work_root=Path(os.environ.get('BAKEWORKS_WORK_ROOT') or default).resolve()
        for key in ('OneDrive','OneDriveConsumer','OneDriveCommercial'):
            if os.environ.get(key) and self.work_root.is_relative_to(Path(os.environ[key]).resolve()):
                raise RuntimeError('BakeWorks local workspace must be outside OneDrive.')
        self.work_root.mkdir(parents=True,exist_ok=True)
        self.folder=self.work_root/('.bakeworks_'+uuid.uuid4().hex);self.folder.mkdir()
        self.staging=self.folder/'bake'
        self.process=None;self.log=None;self.last={'stage':'Preparing scene snapshot','progress':0}
        self._preserve_work=False;self._imported=None;self.cleanup_warnings=[];self.recovery_path=None

    def start(self):
        # libraries.write does not change bpy.data.filepath, save preferences,
        # selection, materials or object visibility in the live source scene.
        snapshot=self.folder/'input.blend'
        collection=bpy.data.collections.new('BW_job_input')
        roles={};children=[]
        try:
            for obj in self.source_objects:collection.objects.link(obj)
            for role,obj in (('target',self.target_object),('cage',self.cage_object)):
                if obj is not None:
                    child=bpy.data.collections.new('BW_job_'+role);children.append(child)
                    collection.children.link(child);child.objects.link(obj);roles[role+'_collection']=child.name
            bpy.data.libraries.write(str(snapshot),{collection},path_remap='ABSOLUTE',fake_user=True)
            collection_name=collection.name
        finally:
            for child in children:bpy.data.collections.remove(child)
            bpy.data.collections.remove(collection)
        request={'scene':self.scene.name,'selected':self.names,'settings':self.settings,'output':str(self.staging),
                 'output_root':str(self.folder),'output_name':self.staging.name,'destination_root':str(self.root),
                 'asset_name':self.asset_name,'input':str(snapshot),'input_collection':collection_name,'frame':self.scene.frame_current,'subframe':self.scene.frame_subframe,**roles}
        request_path=self.folder/'request.json';request_path.write_text(json.dumps(request),encoding='utf-8')
        self.log=(self.folder/'worker.log').open('w',encoding='utf-8')
        self.process=subprocess.Popen([bpy.app.binary_path,'--factory-startup','--disable-autoexec','--background',
            '--python-exit-code','1','--python',str(Path(__file__).with_name('worker.py')),'--',str(request_path)],
            stdout=self.log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

    def poll(self):
        path=self.folder/'progress.json'
        if path.exists():
            try:self.last=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):pass
        if self.process and self.process.poll() is not None and 'state' not in self.last:
            self.last={'stage':'Blender worker exited unexpectedly. See '+str(self.folder/'worker.log'),'progress':0,'state':'ERROR'}
        if self.last.get('state')=='DONE':
            final=Path(self.last['result'].get('output',self.output)).resolve()
            if final.parent!=self.root:raise RuntimeError('Worker returned an unexpected output directory.')
            self.output=final
        for warning in self.last.get('cleanup_warnings',[]):self._warning(warning)
        if self.last.get('state')=='DONE' and self.process and self.process.poll() is None:
            # Windows still owns the redirected log until Blender exits.
            return {**self.last,'state':'FINISHING','stage':'Finishing worker process'}
        return self.last

    def cancel(self,keep_log=False):
        # A late cancel/error must never roll back maps already completed or
        # referenced by an imported material. Read status before stopping work.
        try:self.poll()
        except OSError as exc:self._warning(f'Could not read worker status: {exc}')
        try:
            if self.folder.exists():(self.folder/'cancel').touch()
        except OSError as exc:self._warning(f'Could not write cancellation marker: {exc}')
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                try:self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired) as exc:self._warning(f'Could not stop the worker: {exc}')
        saved=None
        self._close_log()
        if keep_log:
            log=self.folder/'worker.log'
            try:
                if log.exists():
                    logs=self.work_root/'Logs';logs.mkdir(exist_ok=True)
                    saved=logs/(self.folder.name[1:]+'_error.log');shutil.copyfile(log,saved)
            except OSError as exc:
                saved=None;self._warning(f'Could not save worker log; check {log}: {exc}')
        self.cleanup(remove_output=True)
        return saved

    def _warning(self,message):
        if message not in self.cleanup_warnings:self.cleanup_warnings.append(message)

    def _close_log(self):
        if self.log:
            try:self.log.close()
            except OSError as exc:self._warning(f'Could not close worker log: {exc}')
            self.log=None

    def cleanup(self,remove_output=False):
        self._close_log()
        if self.process and self.process.poll() is None:
            self._warning(f'Worker still running; files retained at {self.folder}')
            return self.cleanup_warnings
        try:
            if (self.staging/'bake_report.json').is_file():self._preserve_work=True
        except OSError as exc:
            self._preserve_work=True
            self._warning(f'Local bake status could not be checked; files preserved at {self.staging}: {exc}')
        # Never recursively remove a destination directory. Failed publication
        # retains a complete local recovery, even after cancellation/unregister.
        if self._preserve_work and not self._imported:
            self.recovery_path=self.staging
            try:(self.folder/'input.blend').unlink(missing_ok=True)
            except OSError:pass
        elif self.folder.name.startswith('.bakeworks_'):
            self.recovery_path=None
            warning=remove_owned_tree(self.folder,self.work_root)
            if warning:self._warning(warning)
        return self.cleanup_warnings

    def import_result(self,context,hide_originals=True):
        if self._imported:return self._imported
        if context.scene!=self.scene:raise RuntimeError('Return to the scene where the bake started before importing its result.')
        status=self.poll();result=status.get('result')
        if status.get('state')!='DONE':raise RuntimeError('Wait for the Blender worker to finish before importing its result.')
        if not result:raise RuntimeError('Worker did not return a baked asset.')
        self._preserve_work=True
        paths={key:Path(value).resolve() for key,value in result['textures'].items()}
        for path in (Path(result['asset']).resolve(),*paths.values()):
            if not path.is_relative_to(self.output.resolve()) or not path.is_file() or not path.stat().st_size:
                raise RuntimeError(f'Baked file missing or unavailable: {path}. Output was preserved; restore the file or rebake to a new folder.')
        local=Path(result.get('import_asset',result['asset'])).resolve()
        if local!=Path(result['asset']).resolve() and not local.is_relative_to(self.staging.resolve()):
            raise RuntimeError('Worker returned an unexpected local import library.')
        library=local if local.is_file() else Path(result['asset'])
        before={key:set(getattr(bpy.data,key)) for key in ('collections','objects','meshes','materials','images','node_groups')}
        try:
            with bpy.data.libraries.load(str(library),link=False) as (available,loaded):
                if result['collection'] not in available.collections:raise RuntimeError('Baked collection missing from worker output.')
                loaded.collections=[result['collection']]
            collection=loaded.collections[0];objects=list(collection.all_objects)
            if len(objects)!=1 or objects[0].type!='MESH' or len(objects[0].data.materials)!=1 or len(objects[0].data.uv_layers)!=1:
                raise RuntimeError('Baked asset failed the one-mesh/one-material/one-UV validation.')
            # Bind images to durable output files, never to transient job paths.
            labels={key.replace('_',' ').title():path for key,path in paths.items()}
            for node in objects[0].data.materials[0].node_tree.nodes:
                if node.type=='TEX_IMAGE':
                    path=labels.get(node.label)
                    if path is None or node.image is None:raise RuntimeError('Baked material is missing a generated texture binding.')
                    image=node.image
                    changing=Path(bpy.path.abspath(image.filepath)).resolve()!=path
                    if image.users>1 and (changing or image.packed_file is None):node.image=image.copy();image=node.image
                    if changing:image.filepath=str(path)
                    # Packed atlas bytes are the render source. Do not reload
                    # from a synced destination during cleanup or hydration.
                    if image.packed_file is None:image.reload();image.pack()
                    if tuple(image.size)!=(result['resolution'],result['resolution']) or not image.has_data:
                        raise RuntimeError(f'Baked image is unavailable: {path}. Complete local bake retained at {self.staging}.')
            context.scene.collection.children.link(collection)
        except Exception:
            # Appending failed: remove only new IDs, without changing originals
            # or deleting completed files that can still be recovered.
            for key in ('collections','objects','meshes','materials','images','node_groups'):
                container=getattr(bpy.data,key)
                for item in list(container):
                    if item not in before[key]:container.remove(item,do_unlink=True)
            raise
        if hide_originals:
            originals=self.source_objects+([self.target_object,self.cage_object] if self.settings.get('mode')=='TARGET' else [])
            for obj in originals:
                if obj is not None and obj in context.scene.objects.values():obj.hide_set(True);obj.hide_render=True
        for obj in context.selected_objects:obj.select_set(False)
        obj=objects[0];obj.hide_set(False);obj.select_set(True);context.view_layer.objects.active=obj
        self._imported=(obj,result)
        self.cleanup()
        result['cleanup_warnings']=list(self.cleanup_warnings)
        return obj,result
